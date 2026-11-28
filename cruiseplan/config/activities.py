"""
Schema definitions for cruise configuration operations.

Defines Pydantic models that validate and parse YAML configuration data for
points, lines, and areas. These are the config layer that ensures
your YAML is structured correctly.

**Relationship to runtime/operations.py:**
- This module: Pydantic models that validate YAML → Python data
- runtime/operations.py: Runtime business objects that do the actual work

Example flow: YAML → PointDefinition (this module) → PointOperation (runtime)

Also includes base geographic models used throughout the validation system.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from cruiseplan.utils.coordinates import (
    CoordConverter,
    _validate_latitude,
    _validate_longitude,
    format_ddm_comment,
)

from .values import (
    DEFAULT_DEPTH,
    ActionEnum,
    AreaOperationTypeEnum,
    LineOperationTypeEnum,
    OperationTypeEnum,
)


class GeoPoint(BaseModel):
    """
    Internal representation of a geographic point.

    Represents a latitude/longitude coordinate pair with validation.

    Attributes
    ----------
    latitude : float
        Latitude in decimal degrees (-90 to 90).
    longitude : float
        Longitude in decimal degrees (-180 to 360).
    """

    latitude: float
    longitude: float
    # Display strings written by enrich (add_coordinate_displays); not serialized
    latitude_decmin: str | None = None
    longitude_decmin: str | None = None

    @field_validator("latitude")
    def validate_lat(cls, v: float) -> float:
        """Validate latitude using centralized coordinate utilities."""
        return _validate_latitude(v)

    @field_validator("longitude")
    def validate_lon(cls, v: float) -> float:
        """Validate longitude using centralized coordinate utilities."""
        return _validate_longitude(v)


class FlexibleLocationModel(BaseModel):
    """
    Base class that allows users to define location in multiple formats.

    Supports both explicit latitude/longitude fields, string format
    ("lat, lon"), and decmin format ("DD MM.MMM N/S") in YAML input
    for user convenience.

    Attributes
    ----------
    latitude : Optional[float]
        Latitude in decimal degrees.
    longitude : Optional[float]
        Longitude in decimal degrees.
    latitude_decmin : Optional[str]
        Latitude in degrees decimal minutes format (e.g., "65 14.640 N").
    longitude_decmin : Optional[str]
        Longitude in degrees decimal minutes format (e.g., "031 19.062 W").
    """

    latitude: float | None = None
    longitude: float | None = None
    latitude_decmin: str | None = None
    longitude_decmin: str | None = None

    @model_validator(mode="before")
    @classmethod
    def unify_coordinates(cls, data: object) -> object:
        """
        Unify different coordinate input formats.

        Handles explicit lat/lon fields, string position format,
        and decmin format fields.

        Parameters
        ----------
        data : object
            Raw input; dictionaries are processed, anything else is
            passed through to pydantic.

        Returns
        -------
        object
            Processed data with latitude and longitude fields.

        Raises
        ------
        ValueError
            If coordinate formats are invalid or incomplete.
        """
        if isinstance(data, dict):
            # Check for incomplete coordinate pairs
            has_lat = "latitude" in data and data["latitude"] is not None
            has_lon = "longitude" in data and data["longitude"] is not None
            has_lat_decmin = (
                "latitude_decmin" in data and data["latitude_decmin"] is not None
            )
            has_lon_decmin = (
                "longitude_decmin" in data and data["longitude_decmin"] is not None
            )

            # Check for incomplete decimal degree pairs
            if has_lat and not has_lon:
                msg = "Both latitude and longitude must be provided together"
                raise ValueError(msg)
            if has_lon and not has_lat:
                msg = "Both latitude and longitude must be provided together"
                raise ValueError(msg)

            # Check for incomplete decmin pairs
            if has_lat_decmin and not has_lon_decmin:
                msg = "Both latitude_decmin and longitude_decmin must be provided together"
                raise ValueError(msg)
            if has_lon_decmin and not has_lat_decmin:
                msg = "Both latitude_decmin and longitude_decmin must be provided together"
                raise ValueError(msg)

            # Convert decmin to decimal degrees if available and no decimal degrees provided
            if has_lat_decmin and has_lon_decmin and not has_lat and not has_lon:
                try:
                    data["latitude"] = CoordConverter.decmin_to_decimal_degrees(
                        data["latitude_decmin"]
                    )
                    data["longitude"] = CoordConverter.decmin_to_decimal_degrees(
                        data["longitude_decmin"]
                    )
                except ValueError as exc:
                    msg = f"Invalid decmin format: {exc}"
                    raise ValueError(msg) from exc

            # TODO: Remove in v0.4.0 - Legacy position format support
            # Case B: String Position (convert to lat/lon)
            if "position" in data and isinstance(data["position"], str):
                try:
                    lat, lon = map(float, data["position"].split(","))
                    data["latitude"] = lat
                    data["longitude"] = lon
                    del data["position"]  # Remove the position field
                except ValueError as exc:
                    msg = f"Invalid position string: '{data['position']}'. Expected 'lat, lon'"
                    raise ValueError(msg) from exc
        return data


class PointDefinition(FlexibleLocationModel):
    """
    Definition of a waypoint location with operation details.

    Unified definition for all point operations including CTD stations,
    moorings, ports, and navigation waypoints. Represents a specific
    geographic point where operations will be performed.

    Attributes
    ----------
    name : str
        Unique identifier for the waypoint.
    operation_type : OperationTypeEnum
        Type of scientific operation to perform.
    action : ActionEnum
        Specific action for the operation.
    operation_depth_m : Optional[float]
        Target operation depth (e.g., CTD cast depth) in meters.
    water_depth_m : Optional[float]
        Water depth at location (seafloor depth) in meters.
    duration_minutes : Optional[float]
        Manual duration override in minutes.
    delay_start_minutes : Optional[float]
        Minutes before this operation starts: positive, waiting at it (its own
        "Waiting before" record); negative, it started earlier (taken from the
        transit into it, then the operation before; warns).
    transit_minutes : Optional[float]
        Actual duration of the transit into this operation in minutes,
        replacing distance / speed (e.g. a faster or slower passage).
    time_window : Optional[str]
        When the operation may run: ``day`` (between the cruise's ``day_start_hour``
        and ``day_end_hour``), ``night`` or ``any``. Overrides the cruise-level
        ``time_windows`` for this operation type. The ship waits for the window.
    comment : Optional[str]
        Human-readable comment or description.
    equipment : Optional[str]
        Equipment required for the operation.
    position_string : Optional[str]
        Original position string for reference.
    history : Optional[str]
        Semicolon-delimited provenance string (e.g. how the point was created).
    bathymetry_source : Optional[str]
        Bathymetry dataset the water depth was read from (set by enrich).
    display_name : Optional[str]
        Human-readable display name (for ports).
    timezone : Optional[str]
        Timezone identifier (for ports).
    """

    name: str
    operation_type: OperationTypeEnum | None = None
    action: ActionEnum | None = None
    operation_depth_m: float | None = Field(
        None, description="Target operation depth in meters (e.g., CTD cast depth)"
    )
    water_depth_m: float | None = Field(
        None, description="Water depth at location (seafloor depth) in meters"
    )
    duration_minutes: float | None = None
    delay_start_minutes: float | None = None  # wait before the operation begins
    transit_minutes: float | None = Field(
        None, ge=0, description="Actual minutes of the transit into this point"
    )
    time_window: Literal["day", "night", "any"] | None = Field(
        None, description="When the operation may run: day, night or any"
    )
    comment: str | None = None
    equipment: str | None = None
    position_string: str | None = None
    history: str | None = None
    # Set by enrich when water_depth came from a bathymetry file
    bathymetry_source: str | None = None

    # Port-specific fields
    display_name: str | None = None
    timezone: str | None = None

    @field_validator("operation_depth_m")
    @classmethod
    def validate_operation_depth(cls, v: float | None) -> float | None:
        """Validate operation depth is positive."""
        if v is not None and v < 0:
            msg = "Operation depth must be positive"
            raise ValueError(msg)
        return v

    @field_validator("water_depth_m")
    @classmethod
    def validate_water_depth(cls, v: float | None) -> float | None:
        """Validate water depth is positive or the fill value DEFAULT_DEPTH."""
        if v is not None and v < 0 and v != DEFAULT_DEPTH:
            msg = f"Water depth must be positive (or the fill value {DEFAULT_DEPTH})"
            raise ValueError(msg)
        return v

    @field_validator("operation_type", mode="before")
    @classmethod
    def normalize_operation_type(cls, v: object) -> object:
        """Normalize operation_type for case-insensitive validation."""
        if isinstance(v, str):
            # Create case-insensitive mapping to correct enum values
            case_mapping = {
                "ctd": "CTD",
                "water_sampling": "water_sampling",
                "mooring": "mooring",
                "calibration": "calibration",
                "port": "port",
                "waypoint": "waypoint",
            }
            v_lower = v.lower()
            return case_mapping.get(v_lower, v)
        return v

    def get_ddm_comment(self) -> str:
        """
        Generate DDM (Degree Decimal Minutes) position comment.

        Returns
        -------
        str
            Position in DDM format for display.
        """
        if self.latitude is not None and self.longitude is not None:
            return format_ddm_comment(self.latitude, self.longitude)
        return ""


class LineDefinition(BaseModel):
    """
    Definition of a transect route for line operations.

    Represents a planned path between geographic points for scientific
    operations such as ADCP surveys, CTD sections, or towed instruments.
    Uses oceanographically correct terminology where "transect" refers
    to the spatial sampling path/route.

    Attributes
    ----------
    name : str
        Unique identifier for the transect.
    route : List[GeoPoint]
        List of waypoints defining the transect route.
    comment : Optional[str]
        Human-readable comment or description.
    vessel_speed_kt : Optional[float]
        Speed for this transect in knots.
    transit_minutes : Optional[float]
        Actual duration of the transit into this line in minutes.
    time_window : Optional[str]
        When the operation may run: ``day`` (between the cruise's ``day_start_hour``
        and ``day_end_hour``), ``night`` or ``any``. Overrides the cruise-level
        ``time_windows`` for this operation type. The ship waits for the window.
    operation_type : Optional[LineOperationTypeEnum]
        Type of operation for scientific transects.
    action : Optional[ActionEnum]
        Specific action for scientific transects.
    """

    name: str
    route: list[GeoPoint]
    comment: str | None = None
    vessel_speed_kt: float | None = None
    # Optional fields for scientific transects
    operation_type: LineOperationTypeEnum | None = None
    action: ActionEnum | None = None
    distance_between_stations_km: float | None = None
    transit_minutes: float | None = Field(
        None, ge=0, description="Actual minutes of the transit into this line"
    )
    time_window: Literal["day", "night", "any"] | None = Field(
        None, description="When the operation may run: day, night or any"
    )
    max_depth: float | None = None  # Override default depth for CTD sections

    @field_validator("route", mode="before")
    def parse_route_strings(cls, v: list[str | dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Parse route strings into GeoPoint objects.

        Parameters
        ----------
        v : List[Union[str, dict]]
            List of route points as strings or dictionaries.

        Returns
        -------
        List[dict]
            List of parsed route points.
        """
        # Allow list of strings ["lat,lon", "lat,lon"]
        parsed = []
        for point in v:
            if isinstance(point, str):
                try:
                    lat, lon = map(float, point.split(","))
                    parsed.append({"latitude": lat, "longitude": lon})
                except ValueError as exc:
                    msg = f"Invalid route point: '{point}'. Expected 'lat,lon'"
                    raise ValueError(msg) from exc
            else:
                parsed.append(point)
        return parsed

    @field_validator("vessel_speed_kt")
    @classmethod
    def validate_vessel_speed(cls, v: float | None) -> float | None:
        """Validate vessel speed is positive."""
        if v is not None and v <= 0:
            msg = "Vessel speed must be positive"
            raise ValueError(msg)
        return v


class AreaDefinition(BaseModel):
    """
    Definition of an area for survey operations.

    Represents a polygonal region for area-based scientific operations
    such as bathymetric surveys or habitat mapping.

    Attributes
    ----------
    name : str
        Unique identifier for the area.
    corners : List[GeoPoint]
        List of corner points defining the area boundary.
    comment : Optional[str]
        Human-readable comment or description.
    operation_type : Optional[AreaOperationTypeEnum]
        Type of operation for the area (default: "survey").
    action : Optional[ActionEnum]
        Specific action for the area operation.
    duration_minutes : Optional[float]
        Duration for the area operation in minutes.
    transit_minutes : Optional[float]
        Actual duration of the transit into this area in minutes.
    time_window : Optional[str]
        When the operation may run: ``day`` (between the cruise's ``day_start_hour``
        and ``day_end_hour``), ``night`` or ``any``. Overrides the cruise-level
        ``time_windows`` for this operation type. The ship waits for the window.
    """

    name: str
    corners: list[GeoPoint]
    comment: str | None = None
    operation_type: AreaOperationTypeEnum | None = AreaOperationTypeEnum.SURVEY
    action: ActionEnum | None = None
    duration_minutes: float | None = None
    transit_minutes: float | None = Field(
        None, ge=0, description="Actual minutes of the transit into this area"
    )
    time_window: Literal["day", "night", "any"] | None = Field(
        None, description="When the operation may run: day, night or any"
    )

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, v: float | None) -> float | None:
        """Validate duration is positive."""
        if v is not None and v <= 0:
            msg = "Duration must be positive"
            raise ValueError(msg)
        return v

    @field_validator("corners")
    @classmethod
    def validate_corners_minimum(cls, v: list[GeoPoint]) -> list[GeoPoint]:
        """Validate at least 3 corners for a valid area."""
        if len(v) < 3:
            msg = "Area must have at least 3 corners"
            raise ValueError(msg)
        return v
