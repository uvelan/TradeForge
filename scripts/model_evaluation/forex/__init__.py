from .. import evaluate


def audit(design, folds, now, registry):
    return evaluate(design, folds, now, venues=("FX",), registry=registry)
