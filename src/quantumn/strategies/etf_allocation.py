"""ETF discretionary allocation with the documented whole-lot rounding convention."""
import numpy as np


def weights(rule, positive, ranks, core):
    # Match the frozen order of operations at whole-lot rounding boundaries.
    base = np.full(3, core + (1-3*core)*positive.sum()/9)
    fraction = ranks / ranks.sum()
    if rule == "B" and positive.any():
        fraction = ranks * positive / ranks[positive].sum()
    if rule == "C":
        fraction = fraction * positive
    return core + (base.sum()-3*core)*fraction
