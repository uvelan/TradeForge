"""CPU model migration, including FX relevance, weighting and artifact identity."""
import hashlib
import math

import numpy as np
import pytest

from scripts import ai_entries, boosting
from scripts.fx_ranking import MinuteRanking


def test_two_row_lambdas_apply_each_setup_weight_after_normalization():
    rank = MinuteRanking([0, 7, 3, 0, 0], [2, 1, 2], [2, 5, 9, 1, 3])
    scores = np.zeros(5)
    grad, hess = rank.gradients(scores, None)
    delta = 1 - 1 / math.log2(3)
    mass = math.log2(1 + delta)
    np.testing.assert_allclose(grad, [mass, -2.5 * mass, 0, 0, 0])
    np.testing.assert_allclose(hess, [mass / 2, 1.25 * mass, 0, 0, 0])
    assert rank.ndcg(scores, None) == ("ndcg1", pytest.approx(2 / 3))
    assert rank.ndcg(np.array([0., 1., -8., 5., 2.]), None)[1] == 1


def test_sort_keeps_labels_and_weights_within_minutes():
    x = np.arange(8).reshape(4, 2)
    data = ai_entries.dataset(x, np.array([2., -2., 0., 1.5]), np.array([3, 2, 2, 3]),
                              np.array([9, 1, 2, 3]), ["symbol", "pair"], ai_entries.FOREX)
    assert data.groups.tolist() == [2, 2]
    assert data.weights.tolist() == [1, 2, 9, 3]
    assert data.y.tolist() == [0, 3, 7, 6]
    np.testing.assert_array_equal(data.x, x[[1, 2, 0, 3]])


def test_top_four_lambdas_match_scalar_pair_reference():
    labels = np.array([3, 1, 6, 4, 0, 7, 5, 0, 2])
    scores = np.array([.8, .7, .5, .5, .2, -.4, -.8, .4, .4])
    weights = np.arange(1, 10) / 3
    groups = [7, 2]
    rank = MinuteRanking(labels, groups, weights)
    expected = np.zeros((2, len(labels)))
    for rows in (range(7), range(7, 9)):
        order = sorted(rows, key=lambda i: -scores[i])
        discounts = [1 / math.log2(i + 2) for i in range(len(rows))]
        ideal = sum(v * d for v, d in zip(sorted(labels[list(rows)], reverse=True)[:4], discounts))
        mass = 0.
        for i, a in enumerate(order[:4]):
            for j in range(i+1, len(rows)):
                b = order[j]
                high, low = sorted((a, b), key=lambda k: -labels[k])
                change = (labels[high] - labels[low]) * (discounts[i] - discounts[j]) / ideal
                gap = scores[high] - scores[low]
                if scores[order[0]] != scores[order[-1]]:
                    change /= .01 + abs(gap)
                prob = 1 / (1 + math.exp(gap))
                mass += 2 * change * prob
                for idx, sign in [(high, -1), (low, 1)]:
                    expected[0, idx] += sign * change * prob
                    expected[1, idx] += change * prob * (1 - prob)
        expected[:, list(rows)] *= math.log2(1 + mass) / mass
    np.testing.assert_allclose(rank.gradients(scores, None), expected * weights, atol=1e-12)


@pytest.mark.parametrize("sizes,weights", [([1], None), ([0, 2], None), ([2], [1, -1]), ([2], [np.nan, 1])])
def test_bad_group_or_weights_rejected(sizes, weights):
    with pytest.raises(ValueError):
        MinuteRanking([0, 1], sizes, weights)


def test_huber_clip_and_curvature():
    grad, hess = boosting.huber(np.array([-3., -1.25, 0, .25, 4]), 1.25, np.arange(1., 6.))
    np.testing.assert_allclose(grad, [-1.25, -2.5, 0, 1, 6.25])
    np.testing.assert_array_equal(hess, [1, 2, 3, 4, 5])


@pytest.mark.parametrize("objective", list(boosting.OBJECTIVES))
def test_cpu_round_trip_and_rejection(tmp_path, objective):
    x = np.random.default_rng(17).normal(size=(480, 3))
    x[:, 0] = np.arange(480) % 4
    target = x[:, 1] + x[:, 2] / 2
    if objective == "binary":
        target = (target > 0).astype(int)
    if objective == "multiclass":
        target = np.digitize(target, ai_entries.EDGES)
    if objective == "lambdarank":
        target = np.digitize(target, [-.95, -.5, -.1, .1, .5, 1., 1.9])

    def sample(lo, hi):
        return boosting.Dataset(x[lo:hi], target[lo:hi], feature_name=["asset", "a", "b"],
                                categorical_feature=["asset"], weight=np.linspace(.1, 2., hi-lo),
                                group=np.full((hi-lo)//8, 8) if objective == "lambdarank" else None)

    model = boosting.train(dict(objective=objective, num_threads=1, seed=17, num_leaves=7,
                                min_data_in_leaf=2, learning_rate=.12, num_class=5, alpha=1.25),
                           sample(0, 320), sample(320, 400), 12, patience=3)
    path = tmp_path / "model.ubj"
    checksum = model.save_model(path, scope="test")
    loaded = boosting.load(path, checksum, scope="test")
    scores = loaded.predict(x[400:], num_threads=1)
    np.testing.assert_array_equal(scores, model.predict(x[400:], num_threads=1))
    assert np.ptp(scores) > 0
    assert loaded.current_iteration() == model.current_iteration()
    assert loaded.feature_name() == ["asset", "a", "b"]
    assert loaded.booster.feature_types == ["c", "q", "q"]
    if objective == "multiclass":
        np.testing.assert_allclose(scores.sum(axis=1), 1, atol=1e-6)
    with pytest.raises(ValueError):
        boosting.load(path, checksum, scope="wrong")
    swapped = tmp_path / "exit.ubj"
    swapped.write_bytes(path.read_bytes())
    with pytest.raises(ValueError):
        boosting.load(swapped, checksum, scope="test")
    with pytest.raises(ValueError):
        boosting.load(path, "0"*64, scope="test")
    legacy = b"tree\nversion=v4\n"
    path.write_bytes(legacy)
    with pytest.raises(ValueError):
        boosting.load(path, hashlib.sha256(legacy).hexdigest(), scope="test")


def test_cash_benchmark_preserves_rows_and_rejects_label_overlap():
    from scripts.research_engines import benchmark
    rows = [dict(day=d, at=d*100+i, until=d*100+i+1, symbol="X", x=[i]*5, y=i)
            for d in range(3) for i in range(16)]
    result = benchmark(rows)
    fold, = result["folds"]
    assert result["xgboost"] == boosting.VERSION
    assert (fold["train"], fold["test"]) == (32, 16)
    assert [r["at"] for r in fold["ranking"]] == list(range(200, 216))
    rows[31]["until"] = 200
    with pytest.raises(ValueError, match="Overlapping"):
        benchmark(rows)
