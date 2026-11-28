"""
Duration calculations for cruise operations and activities.

This module provides time duration calculations for various cruise operations
including CTD profiling, vessel transit, and operational constraints based on
day/night windows. Uses configuration parameters for vessel speeds and CTD rates.
"""

from datetime import datetime, timedelta
from typing import Literal

from cruiseplan.config.cruise_config import CruiseConfig
from cruiseplan.utils.units import (
    hours_to_minutes,
    km_to_nm,
    rate_per_second_to_rate_per_minute,
)


class DurationCalculator:
    """
    Calculates time durations for cruise operations and activities.

    This class provides methods to calculate operation durations based on
    cruise configuration parameters including vessel speeds, CTD rates,
    and operational time windows.

    Attributes
    ----------
    config : CruiseConfig
        Cruise configuration object containing operational parameters.
    turnaround_time_minutes : float
        Turnaround added to each CTD cast: the leg value when given, else the
        cruise value.
    day_start_hour : int
        Hour when daytime operations begin (0-23).
    day_end_hour : int
        Hour when daytime operations end (0-23).
    """

    def __init__(
        self, config: CruiseConfig, turnaround_time_minutes: float | None = None
    ) -> None:
        self.config = config
        # A leg's turnaround time overrides the cruise value
        self.turnaround_time_minutes = (
            config.turnaround_time_minutes
            if turnaround_time_minutes is None
            else turnaround_time_minutes
        )
        # Pull from config (defaulting to 8/20 via Pydantic if not set)
        self.day_start_hour = config.day_start_hour
        self.day_end_hour = config.day_end_hour

    def calculate_ctd_time(self, depth: float) -> float:
        """
        Calculate CTD profiling duration including descent, ascent, and turnaround.

        Parameters
        ----------
        depth : float
            Water depth in meters.

        Returns
        -------
        float
            Total duration in minutes.

        Notes
        -----
        Formula: (Depth / Descent) + (Depth / Ascent) + Turnaround
        """
        if depth <= 0:
            return 0.0

        descent_m_sec = self.config.ctd_descent_rate_m_s
        ascent_m_sec = self.config.ctd_ascent_rate_m_s
        # Convert rates (m/s) to m/min
        descent_m_min = rate_per_second_to_rate_per_minute(descent_m_sec)
        ascent_m_min = rate_per_second_to_rate_per_minute(ascent_m_sec)

        # Avoid division by zero
        if descent_m_min <= 0 or ascent_m_min <= 0:
            return 0.0

        profile_time = (depth / descent_m_min) + (depth / ascent_m_min)
        return profile_time + self.turnaround_time_minutes

    def calculate_transit_time(
        self, distance_km: float, speed_knots: float | None = None
    ) -> float:
        """
        Calculate vessel transit duration based on distance and speed.

        Parameters
        ----------
        distance_km : float
            Distance to travel in kilometers.
        speed_knots : float, optional
            Vessel speed in knots. If None, uses config default.

        Returns
        -------
        float
            Transit duration in minutes.
        """
        speed = (
            speed_knots
            if speed_knots is not None
            else self.config.default_vessel_speed_kt
        )
        if speed <= 0:
            return 0.0

        distance_nm = km_to_nm(distance_km)
        duration_hours = distance_nm / speed
        return hours_to_minutes(duration_hours)

    def calculate_wait_time(
        self,
        arrival_dt: datetime,
        duration_minutes: float,
        required_window: Literal["day", "night"] | None = None,
    ) -> float:
        """
        Calculate wait time to align operations with day/night windows.

        Parameters
        ----------
        arrival_dt : datetime
            Arrival time at the operation location.
        duration_minutes : float
            Duration of the operation in minutes.
        required_window : {"day", "night"}, optional
            Required time window for the operation.

        Returns
        -------
        float
            Wait time in minutes before operation can begin.
        """
        return window_wait_minutes(
            arrival_dt,
            duration_minutes,
            required_window,
            self.day_start_hour,
            self.day_end_hour,
        )


def window_wait_minutes(
    arrival: datetime,
    duration_minutes: float,
    window: str | None,
    day_start_hour: int,
    day_end_hour: int,
) -> float:
    """
    Return the minutes to wait at *arrival* so an operation fits its window.

    A ``day`` operation must start at or after ``day_start_hour`` and end by
    ``day_end_hour`` on the same day; one that would end later waits for the
    next day's start. A ``night`` operation waits for ``day_end_hour`` when it
    arrives during the day. ``any`` or no window never waits. An operation
    longer than the day window cannot fit: it starts as soon as the window is
    open (at once if the ship is ready inside it) and runs over.

    Parameters
    ----------
    arrival : datetime
        When the ship is ready to start the operation.
    duration_minutes : float
        Duration of the operation in minutes.
    window : {"day", "night", "any"} or None
        Window the operation must run in.
    day_start_hour, day_end_hour : int
        Hours (0-23) bounding the day window, in the schedule's clock.

    Returns
    -------
    float
        Minutes to wait (0 when the operation fits as it is).
    """
    if window not in ("day", "night"):
        return 0.0
    day_start = arrival.replace(hour=day_start_hour, minute=0, second=0, microsecond=0)
    day_end = arrival.replace(hour=day_end_hour, minute=0, second=0, microsecond=0)
    if window == "night":
        if day_start <= arrival < day_end:
            return (day_end - arrival).total_seconds() / 60.0
        return 0.0
    if arrival < day_start:
        return (day_start - arrival).total_seconds() / 60.0
    longer_than_day = duration_minutes > (day_end - day_start).total_seconds() / 60.0
    if longer_than_day and arrival < day_end:
        return 0.0
    if arrival + timedelta(minutes=duration_minutes) <= day_end:
        return 0.0
    next_start = day_start + timedelta(days=1)
    return (next_start - arrival).total_seconds() / 60.0
