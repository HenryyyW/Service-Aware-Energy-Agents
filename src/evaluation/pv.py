"""PV self-consumption metric with an explicit provenance basis."""

import math
from typing import Optional, Tuple

PV_SELF_CONSUMPTION_FORMULA = "pv_self_consumption_kwh / pv_generation_kwh"
PV_SELF_CONSUMPTION_NO_GENERATION = "not_available_zero_pv_generation"


def pv_self_consumption_ratio(
    self_consumed_kwh: float, generation_kwh: float
) -> Tuple[Optional[float], str]:
    """Return conventional self-consumed/generated ratio and its basis.

    Zero or non-finite generation is a no-record condition, not 100% and not 0%.
    """
    try:
        consumed = float(self_consumed_kwh)
        generated = float(generation_kwh)
    except (TypeError, ValueError):
        return None, PV_SELF_CONSUMPTION_NO_GENERATION
    if not math.isfinite(consumed) or not math.isfinite(generated) or generated <= 0:
        return None, PV_SELF_CONSUMPTION_NO_GENERATION
    return consumed / generated, PV_SELF_CONSUMPTION_FORMULA
