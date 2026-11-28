"""Old names kept for one release, in one table each; every use warns.

Names renamed for 0.6.0 are removed in :data:`REMOVED_IN`; names renamed
during 0.7 development (:data:`RENAMED_NEXT`) in :data:`REMOVED_IN_NEXT`.
The migration pages list every entry (a test checks it).
"""

import functools
import inspect
import warnings
from collections.abc import Callable
from typing import Any

#: The release that removes the 0.6.0 renames (every table except RENAMED_NEXT).
REMOVED_IN = "0.7.0"

#: The release that removes the names in :data:`RENAMED_NEXT`.
REMOVED_IN_NEXT = "0.8.0"

#: Old dotted API name -> what to use instead.
RENAMED: dict[str, str] = {
    "cruiseplan.CruiseSchedule": "cruiseplan.Timeline",
    "cruiseplan.timeline.CruiseSchedule": "cruiseplan.timeline.Timeline",
    "cruiseplan.timeline.scheduler.CruiseSchedule": "cruiseplan.timeline.Timeline",
}

#: Old dotted API name -> what to use instead, renamed during 0.7 development.
RENAMED_NEXT: dict[str, str] = {
    "cruiseplan.ValidationError": "cruiseplan.ConfigError",
    "cruiseplan.config.exceptions.ValidationError": "cruiseplan.exceptions.ConfigError",
    "cruiseplan.config.exceptions.FileError": "cruiseplan.exceptions.FileError",
    "cruiseplan.config.exceptions.BathymetryError": "cruiseplan.exceptions.BathymetryError",
    "cruiseplan.runtime.organizational.ReferenceError": (
        "cruiseplan.exceptions.UnresolvedReferenceError"
    ),
    "cruiseplan.StationplanResult": "cruiseplan.ForecastResult",
    "cruiseplan.stationplan_list": "cruiseplan.list_activities",
    "cruiseplan.api.stationplan_api.StationplanResult": (
        "cruiseplan.api.stationplan_api.ForecastResult"
    ),
    "cruiseplan.api.stationplan_api.stationplan_list": (
        "cruiseplan.api.stationplan_api.list_activities"
    ),
}

#: Old API name -> the call that replaces it, where the new API differs in shape.
#: Each old name still works as before until :data:`REMOVED_IN_NEXT`.
REPLACED_NEXT: dict[str, str] = {
    f"{module}.{old}": f"cruiseplan.forecast(..., {call})"
    for module in ("cruiseplan", "cruiseplan.api.stationplan_api")
    for old, call in (
        ("stationplan_forecast", "format='text'"),
        ("stationplan_tex", "format='tex'"),
        ("stationplan_forecast_tex", "format='tex', start_index=, start_time="),
        ("stationplan_waypoints", "format='waypoints'"),
        ("stationplan_forecast_kml", "format='kml'"),
        ("stationplan_forecast_png", "format='png'"),
    )
}

#: Old keyword of a verb -> new keyword, renamed during 0.7 development.
RENAMED_KEYWORDS_NEXT: dict[str, str] = {
    "config_file": "config_path",
    "schedule_file": "schedule_path",
}

#: Old YAML key -> new YAML key (the unit is in the name). The same old key
#: has the same new name wherever it appears (cruise, leg, point, line, area).
RENAMED_KEYS: dict[str, str] = {
    "duration": "duration_minutes",
    "delay_start": "delay_start_minutes",
    "buffer_time": "buffer_time_minutes",
    "turnaround_time": "turnaround_time_minutes",
    "water_depth": "water_depth_m",
    "operation_depth": "operation_depth_m",
    "vessel_speed": "vessel_speed_kt",
    "default_vessel_speed": "default_vessel_speed_kt",
    "distance_between_stations": "distance_between_stations_km",
    "default_distance_between_stations": "default_distance_between_stations_km",
    "ctd_descent_rate": "ctd_descent_rate_m_s",
    "ctd_ascent_rate": "ctd_ascent_rate_m_s",
}

#: YAML keys that are no longer read -> what to use instead. Dropped with a
#: warning until :data:`REMOVED_IN`, rejected after.
REMOVED_KEYS: dict[str, str] = {
    "delay_end": (
        "use delay_start_minutes on the next operation, buffer_time_minutes "
        "on the leg, or a longer duration_minutes"
    ),
}

#: Old dictionary key of a timeline record -> ActivityRecord attribute.
RECORD_KEYS: dict[str, str] = {
    "time": "start_time",
    "lat": "entry_lat",
    "lon": "entry_lon",
    "operation_type": "op_type",
    "delay_start": "delay_start_minutes",
    "water_depth": "water_depth_m",
    "operation_depth": "operation_depth_m",
}


def message(old: str) -> str:
    """Return the warning text for the deprecated API name *old*."""
    if old in RENAMED_NEXT or old in REPLACED_NEXT:
        new = RENAMED_NEXT.get(old) or REPLACED_NEXT[old]
        return f"{old} is deprecated and is removed in {REMOVED_IN_NEXT}; use {new}."
    return f"{old} is deprecated and is removed in {REMOVED_IN}; use {RENAMED[old]}."


def warn(old: str, *, stacklevel: int = 3) -> None:
    """Warn that the API name *old* (in :data:`RENAMED` or :data:`RENAMED_NEXT`) is deprecated."""
    warnings.warn(message(old), DeprecationWarning, stacklevel=stacklevel)


def key_message(old: str) -> str:
    """Return the warning text for the renamed YAML key *old*."""
    return (
        f"YAML key '{old}' is deprecated and is removed in {REMOVED_IN}; "
        f"use '{RENAMED_KEYS[old]}'"
    )


def removed_key_message(old: str) -> str:
    """Return the warning text for the removed YAML key *old*."""
    return (
        f"YAML key '{old}' is no longer read and is ignored (rejected from "
        f"{REMOVED_IN}): {REMOVED_KEYS[old]}"
    )


def record_key_message(key: str) -> str:
    """Return the warning text for dictionary access to a record."""
    attribute = RECORD_KEYS.get(key, key)
    return (
        f"ActivityRecord[{key!r}] is deprecated and is removed in {REMOVED_IN}; "
        f"use the attribute record.{attribute}."
    )


def warn_record_key(key: str) -> None:
    """Warn that a timeline record was read like a dictionary."""
    warnings.warn(record_key_message(key), DeprecationWarning, stacklevel=3)


def module_getattr(module: str, name: str, replacements: dict[str, object]) -> object:
    """
    Resolve a deprecated module attribute, warning once per use.

    Parameters
    ----------
    module : str
        Dotted name of the module whose ``__getattr__`` calls this.
    name : str
        The attribute asked for.
    replacements : dict
        Old attribute name -> the object that replaces it.

    Returns
    -------
    object
        The replacement object.

    Raises
    ------
    AttributeError
        If *name* is not a deprecated attribute of *module*.
    """
    old = f"{module}.{name}"
    known = old in RENAMED or old in RENAMED_NEXT or old in REPLACED_NEXT
    if known and name in replacements:
        warn(old, stacklevel=4)
        return replacements[name]
    raise AttributeError(f"module {module!r} has no attribute {name!r}")


def verb(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Accept a verb's old keywords and old positional calls, with a warning.

    The verbs take the thing they work on by position and every option by
    keyword.
    Until :data:`REMOVED_IN_NEXT`, a keyword in :data:`RENAMED_KEYWORDS_NEXT`
    and options given by position still work, each with a DeprecationWarning.

    Parameters
    ----------
    func : callable
        The verb, with its options keyword-only.

    Returns
    -------
    callable
        The verb, accepting the old calls.
    """
    params = inspect.signature(func).parameters.values()
    names = [p.name for p in params]
    n_positional = sum(p.kind is p.POSITIONAL_OR_KEYWORD for p in params)
    name = f"cruiseplan.{func.__name__}"

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - passes any verb's arguments through
        for old, new in RENAMED_KEYWORDS_NEXT.items():
            if old in kwargs:
                if new in kwargs:
                    raise TypeError(f"{name}() got both {old}= and {new}=")
                warnings.warn(
                    f"{name}({old}=) is deprecated and is removed in "
                    f"{REMOVED_IN_NEXT}; use {new}=.",
                    DeprecationWarning,
                    stacklevel=2,
                )
                kwargs[new] = kwargs.pop(old)
        if len(args) > n_positional:
            warnings.warn(
                f"{name}(): options given by position are deprecated and are "
                f"removed in {REMOVED_IN_NEXT}; give them by keyword.",
                DeprecationWarning,
                stacklevel=2,
            )
            for key, value in zip(
                names[n_positional:], args[n_positional:], strict=False
            ):
                if key in kwargs:
                    raise TypeError(f"{name}() got multiple values for {key}")
                kwargs[key] = value
            args = args[:n_positional]
        return func(*args, **kwargs)

    return wrapper
