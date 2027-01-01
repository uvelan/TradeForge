from .. import evaluate


def audit(design, folds, now, registry):
    return evaluate(design, folds, now, venues=("NSE", "BSE"), registry=registry)
