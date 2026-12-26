"""Linear-gain LambdaRank for contiguous minutes with per-setup weights."""
import numpy as np
from scipy.special import expit


class MinuteRanking:
    def __init__(self, labels, sizes, weights=None):
        self.y = np.asarray(labels, dtype=np.float64)
        sizes = np.asarray(sizes)
        if (sizes.ndim != 1 or not sizes.size or sizes.dtype.kind not in 'iu'
                or sizes.min() < 1 or sizes.sum() != self.y.size or self.y.ndim != 1
                or not np.isin(self.y, np.arange(8)).all()):
            raise ValueError("Invalid minute groups or relevance")
        self.weights = np.ones_like(self.y) if weights is None else np.asarray(weights, dtype=np.float64)
        if (self.weights.shape != self.y.shape or not np.isfinite(self.weights).all()
                or np.any(self.weights < 0)):
            raise ValueError("Invalid setup weights")
        self.starts = np.cumsum(sizes) - sizes
        self.group = np.repeat(np.arange(len(sizes)), sizes)
        self.rank = np.arange(len(self.y)) - self.starts[self.group]
        self.discount = 1 / np.log2(2 + self.rank)
        ideal = self.y[np.lexsort((-self.y, self.group))]
        self.best = ideal[self.starts]
        dcg = np.add.reduceat(ideal * self.discount * (self.rank < 4), self.starts)
        self.inverse = np.divide(1., dcg, out=np.zeros_like(dcg), where=dcg > 0)

    def ndcg(self, scores, _data):
        # Stable ties select the first row in the original minute order.
        best = np.maximum.reduceat(scores, self.starts)
        top = np.flatnonzero(scores == best[self.group])
        first = top[np.r_[True, np.diff(self.group[top]) != 0]]
        values = np.divide(self.y[first], self.best, out=np.ones_like(self.best), where=self.best > 0)
        return 'ndcg1', float(values.mean())

    def gradients(self, scores, _data):
        order = np.lexsort((-scores, self.group))
        varied = np.maximum.reduceat(scores, self.starts) != np.minimum.reduceat(scores, self.starts)
        grad = np.zeros_like(self.y)
        hess = np.zeros_like(self.y)
        mass = np.zeros_like(self.inverse)
        # Each pair with at least one member in the first four positions contributes once.
        for k in range(4):
            j = np.flatnonzero(self.rank > k)
            if not j.size:
                break
            i = self.starts[self.group[j]] + k
            a, b = order[i], order[j]
            gain = self.y[a] - self.y[b]
            q = self.group[j]
            gap = scores[a] - scores[b]
            delta = abs(gain) * (self.discount[i] - self.discount[j]) * self.inverse[q]
            delta /= np.where(varied[q], 0.01 + abs(gap), 1.)
            p = expit(-np.sign(gain) * gap)
            contribution = -np.sign(gain) * delta * p
            curvature = delta * p * (1 - p)
            # Multiple pairs share the higher-ranked row. Lower-ranked rows are unique here.
            np.add.at(grad, a, contribution)
            np.add.at(hess, a, curvature)
            grad[b] -= contribution
            hess[b] += curvature
            mass += np.bincount(q, weights=2 * abs(contribution), minlength=len(mass))
        norm = np.divide(np.log2(1 + mass), mass, out=np.ones_like(mass), where=mass > 0)
        # Apply each row's own weight after query normalization, never a minute average.
        scale = norm[self.group] * self.weights
        return grad * scale, hess * scale
