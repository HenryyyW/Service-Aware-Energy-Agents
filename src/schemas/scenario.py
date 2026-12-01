"""Scenario configuration schemas for CityLearn and pandapower."""

from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator, ConfigDict
from enum import Enum


class BuildingType(str, Enum):
    RESIDENTIAL = "residential"
    COMMERCIAL = "commercial"
    INDUSTRIAL = "industrial"
    MIXED = "mixed"


class PVConfig(BaseModel):
    """PV system configuration."""

    model_config = ConfigDict(extra="forbid")

    capacity_kw: float = Field(ge=0)
    azimuth: float = 180.0  # degrees, 180 = south
    tilt: float = 30.0  # degrees
    efficiency: float = 0.20
    inverter_efficiency: float = 0.96


class BatteryConfig(BaseModel):
    """Battery storage configuration."""

    model_config = ConfigDict(extra="forbid")

    capacity_kwh: float = Field(gt=0)
    power_kw: float = Field(gt=0)
    efficiency_charge: float = 0.95
    efficiency_discharge: float = 0.95
    soc_min: float = 0.1
    soc_max: float = 0.9
    initial_soc: float = 0.5
    degradation_model: Optional[str] = None

    @model_validator(mode="after")
    def _soc_bounds_named(self):
        # r03: out-of-range or inverted SOC bounds must be NAMED at schema
        # validation (the P1 rejection-path spec), not silently carried into
        # a simulation.
        for name in ("soc_min", "soc_max"):
            v = getattr(self, name)
            if not 0.0 <= v <= 1.0:
                raise ValueError(f"battery.{name} out of [0,1]: {v}")
        if self.soc_min >= self.soc_max:
            raise ValueError(f"battery soc inverted: {self.soc_min} >= {self.soc_max}")
        return self


class EVConfig(BaseModel):
    """Electric vehicle configuration."""

    model_config = ConfigDict(extra="forbid")

    capacity_kwh: float = Field(gt=0)
    max_charge_kw: float = Field(gt=0)
    efficiency: float = 0.90
    arrival_time: str  # HH:MM format
    departure_time: str  # HH:MM format
    target_soc: float = 0.8
    initial_soc: float = 0.3
    connected_days: List[int] = Field(
        default_factory=lambda: list(range(7))
    )  # 0-6 for week


class FlexibleLoadConfig(BaseModel):
    """Flexible load configuration."""

    model_config = ConfigDict(extra="forbid")

    power_kw: float = Field(gt=0)
    energy_kwh: float = Field(gt=0)
    earliest_start: str  # HH:MM
    latest_end: str  # HH:MM
    duration_hours: float = Field(gt=0)


class TariffConfig(BaseModel):
    """Electricity tariff configuration."""

    model_config = ConfigDict(extra="forbid")

    type: str = "time_of_use"  # time_of_use, real_time, flat
    import_prices: Dict[str, float] = Field(default_factory=dict)  # period -> price
    export_prices: Dict[str, float] = Field(default_factory=dict)
    demand_charge: float = 0.0  # $/kW


class BuildingConfig(BaseModel):
    """Building configuration."""

    model_config = ConfigDict(extra="forbid")

    building_id: str
    building_type: BuildingType = BuildingType.RESIDENTIAL
    location: Dict[str, Any] = Field(default_factory=dict)  # lat, lon, timezone
    pv: Optional[PVConfig] = None
    battery: Optional[BatteryConfig] = None
    # None = keep the simulator's stock devices for this building; an explicit
    # empty list removes them (scenario-aware schema customization).
    evs: Optional[List[EVConfig]] = None
    flexible_loads: Optional[List[FlexibleLoadConfig]] = None
    tariff: Optional[TariffConfig] = None
    weather_file: Optional[str] = None
    simulation_start: str = "2023-01-01"
    simulation_end: str = "2023-01-08"  # one week default
    # Legacy field used by some tests and local backend
    solar_generation_kw: Optional[float] = None


class GridBusMapping(BaseModel):
    """Mapping from building/community to pandapower bus."""

    building_id: str
    bus_idx: int
    phase: str = "all"  # a, b, c, all
    voltage_level: str = "LV"  # LV, MV


class PandapowerConfig(BaseModel):
    """pandapower network configuration."""

    network_type: str = "ieee_34"  # ieee_13, ieee_34, simbench, custom
    network_file: Optional[str] = None
    coordinate_system: Literal["geographic", "schematic"] = "schematic"
    bus_mappings: List[GridBusMapping] = Field(default_factory=list)
    slack_bus: int = 0
    voltage_limits: Dict[str, float] = Field(
        default_factory=lambda: {"min": 0.95, "max": 1.05}
    )
    line_loading_limit: float = 1.0  # per unit
    transformer_loading_limit: float = 1.0
    run_power_flow_every: int = 1  # every N timesteps


class DynamicPricingConfig(BaseModel):
    """Dynamic/LMP pricing configuration."""

    enabled: bool = False
    pricing_type: str = "lmp"  # lmp, dynamic_tariff, rtp
    lmp_update_interval_minutes: int = 15
    congestion_cost_method: str = "dc_approx"  # dc_approx, ac_full
    loss_factor: float = 1.0
    price_cap_per_kwh: Optional[float] = 1.0  # $/kWh cap
    fallback_to_tariff: bool = True  # Fallback to building tariffs if LMP unavailable


class EnergySharingConfig(BaseModel):
    """Local energy sharing and settlement configuration."""

    enabled: bool = False
    market_type: str = (
        "uniform_price"  # uniform_price, weighted, carbon_aware, fairness_aware, lmp
    )
    settlement_interval: str = "15min"  # 15min, hourly, daily
    export_limit_kw: Optional[float] = None
    import_limit_kw: Optional[float] = None
    dynamic_pricing: Optional[DynamicPricingConfig] = None

    @field_validator("export_limit_kw", "import_limit_kw")
    @classmethod
    def validate_limits(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v <= 0:
            raise ValueError("Limits must be positive")
        return v

    @field_validator("market_type")
    @classmethod
    def validate_market_type(cls, v: str) -> str:
        valid = {
            "uniform_price",
            "weighted",
            "carbon_aware",
            "fairness_aware",
            "lmp",
            "p2p",
        }
        if v not in valid:
            raise ValueError(f"market_type must be one of {valid}")
        return v


class FailureConfig(BaseModel):
    """Failure injection configuration."""

    failure_id: str
    asset_id: str
    failure_type: str  # pv_inverter, battery, ev_charger, sensor, grid_limit
    start_time: str  # HH:MM or timestep
    end_time: Optional[str] = None
    severity: float = 1.0  # 0-1, 1 = complete failure


class ScenarioConfig(BaseModel):
    """Complete scenario configuration."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    name: str
    description: str
    buildings: List[BuildingConfig] = Field(default_factory=list)
    pandapower: Optional[PandapowerConfig] = None
    energy_sharing: Optional[EnergySharingConfig] = None
    failures: List[FailureConfig] = Field(default_factory=list)
    community_import_limit_kw: Optional[float] = None
    community_export_limit_kw: Optional[float] = None

    @field_validator("community_import_limit_kw", "community_export_limit_kw")
    @classmethod
    def _positive_community_limits(cls, v):
        # Same contract as EnergySharingConfig: a negative community limit must
        # be NAMED at validation time (r04), not crash the controllers later in
        # a division (scale = import_limit / total_import -> ZeroDivisionError).
        if v is not None and v <= 0:
            raise ValueError("Limits must be positive")
        return v

    carbon_intensity_file: Optional[str] = None
    random_seed: int = 42
    timestep_minutes: int = 15
    effective_timestep_minutes: Optional[int] = None


def get_effective_timestep_minutes(scenario_config: Any) -> int:
    """Return the dataset-native step length used by the simulation.

    ``timestep_minutes`` is the configured value and may be stale relative to
    the dataset. The adapter writes ``effective_timestep_minutes`` once it has
    resolved the dataset; before that resolution, the configured value is the
    only available fallback. Both model and ``model_dump()`` inputs are
    accepted because accounting runs on both forms.
    """
    if isinstance(scenario_config, dict):
        effective = scenario_config.get("effective_timestep_minutes")
        configured = scenario_config.get("timestep_minutes", 15)
    else:
        effective = getattr(scenario_config, "effective_timestep_minutes", None)
        configured = getattr(scenario_config, "timestep_minutes", 15)
    minutes = int(effective if effective is not None else configured)
    if minutes <= 0:
        raise ValueError("Effective timestep must be positive")
    return minutes


def get_timestep_hours(scenario_config: Any) -> float:
    """Return hours per simulation step on the dataset-native basis."""
    return get_effective_timestep_minutes(scenario_config) / 60.0


def hour_of_day_from_step(timestep: int, hours_per_step: float) -> float:
    """Map a simulation step to its clock hour from an explicit step length.

    Callers that only receive the step duration (the coordination agents get
    it from the coordinator's context) use this form; callers that hold the
    scenario config should use :func:`get_hour_of_day` instead.
    """
    if hours_per_step <= 0.0:
        raise ValueError("hours_per_step must be positive")
    return (timestep * hours_per_step) % 24.0


def get_hour_of_day(scenario_config: Any, timestep: int) -> float:
    """Map a simulation step to its clock hour on the native-step basis."""
    return hour_of_day_from_step(timestep, get_timestep_hours(scenario_config))
