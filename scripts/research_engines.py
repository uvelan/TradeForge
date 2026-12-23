"""Isolated Python 3.12 worker. Reads numeric research observations on stdin."""

import json
import sys
from importlib.metadata import version


def benchmark(rows):
    import lightgbm as lgb
    import pandas as pd
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP

    days = sorted({r["day"] for r in rows})
    if len(days) < 3:
        return {"status": "Insufficient days", "days": len(days)}
    names = ["move_bp", "range_bp", "volume_ratio", "break_bp", "direction"]
    index = pd.MultiIndex.from_tuples(
        [(pd.Timestamp(r["at"], unit="ms"), r["symbol"]) for r in rows], names=["datetime", "instrument"]
    )
    frame = pd.DataFrame(
        [r["x"] + [r["y"]] for r in rows],
        index=index,
        columns=pd.MultiIndex.from_tuples([("feature", n) for n in names] + [("label", "net_bp")]),
    )
    if not index.is_unique or not index.is_monotonic_increasing:
        raise ValueError("Unordered or repeated observations")
    handler = DataHandlerLP.from_df(frame)
    folds = []
    for day in days[-min(5, len(days) // 2) :]:
        train = [i for i, r in enumerate(rows) if r["day"] < day]
        test = [i for i, r in enumerate(rows) if r["day"] == day]
        if max(rows[i]["until"] for i in train) >= min(rows[i]["at"] for i in test):
            raise ValueError("Overlapping train and evaluation labels")

        def span(ids):
            return index[ids[0]][0], index[ids[-1]][0]

        dataset = DatasetH(handler=handler, segments={"train": span(train), "test": span(test)})
        learned = dataset.prepare("train", col_set=["feature", "label"])
        x = dataset.prepare("test", col_set="feature")
        if len(learned) != len(train) or not x.index.equals(index[test]):
            raise ValueError("Dataset split changed")
        labels = learned["label"].iloc[:, 0]
        model = lgb.LGBMRegressor(
            n_estimators=30,
            num_leaves=5,
            min_child_samples=5,
            learning_rate=0.05,
            random_state=17,
            n_jobs=1,
            verbosity=-1,
            deterministic=True,
            force_col_wise=True,
        )
        model.fit(learned["feature"], labels)
        predictions = model.predict(x)
        truth = [rows[i]["y"] for i in test]
        center = float(labels.mean())
        ranking = sorted(
            range(len(test)), key=lambda j: (rows[test[j]]["at"], -predictions[j], rows[test[j]]["symbol"])
        )
        folds.append(
            {
                "day": day,
                "train": len(train),
                "test": len(test),
                "model_mae_bp": sum(abs(float(p) - v) for p, v in zip(predictions, truth)) / len(test),
                "baseline_mae_bp": sum(abs(center - v) for v in truth) / len(test),
                "splits": dict(zip(names, map(int, model.feature_importances_))),
                "ranking": [
                    {
                        "at": rows[test[j]]["at"],
                        "symbol": rows[test[j]]["symbol"],
                        "predicted_bp": float(predictions[j]),
                        "actual_bp": truth[j],
                    }
                    for j in ranking
                ],
            }
        )
    return {
        "status": "Diagnostic only",
        "qlib": version("pyqlib"),
        "lightgbm": version("lightgbm"),
        "folds": folds,
    }


def replay(requests, venue_name):
    from nautilus_trader.backtest.engine import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
    from nautilus_trader.model.currencies import INR
    from nautilus_trader.model.data import Bar, BarType
    from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
    from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
    from nautilus_trader.model.instruments import Equity
    from nautilus_trader.model.objects import Money, Price, Quantity
    from nautilus_trader.trading.strategy import Strategy

    fills = []

    class Scheduled(Strategy):
        def on_start(self):
            for kind in orders:
                self.subscribe_bars(kind)

        def on_bar(self, bar):
            qty = orders[bar.bar_type].get(str(bar.ts_event // 1000000))
            if qty:
                self.submit_order(
                    self.order_factory.market(
                        instrument_id=bar.bar_type.instrument_id,
                        order_side=OrderSide.BUY if qty > 0 else OrderSide.SELL,
                        quantity=Quantity.from_int(abs(qty)),
                    )
                )

        def on_order_filled(self, event):
            sign = 1 if event.order_side == OrderSide.BUY else -1
            fills.append(
                [
                    event.instrument_id.symbol.value,
                    event.ts_event // 1000000,
                    sign * int(event.last_qty),
                    int(event.last_px.as_decimal() * 100),
                ]
            )

    engine = BacktestEngine(
        config=BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=False)
    )
    try:
        venue = Venue(venue_name)
        engine.add_venue(
            venue, OmsType.NETTING, AccountType.MARGIN, [Money(100_000_000, INR)], base_currency=INR
        )
        orders = {}
        for req in requests:
            sym = Symbol(req["symbol"])
            inst = Equity(
                InstrumentId(sym, venue), sym, INR, 2, Price.from_str("0.01"), Quantity.from_int(1), 0, 0
            )
            engine.add_instrument(inst)
            kind = BarType.from_str(f"{inst.id}-1-MINUTE-LAST-EXTERNAL")
            orders[kind] = req["orders"]
            bars = []
            for ms, o, h, l, c, v in req["bars"]:
                end = (ms + 60000) * 1000000
                prices = [Price.from_str(f"{p // 100}.{p % 100:02}") for p in (o, h, l, c)]
                bars.append(Bar(kind, *prices, Quantity.from_int(v), end, end))
            engine.add_data(bars)
        engine.add_strategy(Scheduled())
        engine.run()
    finally:
        engine.dispose()
    return sorted(fills)


if __name__ == "__main__":
    job = json.load(sys.stdin)
    result = {
        "benchmark": benchmark(job["observations"]) if job["observations"] else {"status": "No trades"},
        "nautilus": version("nautilus_trader"),
        "fills": replay(job["requests"], job["venue"]) if job["requests"] else [],
    }
    print(json.dumps(result, allow_nan=False))
