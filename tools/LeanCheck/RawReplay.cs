// Independent historical check using LEAN TradeBar and EquityFillModel. Input
// times are minute starts. Never consume the native order schedule in this path.
using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;
using NodaTime;
using QuantConnect;
using QuantConnect.Data;
using QuantConnect.Data.Market;
using QuantConnect.Orders;
using QuantConnect.Orders.Fills;
using QuantConnect.Securities;
using QuantConnect.Securities.Equity;

record Fee(string first, string until, long paise);
record RawDay(string symbol, string day, string open_ist, string close_ist, long start, long end,
              bool closed, string[] actions, Fee[] fees, long[][] bars);

static class RawReplay
{
    const long Minute = 60000;

    static long Timestamp(string day, string time) =>
        DateTimeOffset.ParseExact($"{day} {time} +05:30", "yyyy-MM-dd HH:mm zzz",
            CultureInfo.InvariantCulture).ToUnixTimeMilliseconds();

    public static void Run()
    {
        var spec = JsonSerializer.Deserialize<RawDay>(Console.In.ReadToEnd(), new JsonSerializerOptions
        {
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
            RespectRequiredConstructorParameters = true
        })!;
        var rows = Replay(spec);
        Console.WriteLine(JsonSerializer.Serialize(new {
            engine = "LEAN", version = typeof(EquityFillModel).Assembly.GetName().Version!.ToString(),
            order_authority = false, promotion = "BLOCKED", rows
        }));
    }

    static List<object> Replay(RawDay day)
    {
        if (Timestamp(day.day, day.open_ist) != day.start || Timestamp(day.day, day.close_ist) != day.end ||
            day.end <= day.start || (day.closed && day.bars.Length > 0) ||
            !System.Text.RegularExpressions.Regex.IsMatch(day.symbol, "^[A-Z][A-Z0-9]{0,15}$"))
            throw new InvalidDataException("Invalid session or UTC conversion");
        var feePerFill = day.fees.Single(f => string.CompareOrdinal(f.first, day.day) <= 0 &&
                                           string.CompareOrdinal(day.day, f.until) < 0).paise;
        if (feePerFill is < 0 or > 1000000) throw new InvalidDataException("Invalid daily fee");
        var output = new List<object>();
        if (day.closed) return output;

        var sym = new Symbol(SecurityIdentifier.GenerateEquity(day.symbol, Market.India, false), day.symbol);
        var utc = DateTimeZone.Utc;
        var config = new SubscriptionDataConfig(typeof(TradeBar), sym, Resolution.Minute, utc, utc,
            false, false, false, dataNormalizationMode: DataNormalizationMode.Raw);
        // The supplied verified exchange bounds are enforced below, including short days.
        var equity = new Equity(SecurityExchangeHours.AlwaysOpen(utc), config, new Cash("INR", 0, 1),
            SymbolProperties.GetDefault("INR"), new CashBook(), new RegisteredSecurityDataTypesProvider());
        var clock = new TimeKeeper(DateTimeOffset.FromUnixTimeMilliseconds(day.start).UtcDateTime, utc);
        equity.SetLocalTimeKeeper(clock.GetLocalTimeKeeper(utc));
        var model = new EquityFillModel();
        var provider = new Provider(config);
        var tape = new Dictionary<long, TradeBar>();
        long last = day.start - Minute;
        foreach (var b in day.bars)
        {
            if (b.Length != 6 || b[0] <= last || b[0] >= day.end || b[0] % Minute != 0 ||
                b[3] <= 0 || b[3] > Math.Min(b[1], b[4]) || Math.Max(b[1], b[4]) > b[2] ||
                b[2] > 1000000000 || b[5] is < 0 or > 1000000000)
                throw new InvalidDataException("Bad bar or minute order");
            last = b[0];
            var start = DateTimeOffset.FromUnixTimeMilliseconds(last).UtcDateTime;
            tape.Add(last + Minute, new TradeBar(start, sym, b[1]/100m, b[2]/100m, b[3]/100m, b[4]/100m, b[5]));
        }

        (long ms, long price) Fill(TradeBar bar, int direction)
        {
            var end = DateTime.SpecifyKind(bar.EndTime, DateTimeKind.Utc);
            clock.SetUtcDateTime(end);
            equity.SetMarketPrice(bar);
            var order = new MarketOrder(sym, direction, end);
            var result = model.Fill(new FillModelParameters(equity, order, provider, TimeSpan.FromMinutes(1),
                new Dictionary<Order,Security> { [order] = equity }, _ => {})).Single();
            if (result.Status != OrderStatus.Filled || result.FillQuantity != direction ||
                result.FillPrice * 100 % 1 != 0)
                throw new InvalidDataException("Missing, partial or fractional fill");
            return (new DateTimeOffset(result.UtcTime).ToUnixTimeMilliseconds(), (long)(result.FillPrice * 100));
        }

        long? balance = 10000000;
        for (long at = day.start + 30 * Minute; at < day.end - 30 * Minute; at += 30 * Minute)
        {
            var bars = Enumerable.Range(0, 30).Select(i => tape.GetValueOrDefault(at - (29-i)*Minute)).ToArray();
            string side = null;
            string signal = "MINUTE_GAPS";
            if (bars.All(b => b != null))
            {
                var range = bars.Take(15);
                var close = bars[29].Close;
                side = close > range.Max(b => b.High) ? "BUY" : close < range.Min(b => b.Low) ? "SELL" : null;
                var baseline = bars.Skip(15).Take(10).Sum(b => b.Volume);
                var recent = bars.Skip(25).Sum(b => b.Volume);
                signal = side == null ? "INSIDE_RANGE" :
                    baseline == 0 || Math.Round(2m * recent / baseline, 5, MidpointRounding.ToEven) < 1.2m ? "WEAK_VOLUME" :
                    bars.Skip(25).Any(b => b.Volume < 100) ? "PARTICIPATION_LIMIT" :
                    day.actions.Contains(day.day) ? "CORPORATE_ACTION" : "SIGNAL";
            }
            // Resolve a predeclared one-share execution only after freezing that decision.
            long? entry_ms = null, price = null, exit_ms = null, exit_price = null;
            int quantity = 0;
            long fee = 0;
            string state = "NO_ORDER";
            if (signal == "SIGNAL")
            {
                if (balance == null) state = "BLOCKED";
                else if (!tape.TryGetValue(at + Minute, out var entry) || entry.Volume == 0) state = "NO_ENTRY";
                else
                {
                    int direction = side == "BUY" ? 1 : -1;
                    (entry_ms, price) = Fill(entry, direction);
                    quantity = 1;
                    fee = feePerFill;
                    if (!tape.TryGetValue(at + 16 * Minute, out var exit) || exit.Volume == 0)
                    {
                        state = "UNRESOLVED";
                        balance = null;
                    }
                    else
                    {
                        (exit_ms, exit_price) = Fill(exit, -direction);
                        fee += feePerFill;
                        balance += direction * (exit_price - price) - fee;
                        state = "SETTLED";
                    }
                }
            }
            output.Add(new {cutoff_ms = at, signal, side, state, entry_ms, price, quantity, exit_ms, exit_price, fee, balance});
        }
        return output;
    }
}
