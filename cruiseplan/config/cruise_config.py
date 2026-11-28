"""
Main cruise configuration and schedule organization models.

Defines the root CruiseConfig class and schedule organization models
(LegDefinition, ClusterDefinition) that represent the complete cruise
configuration file. This is the top-level YAML structure that contains
all cruise metadata, global catalog definitions, and schedule organization.
"""

import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from cruiseplan.config.values import (
    DEFAULT_CTD_RATE_M_S,
    DEFAULT_DAY_END_HR,
    DEFAULT_DAY_START_HR,
    DEFAULT_START_DATE,
    DEFAULT_STATION_SPACING_KM,
    DEFAULT_TURNAROUND_TIME_MIN,
    DEFAULT_VESSEL_SPEED_KT,
)

from .activities import AreaDefinition, LineDefinition, PointDefinition
from .values import StrategyEnum


class ClusterDefinition(BaseModel):
    """
    Definition of a cluster for operation boundary management.

    Clusters define boundaries for operation shuffling/reordering during scheduling.
    Operations within a cluster can be reordered according to the cluster's strategy,
    but cannot be mixed with operations from other clusters or the parent leg.

    Attributes
    ----------
    name : str
        Unique identifier for the cluster.
    description : Optional[str]
        Human-readable description of the cluster purpose.
    comment : Optional[str]
        Free-text comment, kept in the enriched YAML.
    strategy : StrategyEnum
        Scheduling strategy for the cluster (default: SEQUENTIAL).
    ordered : bool
        Whether operations should maintain their order (default: True).
    activities : List[dict]
        Unified list of all activities (stations, transits, areas) in this cluster.
    """

    name: str
    description: str | None = Field(
        None, description="Human-readable description of the cluster purpose"
    )
    comment: str | None = None
    strategy: StrategyEnum = Field(
        default=StrategyEnum.SEQUENTIAL,
        description="Scheduling strategy for operations within this cluster",
    )
    ordered: bool = Field(
        default=True,
        description="Whether operations should maintain their defined order",
    )

    # New activities-based architecture
    activities: list[str | dict[str, Any]] = Field(
        default_factory=list,
        description="Unified list of all activities in this cluster (can be string references or dict objects)",
    )

    model_config = ConfigDict(extra="allow")

    @model_validator(mode="after")
    def validate_cluster_activities(self) -> Self:
        """
        Validate cluster has activities and handle deprecated fields.

        Returns
        -------
        ClusterDefinition
            Validated cluster definition.

        Raises
        ------
        ValueError
            If cluster has no activities defined.
        """
        # Check for deprecated field usage and migrate to activities
        has_activities = bool(self.activities)

        if not has_activities:
            msg = f"Cluster '{self.name}' must have at least one activity"
            raise ValueError(msg)

        # Warning for deprecated usage would go here in production
        # (omitting to avoid import dependencies)

        return self

    @field_validator("strategy")
    @classmethod
    def validate_strategy(cls, v: StrategyEnum | str) -> StrategyEnum:
        """Ensure strategy is a valid StrategyEnum."""
        if isinstance(v, str):
            try:
                return StrategyEnum(v)
            except ValueError as exc:
                msg = f"Invalid strategy: {v}. Must be one of {list(StrategyEnum)}"
                raise ValueError(msg) from exc
        return v


class LegDefinition(BaseModel):
    """
    Definition of a maritime cruise leg (port-to-port segment).

    Represents a complete leg of the cruise from departure port to arrival port,
    containing all operations and clusters that occur during this segment.
    Maritime legs are always port-to-port with defined departure and arrival points.

    Attributes
    ----------
    name : str
        Unique identifier for the leg.
    description : Optional[str]
        Human-readable description of the leg.
    comment : Optional[str]
        Free-text comment, kept in the enriched YAML.
    departure_port : Union[str, PointDefinition]
        Required departure port for this leg.
    arrival_port : Union[str, PointDefinition]
        Required arrival port for this leg.
    vessel_speed_kt : Optional[float]
        Vessel speed for this leg in knots (inheritable from cruise).
    distance_between_stations_km : Optional[float]
        Station spacing for this leg in kilometers. Not yet used when lines are
        expanded into stations (the line's value, else the cruise default, is).
    turnaround_time_minutes : Optional[float]
        CTD turnaround time for this leg in minutes (overrides the cruise value).
    first_activity : Optional[str]
        First activity/navigation marker for this leg (routing only, not executed).
    last_activity : Optional[str]
        Last activity/navigation marker for this leg (routing only, not executed).
    strategy : Optional[StrategyEnum]
        Default scheduling strategy for the leg.
    ordered : Optional[bool]
        Whether the leg operations should be ordered.
    buffer_time_minutes : Optional[float]
        Contingency block in minutes, scheduled once after the leg's last
        operation and before the transit to the arrival port.
    delay_start_minutes : Optional[float]
        Delay before the leg departs in minutes (e.g. port clearance); a
        "Waiting before" record at the departure port.
    start_date, start_time : Optional[str]
        When the leg starts (``YYYY-MM-DD`` and ``HH:MM``, UTC; time default
        08:00). The leg waits at its departure port until then; a start
        before the previous leg's arrival is used with a warning.
    end_date, end_time : Optional[str]
        When the leg should end; a later arrival warns.
    activities : Optional[List[dict]]
        Unified list of all activities (points, lines, areas) in this leg.
    clusters : Optional[List[ClusterDefinition]]
        List of operation clusters in the leg.
    """

    name: str
    description: str | None = None
    comment: str | None = None

    # Required maritime port-to-port structure
    departure_port: str | PointDefinition
    arrival_port: str | PointDefinition

    # Inheritable cruise parameters
    vessel_speed_kt: float | None = Field(
        None, description="Vessel speed for this leg in knots"
    )
    distance_between_stations_km: float | None = Field(
        None, description="Default station spacing for this leg in kilometers"
    )
    turnaround_time_minutes: float | None = Field(
        None, description="CTD turnaround time for this leg in minutes"
    )

    # Navigation activities (not executed, routing only)
    first_activity: str | None = Field(
        None, description="First navigation activity for this leg (routing only)"
    )
    last_activity: str | None = Field(
        None, description="Last navigation activity for this leg (routing only)"
    )

    # Scheduling parameters
    strategy: StrategyEnum | None = Field(
        None, description="Default scheduling strategy for this leg"
    )
    ordered: bool | None = Field(
        None, description="Whether leg operations should maintain order"
    )
    buffer_time_minutes: float | None = Field(
        None,
        description="Contingency block (minutes) after the last operation of the leg",
    )
    delay_start_minutes: float | None = Field(
        None,
        ge=0,
        description="Delay before the leg departs (minutes), e.g. for port clearance",
    )
    start_date: str | None = Field(
        None, description="Date the leg starts (YYYY-MM-DD, or a full ISO time)"
    )
    start_time: str | None = Field(None, description="Time the leg starts (HH:MM)")
    end_date: str | None = Field(None, description="Date the leg should end")
    end_time: str | None = Field(None, description="Time the leg should end (HH:MM)")

    # Activity organization
    activities: list[str | dict[str, Any]] | None = Field(
        default_factory=list,
        description="Unified list of all activities in this leg (can be string references or dict objects)",
    )
    clusters: list[ClusterDefinition] | None = Field(
        default_factory=list, description="List of operation clusters"
    )

    model_config = ConfigDict(extra="allow")

    @field_validator("start_date", "start_time", "end_date", "end_time", mode="before")
    @classmethod
    def leg_time_as_text(cls, v: object) -> object:
        """Read unquoted YAML dates and times (date and time objects) as text."""
        if isinstance(v, datetime.datetime):
            return v.isoformat()
        if isinstance(v, datetime.date):
            return v.isoformat()
        if isinstance(v, datetime.time):
            return v.strftime("%H:%M")
        if isinstance(v, int) and not isinstance(v, bool):
            msg = "Write the time in quotes, e.g. start_time: '12:00'"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def validate_leg_times(self) -> Self:
        """Check the given start and end: a date with an optional HH:MM time."""
        for which in ("start", "end"):
            date = getattr(self, f"{which}_date")
            time = getattr(self, f"{which}_time")
            if time is not None and date is None:
                msg = f"Leg {self.name}: {which}_time needs a {which}_date"
                raise ValueError(msg)
            if date is None:
                continue
            try:
                if "T" in date:
                    datetime.datetime.fromisoformat(date.replace("Z", "+00:00"))
                else:
                    datetime.datetime.strptime(date, "%Y-%m-%d")
                if time is not None:
                    datetime.datetime.strptime(time, "%H:%M")
            except ValueError:
                msg = (
                    f"Leg {self.name}: {which}_date / {which}_time must be "
                    f"YYYY-MM-DD and HH:MM, or a full ISO time "
                    f"(got {date!r}, {time!r})"
                )
                raise ValueError(msg) from None
        return self

    @field_validator("departure_port", "arrival_port")
    @classmethod
    def validate_ports(cls, v: str | PointDefinition | None) -> str | PointDefinition:
        """Validate port references are not None."""
        if v is None:
            msg = "Departure and arrival ports are required for all legs"
            raise ValueError(msg)
        return v

    @field_validator("vessel_speed_kt")
    @classmethod
    def validate_vessel_speed(cls, v: float | None) -> float | None:
        """Validate vessel speed is positive."""
        if v is not None and v <= 0:
            msg = "Vessel speed must be positive"
            raise ValueError(msg)
        return v

    @field_validator("distance_between_stations_km")
    @classmethod
    def validate_station_spacing(cls, v: float | None) -> float | None:
        """Validate station spacing is positive."""
        if v is not None and v <= 0:
            msg = "Distance between stations must be positive"
            raise ValueError(msg)
        return v

    @field_validator("turnaround_time_minutes", "buffer_time_minutes")
    @classmethod
    def validate_time_fields(cls, v: float | None) -> float | None:
        """Validate time fields are non-negative."""
        if v is not None and v < 0:
            msg = "Time values must be non-negative"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def validate_leg_structure(self) -> Self:
        """
        Validate leg has valid structure and content.

        Returns
        -------
        LegDefinition
            Validated leg definition.

        Raises
        ------
        ValueError
            If leg structure is invalid.
        """
        return self


class CruiseConfig(BaseModel):
    """
    Root configuration model for cruise planning.

    Contains all the high-level parameters and definitions for a complete
    oceanographic cruise plan. Represents the top-level YAML structure
    with cruise metadata, global catalog, and schedule organization.

    Attributes
    ----------
    cruise_name : str
        Name of the cruise.
    description : Optional[str]
        Human-readable description of the cruise.
    default_vessel_speed_kt : float
        Default vessel speed in knots.
    default_distance_between_stations_km : float
        Default station spacing in kilometers.
    turnaround_time_minutes : float
        Time added to each depth-based CTD cast for turnaround, in minutes.
    ctd_descent_rate_m_s : float
        CTD descent rate in meters per second.
    ctd_ascent_rate_m_s : float
        CTD ascent rate in meters per second.
    day_start_hour : int
        Start hour for daytime operations (0-23).
    day_end_hour : int
        End hour for daytime operations (0-23).
    time_windows : Optional[dict]
        When operations of each type may run, by ``operation_type`` (e.g.
        ``{mooring: day}``): ``day`` is between ``day_start_hour`` and
        ``day_end_hour``, ``night`` is outside it. The ship waits for the window,
        and each wait is its own record. Hours are in the schedule's clock, which
        starts at ``start_time``. A point, line or area's own ``time_window``
        overrides this.
    start_date : str
        Cruise start date.
    start_time : Optional[str]
        Cruise start time.
    departure_port : Optional[Union[str, PointDefinition]]
        Port where the cruise begins.
    arrival_port : Optional[Union[str, PointDefinition]]
        Port where the cruise ends.
    points : Optional[List[PointDefinition]]
        Global catalog of point definitions.
    lines : Optional[List[LineDefinition]]
        Global catalog of line definitions.
    areas : Optional[List[AreaDefinition]]
        Global catalog of area definitions.
    ports : Optional[List[WaypointDefinition]]
        Global catalog of port definitions.
    legs : Optional[List[LegDefinition]]
        List of cruise legs for schedule organization.
    bathymetry_provenance : Optional[dict]
        Bathymetry source, file and counts recorded by enrich.
    source_config_provenance : Optional[dict]
        Source file, SHA-256 and creation time, set when a schedule is computed.
    """

    cruise_name: str  # TODO: Decide if needed as default - could use "Untitled Cruise"
    description: str | None = None

    # --- LOGIC CONSTRAINTS ---
    default_vessel_speed_kt: float = (
        DEFAULT_VESSEL_SPEED_KT  # TODO: Decide if needed as default
    )
    default_distance_between_stations_km: float = DEFAULT_STATION_SPACING_KM
    turnaround_time_minutes: float = DEFAULT_TURNAROUND_TIME_MIN
    ctd_descent_rate_m_s: float = DEFAULT_CTD_RATE_M_S
    ctd_ascent_rate_m_s: float = DEFAULT_CTD_RATE_M_S

    # Configuration "daylight" or "dayshift" window for moorings
    day_start_hour: int = DEFAULT_DAY_START_HR  # Default 08:00
    day_end_hour: int = DEFAULT_DAY_END_HR  # Default 20:00
    time_windows: dict[str, Literal["day", "night", "any"]] | None = None

    start_date: str = DEFAULT_START_DATE
    start_time: str | None = "08:00"

    # Port definitions for single-leg cruises
    departure_port: str | PointDefinition | None = Field(
        None,
        description="Port where the cruise begins (can be global port reference). Required for single-leg cruises, forbidden for multi-leg cruises.",
    )
    arrival_port: str | PointDefinition | None = Field(
        None,
        description="Port where the cruise ends (can be global port reference). Required for single-leg cruises, forbidden for multi-leg cruises.",
    )

    # Global catalog definitions
    points: list[PointDefinition] | None = Field(
        default_factory=list, description="Global catalog of point definitions"
    )
    lines: list[LineDefinition] | None = Field(
        default_factory=list, description="Global catalog of line definitions"
    )
    areas: list[AreaDefinition] | None = Field(
        default_factory=list, description="Global catalog of area definitions"
    )
    ports: list[PointDefinition] | None = Field(
        default_factory=list, description="Global catalog of port definitions"
    )

    # Schedule organization
    legs: list[LegDefinition] | None = Field(
        default_factory=list,
        description="List of cruise legs for schedule organization",
    )

    # Where the water depths came from (written by enrich)
    bathymetry_provenance: dict[str, Any] | None = Field(
        None, description="Bathymetry source, file and counts recorded by enrich"
    )
    # Configuration file name, hash and time, set when a schedule is computed
    source_config_provenance: dict[str, Any] | None = Field(
        None, description="Source file, SHA-256 and creation time (not written to YAML)"
    )

    model_config = ConfigDict(extra="allow")

    @model_validator(mode="after")
    def validate_cruise_structure(self) -> Self:
        """
        Validate overall cruise configuration structure.

        Returns
        -------
        CruiseConfig
            Validated cruise configuration.

        Raises
        ------
        ValueError
            If cruise structure is invalid.
        """
        # Basic validation - more complex validators can be added later
        if not self.cruise_name.strip():
            msg = "Cruise name cannot be empty"
            raise ValueError(msg)

        if self.default_vessel_speed_kt <= 0:
            msg = "Default vessel speed must be positive"
            raise ValueError(msg)

        if not 0 <= self.day_start_hour < self.day_end_hour <= 23:
            msg = (
                f"day_start_hour ({self.day_start_hour}) must be before day_end_hour "
                f"({self.day_end_hour}), both hours 0-23; a day window that runs "
                "past midnight is not supported"
            )
            raise ValueError(msg)

        if self.default_distance_between_stations_km <= 0:
            msg = "Default distance between stations must be positive"
            raise ValueError(msg)

        return self
