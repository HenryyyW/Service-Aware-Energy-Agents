"""Shared clock arithmetic for controllers and coordination agents."""

from typing import Any


def get_hours_per_step(scenario_config: Any) -> float:
    """Return the authoritative simulation step duration in hours.

    The CityLearn adapter sets ``effective_timestep_minutes`` to the dataset's
    native resolution. The configured value remains the fallback for callers
    that do not use CityLearn.
    """
    minutes = (
        getattr(scenario_config, "effective_timestep_minutes", None)
        or scenario_config.timestep_minutes
    )
    hours = float(minutes) / 60.0
    if hours <= 0.0:
        raise ValueError("Simulation step duration must be positive")
    return hours


def get_hour_of_day(timestep: int, hours_per_step: float) -> float:
    """Map a zero-based simulation step to its hour in [0, 24)."""
    if hours_per_step <= 0.0:
        raise ValueError("hours_per_step must be positive")
    return (timestep * hours_per_step) % 24.0
