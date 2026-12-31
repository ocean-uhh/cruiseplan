"""
Interactive Map Generation System.

Generates interactive Leaflet maps from cruise track data using Folium.
Creates HTML files with embedded JavaScript for web-based geographic visualization
of cruise operations and tracks.

Notes
-----
Maps are centered on the first track's average position. Multiple tracks are
displayed with different colors. Requires internet connection for tile loading
when viewing the generated HTML files.
"""

import logging
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import folium
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.axes import Axes
from matplotlib.ticker import FuncFormatter
from scipy.ndimage import gaussian_filter

from cruiseplan.data.bathymetry import get_bathymetry_manager
from cruiseplan.data.eez_boundaries import load_eez_data
from cruiseplan.timeline.record import ActivityRecord, Timeline
from cruiseplan.utils.plot_config import (
    create_bathymetry_colormap,
    get_plot_style,
)

if TYPE_CHECKING:
    from cruiseplan.config.activities import PointDefinition
    from cruiseplan.runtime.cruise import CruiseInstance

    # A data source for map extraction: a cruise, a timeline, or
    # {"timeline": [...], "cruise": CruiseInstance | None}.
    MapDataSource = CruiseInstance | Timeline | dict[str, Any]

logger = logging.getLogger(__name__)

#: Style file of the PNG maps (fonts, line widths, 150 dpi).
MAP_STYLE_PATH = Path(__file__).with_name("map.mplstyle")
#: Width and greatest height of a PNG map, inches (two-thirds of a page).
MAP_SIZE_INCHES = 6.0
#: Font sizes (points) a style file can't set: contour labels and station names.
CONTOUR_LABEL_FONTSIZE = 8
STATION_LABEL_FONTSIZE = 6


# ============================================================================
# MAP DATA EXTRACTION FUNCTIONS
# ============================================================================


def extract_points_from_cruise(
    cruise: "CruiseInstance", include_ports: bool = True
) -> list[dict[str, Any]]:
    """
    Extract point features (stations, moorings, optionally ports) from cruise configuration.

    Parameters
    ----------
    cruise : Cruise
        Cruise object with station registry and configuration
    include_ports : bool, optional
        Whether to include departure/arrival ports (default True)

    Returns
    -------
    List[Dict[str, Any]]
        List of point dictionaries with keys: name, lat, lon, entity_type, operation_type, action
    """
    points = []

    # Extract stations
    if hasattr(cruise, "point_registry") and cruise.point_registry:
        for station_name, station in cruise.point_registry.items():
            lat = station.latitude
            lon = station.longitude
            # Determine entity type based on operation type
            operation_type = getattr(station, "operation_type", "station")
            entity_type = "mooring" if operation_type == "mooring" else "station"

            points.append(
                {
                    "name": station_name,
                    "lat": lat,
                    "lon": lon,
                    "entity_type": entity_type,
                    "operation_type": operation_type,
                    "action": getattr(station, "action", None),
                    "depth": getattr(
                        station, "water_depth_m", getattr(station, "depth", None)
                    ),
                }
            )

    # Extract moorings
    if hasattr(cruise, "mooring_registry") and cruise.mooring_registry:
        for mooring_name, mooring in cruise.mooring_registry.items():
            lat = mooring.latitude
            lon = mooring.longitude
            points.append(
                {
                    "name": mooring_name,
                    "lat": lat,
                    "lon": lon,
                    "entity_type": "mooring",
                    "operation_type": getattr(mooring, "operation_type", "mooring"),
                    "action": getattr(mooring, "action", None),
                    "depth": getattr(
                        mooring, "water_depth_m", getattr(mooring, "depth", None)
                    ),
                }
            )

    # Extract ports (optional)
    if include_ports:

        def _extract_port(
            port: "PointDefinition | str | None", entity_type: str
        ) -> dict[str, Any] | None:
            if not port or not hasattr(port, "latitude") or port.latitude is None:
                return None
            port_label = (getattr(port, "display_name", port.name) or port.name).split(
                ","
            )[0]
            return {
                "name": port_label,
                "lat": port.latitude,
                "lon": port.longitude,
                "entity_type": entity_type,
                "operation_type": "port",
                "action": None,
                "depth": None,
            }

        # Collect candidate port objects from top-level config and all legs,
        # deduplicating by (lat, lon) so the same port doesn't appear twice.
        seen_coords: set[tuple[float, float]] = set()

        def _add_port(port: "PointDefinition | str | None", entity_type: str) -> None:
            entry = _extract_port(port, entity_type)
            if entry is None:
                return
            key = (entry["lat"], entry["lon"])
            if key not in seen_coords:
                seen_coords.add(key)
                points.append(entry)

        # Top-level cruise config ports (single-leg / legacy)
        _add_port(getattr(cruise.config, "departure_port", None), "departure_port")
        _add_port(getattr(cruise.config, "arrival_port", None), "arrival_port")

        # Leg-level ports (the common case)
        for leg in getattr(cruise.config, "legs", None) or []:
            _add_port(getattr(leg, "departure_port", None), "departure_port")
            _add_port(getattr(leg, "arrival_port", None), "arrival_port")

    return points


def extract_lines_from_cruise(cruise: "CruiseInstance") -> list[dict[str, Any]]:
    """
    Extract line features (scientific transits, cruise tracks) from cruise configuration.

    Parameters
    ----------
    cruise : Cruise
        Cruise object with config containing transits

    Returns
    -------
    List[Dict[str, Any]]
        List of line dictionaries with keys: name, waypoints, entity_type, operation_type, action
    """
    lines = []

    # Extract scientific transects with routes from config
    if (
        hasattr(cruise, "config")
        and hasattr(cruise.config, "lines")
        and cruise.config.lines
    ):
        for line in cruise.config.lines:
            if hasattr(line, "route") and line.route and len(line.route) >= 2:
                waypoints = [
                    {"lat": waypoint.latitude, "lon": waypoint.longitude}
                    for waypoint in line.route
                ]

                lines.append(
                    {
                        "name": line.name,
                        "waypoints": waypoints,
                        "entity_type": "line",
                        "operation_type": getattr(line, "operation_type", None),
                        "action": getattr(line, "action", None),
                        "vessel_speed": getattr(line, "vessel_speed_kt", None),
                    }
                )

    return lines


def extract_areas_from_timeline(timeline_data: Timeline) -> list[dict[str, Any]]:
    """
    Extract area features from timeline records.

    Records carry no corner geometry, so there are none; areas are drawn from
    the cruise configuration (``extract_areas_from_cruise``).

    Parameters
    ----------
    timeline_data : Timeline
        Timeline records.

    Returns
    -------
    list of dict
        Always empty.
    """
    del timeline_data
    return []


def extract_areas_from_cruise(cruise: "CruiseInstance") -> list[dict[str, Any]]:
    """
    Extract area features (survey areas, polygons) from cruise configuration.

    Parameters
    ----------
    cruise : Cruise
        Cruise object with config containing areas

    Returns
    -------
    List[Dict[str, Any]]
        List of area dictionaries with keys: name, corners, entity_type, operation_type, action
    """
    areas = []

    # Extract survey areas with corners from config
    if (
        hasattr(cruise, "config")
        and hasattr(cruise.config, "areas")
        and cruise.config.areas
    ):
        for area in cruise.config.areas:
            if hasattr(area, "corners") and area.corners and len(area.corners) >= 3:
                corners = [
                    {"lat": corner.latitude, "lon": corner.longitude}
                    for corner in area.corners
                ]

                areas.append(
                    {
                        "name": area.name,
                        "corners": corners,
                        "entity_type": "area",
                        "operation_type": getattr(area, "operation_type", "survey"),
                        "action": getattr(area, "action", None),
                        "duration": getattr(area, "duration_minutes", None),
                    }
                )

    return areas


def calculate_optimal_figsize(
    display_bounds: tuple[float, float, float, float],
    base_width: float = MAP_SIZE_INCHES,
    max_height: float = MAP_SIZE_INCHES,
    min_height: float = 2.0,
) -> tuple[float, float]:
    """
    Calculate figure size that matches geographic aspect ratio.

    This prevents aspect ratio conflicts between matplotlib's figure
    and the geographic extent of the map.

    Parameters
    ----------
    display_bounds : tuple
        (longitude_min, longitude_max, latitude_min, latitude_max) in degrees
    base_width : float, optional
        Figure width in inches (default :data:`MAP_SIZE_INCHES`, 6 in).
    max_height : float, optional
        Maximum figure height in inches (default 6); a taller map gets a
        narrower figure.
    min_height : float, optional
        Minimum figure height in inches (default 2.0); the width is kept.

    Returns
    -------
    tuple
        (width, height) in inches optimized for geographic extent
    """
    longitude_min, longitude_max, latitude_min, latitude_max = display_bounds

    # Calculate geographic ranges
    latitude_range = latitude_max - latitude_min
    longitude_range = longitude_max - longitude_min

    if latitude_range <= 0 or longitude_range <= 0:
        return (base_width, base_width * 0.75)  # Default 4:3 ratio

    # Adjust longitude range for latitude compression at mid-latitude
    latitude_mid = (latitude_min + latitude_max) / 2
    latitude_mid = max(-85.0, min(85.0, latitude_mid))  # Clamp to avoid polar issues
    cos_latitude = math.cos(math.radians(abs(latitude_mid)))
    effective_longitude_range = longitude_range * cos_latitude

    # Calculate geographic aspect ratio (width / height)
    geo_aspect = effective_longitude_range / latitude_range
    geo_aspect = max(0.1, min(geo_aspect, 10.0))  # Reasonable bounds

    # Calculate figure dimensions
    width = base_width
    height = width / geo_aspect

    # Apply constraints
    if height > max_height:
        height = max_height
        width = height * geo_aspect
    elif height < min_height:
        height = min_height

    logger.debug(
        f"Geographic aspect ratio: {geo_aspect:.2f}, Figure size: {width:.1f}x{height:.1f}"
    )
    return (width, height)


def _has_position(record: ActivityRecord) -> bool:
    """Return False for a record at (0, 0), which marks a missing position."""
    return not (record.entry_lat == 0.0 and record.entry_lon == 0.0)


def extract_points_from_timeline(
    timeline: Timeline, include_ports: bool = True
) -> list[dict[str, Any]]:
    """
    Extract point features (stations, moorings, ports, other operations).

    Parameters
    ----------
    timeline : Timeline
        Timeline records.
    include_ports : bool, optional
        Whether to include port records. Default is True.

    Returns
    -------
    list of dict
        Point dictionaries with keys: name, lat, lon, entity_type,
        operation_type, action, depth.
    """
    entity_types = {"station": "station", "mooring": "mooring"}
    points = []
    for i, record in enumerate(timeline):
        # Lines and areas are drawn by the track and area layers, not as points
        skip = {"transit", "buffer", "wait", "line", "area"}
        if record.kind in skip or not _has_position(record):
            continue
        if record.kind == "port":
            if not include_ports:
                continue
            # A port that opens its leg is the departure, otherwise the arrival
            later = timeline[i + 1 :]
            opens_leg = bool(later) and later[0].leg_name == record.leg_name
            entity_type = "departure_port" if opens_leg else "arrival_port"
        else:
            entity_type = entity_types.get(record.kind, "activity")
        points.append(
            {
                "name": record.label,
                "lat": float(record.entry_lat),
                "lon": float(record.entry_lon),
                "entity_type": entity_type,
                "operation_type": record.op_type,
                "action": record.action,
                "depth": record.water_depth_m,
            }
        )
    return points


def extract_lines_from_timeline(timeline: Timeline) -> list[dict[str, Any]]:
    """
    Extract the cruise track: the entry positions of the records in order.

    Parameters
    ----------
    timeline : Timeline
        Timeline records.

    Returns
    -------
    list of dict
        One cruise-track line (when there are at least two positions).
    """
    waypoints = [
        {"lat": float(r.entry_lat), "lon": float(r.entry_lon)}
        for r in timeline
        if _has_position(r)
    ]
    if len(waypoints) < 2:
        return []
    return [
        {
            "name": "Cruise Track",
            "waypoints": waypoints,
            "entity_type": "cruise_track",
            "operation_type": "cruise_track",
            "action": None,
        }
    ]


def extract_map_data(
    data_source: "MapDataSource",
    source_type: str = "cruise",
    include_ports: bool = True,
) -> dict[str, Any]:
    """
    Extract all map features (points, lines, areas) from cruise config or timeline.

    Parameters
    ----------
    data_source : Cruise or list
        Either a Cruise object or timeline list
    source_type : str, optional
        "cruise" for Cruise object, "timeline" for timeline list
    include_ports : bool, optional
        Whether to include departure/arrival ports (default True)

    Returns
    -------
    dict
        Dictionary with keys: points, lines, areas, title, bounds
    """
    if source_type == "cruise":
        # Extract structured data using new functions
        points = extract_points_from_cruise(data_source, include_ports=include_ports)
        lines = extract_lines_from_cruise(data_source)
        areas = extract_areas_from_cruise(data_source)
        title = f"{data_source.config.cruise_name}\nCruise Track with Bathymetry"

    elif source_type == "timeline":
        points, lines, areas = _timeline_map_elements(data_source, include_ports)
        title = "Cruise Schedule\nOperations Timeline with Bathymetry"

    else:
        raise ValueError(f"Unknown source_type: {source_type}")

    bounds = _element_bounds(points, lines, areas)

    return {
        "points": points,
        "lines": lines,
        "areas": areas,
        "title": title,
        "bounds": bounds,
    }


def _timeline_map_elements(
    data_source: dict | list, include_ports: bool
) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Return the points, lines and areas of a timeline source.

    *data_source* is a list of records, or a dict with ``timeline`` (and
    optionally ``cruise``, whose lines and areas are then used too).
    """
    # Handle both dictionary with 'timeline' key and direct list formats
    if isinstance(data_source, dict) and "timeline" in data_source:
        timeline_data = data_source["timeline"]
        # Try to access cruise object for area geometry
        cruise_obj = data_source.get("cruise", None)
    elif isinstance(data_source, list):
        timeline_data = data_source
        cruise_obj = None
    else:
        timeline_data = []
        cruise_obj = None

    # Extract points from timeline activities
    points = extract_points_from_timeline(timeline_data, include_ports=include_ports)

    # Extract lines from both sources to get complete transit picture
    if cruise_obj:
        # Get scientific transits from cruise config
        scientific_lines = extract_lines_from_cruise(cruise_obj)
        # Get navigation transits from timeline
        navigation_lines = extract_lines_from_timeline(timeline_data)
        # Combine both types of lines
        lines = scientific_lines + navigation_lines
        areas = extract_areas_from_cruise(cruise_obj)
    else:
        lines = extract_lines_from_timeline(timeline_data)
        areas = extract_areas_from_timeline(timeline_data)
    return points, lines, areas


def _element_bounds(
    points: list[dict], lines: list[dict], areas: list[dict]
) -> tuple[float, float, float, float] | None:
    """Return (min_lon, max_lon, min_lat, max_lat) of all points, waypoints and corners; None without any."""
    # Calculate bounds from all coordinate data
    all_lats = []
    all_lons = []

    # Add point coordinates
    for point in points:
        all_lats.append(point["lat"])
        all_lons.append(point["lon"])

    # Add line coordinates
    for line in lines:
        for waypoint in line["waypoints"]:
            all_lats.append(waypoint["lat"])
            all_lons.append(waypoint["lon"])

    # Add area coordinates
    for area in areas:
        for corner in area["corners"]:
            all_lats.append(corner["lat"])
            all_lons.append(corner["lon"])

    # Calculate bounds
    bounds = None
    if all_lats and all_lons:
        bounds = (min(all_lons), max(all_lons), min(all_lats), max(all_lats))
    return bounds


def depth_levels(max_depth: float) -> list[float]:
    """
    Return filled-contour levels (elevation, m) from -max_depth to +200 m.

    The step is a round number (1, 2, 2.5 or 5 times a power of ten) giving
    5 to 10 bands of water; the deepest level is -max_depth rounded down to
    the step. Two levels, 0 and +200 m, close the water bands and show land.

    Parameters
    ----------
    max_depth : float
        Deepest water depth to colour, in m, positive down.

    Returns
    -------
    list[float]
        Contour levels in m of elevation, increasing, 0 and 200 last.
    """
    raw_step = max_depth / 10.0
    magnitude = 10 ** math.floor(math.log10(raw_step))
    step = next(f * magnitude for f in (1, 2, 2.5, 5, 10) if raw_step <= f * magnitude)
    bands = math.ceil(max_depth / step - 1e-9)
    return [-(bands - i) * step for i in range(bands)] + [0, 200]


def _deepest_in_view(
    longitudes: np.ndarray,
    latitudes: np.ndarray,
    elevation: np.ndarray,
    view_bounds: tuple[float, float, float, float] | None,
) -> float:
    """Return the deepest water depth (m, positive down) inside *view_bounds*, at least 10 m; masked and NaN cells are skipped."""
    elevation = np.ma.masked_invalid(elevation)
    in_view = np.ones(elevation.shape, dtype=bool)
    if view_bounds is not None:
        longitude_min, longitude_max, latitude_min, latitude_max = view_bounds
        in_view = (longitudes >= longitude_min) & (longitudes <= longitude_max)
        in_view &= (latitudes >= latitude_min) & (latitudes <= latitude_max)
    return max(10.0, -float(elevation[in_view].min()))


def plot_bathymetry(
    ax: Axes,
    bathy_min_lon: float,
    bathy_max_lon: float,
    bathy_min_lat: float,
    bathy_max_lat: float,
    bathy_source: str = "gebco2025",
    bathy_stride: int = 5,
    bathy_dir: str = "data/bathymetry",
    custom_contours: list | None = None,
    max_depth: int | None = None,
    view_bounds: tuple[float, float, float, float] | None = None,
    contour_smoothing_cells: float = 0,
) -> bool:
    """
    Plot bathymetry contours on a matplotlib axis.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        The matplotlib axis to plot on
    bathy_min_lon, bathy_max_lon : float
        Longitude bounds for bathymetry data
    bathy_min_lat, bathy_max_lat : float
        Latitude bounds for bathymetry data
    bathy_source : str, optional
        Bathymetry dataset to use (default "gebco2025")
    bathy_stride : int, optional
        Downsampling factor for bathymetry (default 5)
    bathy_dir : str, optional
        Directory containing bathymetry data (default "data/bathymetry")
    custom_contours : list, optional
        Extra depth contours (m, positive down) drawn over the bathymetry.
    max_depth : int, optional
        Maximum water depth (m) for the colour scale, which then spans
        -max_depth to +200 m. When None, the deepest point inside
        *view_bounds* is used.
    view_bounds : tuple of float, optional
        (longitude_min, longitude_max, latitude_min, latitude_max) of the map shown, in degrees; the
        depth range for the colour scale is taken inside it. None uses the
        whole grid.
    contour_smoothing_cells : float, optional
        Width (standard deviation, in grid cells) of the Gaussian smoothing
        applied to the grid for the line contours only; 0 (default) draws them
        from the grid as read.

    Returns
    -------
    bool
        True if bathymetry was successfully plotted, False otherwise
    """
    try:
        logger.info(
            f"Loading bathymetry for region: {bathy_min_lat:.1f}°-{bathy_max_lat:.1f}°N, {bathy_min_lon:.1f}°-{bathy_max_lon:.1f}°E"
        )

        # Initialize bathymetry
        bathymetry = get_bathymetry_manager(bathy_source, bathy_dir)
        bathy_data = bathymetry.get_grid_subset(
            lat_min=bathy_min_lat,
            lat_max=bathy_max_lat,
            lon_min=bathy_min_lon,
            lon_max=bathy_max_lon,
            stride=bathy_stride,
        )

        if bathy_data is None or np.size(bathy_data[2]) == 0:
            logger.warning(
                f"No {bathy_source} bathymetry for this region; map drawn without it"
            )
            return False

        longitude_grid, latitude_grid, elevation_grid = bathy_data

        if max_depth is None:
            max_depth = _deepest_in_view(
                longitude_grid, latitude_grid, elevation_grid, view_bounds
            )
        elif max_depth <= 0:
            raise ValueError(f"max_depth must be a positive integer, got {max_depth}")
        filled_levels = depth_levels(max_depth)
        # The colour scale spans the deepest level to +200 m, so the colours
        # follow the depths on this map.
        cmap = create_bathymetry_colormap(max_depth=-filled_levels[0])
        norm = mcolors.Normalize(vmin=filled_levels[0], vmax=200)

        cs_filled = ax.contourf(
            longitude_grid,
            latitude_grid,
            elevation_grid,
            levels=filled_levels,
            cmap=cmap,
            norm=norm,
            extend="both",
        )

        # Add custom line contours if specified
        if custom_contours:
            try:
                # Convert positive depths to negative values and sort
                line_levels = [-abs(depth) for depth in custom_contours]
                line_levels = sorted(
                    line_levels
                )  # Sort in ascending order (most negative first)
                logger.info(f"Adding custom bathymetry line contours: {line_levels}")

                line_grid = (
                    gaussian_filter(elevation_grid, contour_smoothing_cells)
                    if contour_smoothing_cells > 0
                    else elevation_grid
                )
                cs_lines = ax.contour(
                    longitude_grid,
                    latitude_grid,
                    line_grid,
                    levels=line_levels,
                    colors="black",
                    linewidths=0.8,
                    linestyles="solid",
                    alpha=0.9,
                )
                # Add labels to the line contours
                ax.clabel(
                    cs_lines,
                    inline=True,
                    fontsize=CONTOUR_LABEL_FONTSIZE,
                    fmt=_format_depth,
                )

            except (ValueError, TypeError) as e:
                logger.warning(
                    f"Invalid custom contour values '{custom_contours}': {e}"
                )
                logger.warning("Skipping custom line contours")

        logger.info("Added bathymetry contours covering full region")
        return cs_filled  # Return contour object for colorbar creation later

    except Exception as e:  # noqa: BLE001 - optional bathymetry layer; map is drawn without it
        logger.warning(f"Bathymetry plotting failed: {e}")
        return False


def plot_cruise_elements(
    ax: Axes,
    map_data: dict[str, Any],
    display_bounds: tuple[float, float, float, float],
    no_title: bool = False,
    no_labels: bool = False,
    no_legend: bool = False,
) -> None:
    """
    Plot stations, ports, transit lines, and areas on a matplotlib axis using structured map data.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        The matplotlib axis to plot on
    map_data : Dict[str, Any]
        Structured map data with 'points', 'lines', 'areas', 'title', and 'bounds'
    display_bounds : tuple
        (min_lon, max_lon, min_lat, max_lat) for display area
    no_title : bool, optional
        Omit the map title (default False).
    no_labels : bool, optional
        Omit station name annotations (default False).
    no_legend : bool, optional
        Omit the legend (default False).
    """
    _set_extent(ax, display_bounds)
    # Track which legend labels have been added
    legend_labels_added: set[str] = set()
    # Areas first so they appear behind other elements
    _plot_areas(ax, map_data.get("areas", []), legend_labels_added)
    _plot_lines(ax, map_data.get("lines", []), legend_labels_added)
    _plot_points(
        ax, map_data.get("points", []), legend_labels_added, no_labels=no_labels
    )

    # Set labels and title
    ax.set_xlabel("Longitude (°)")
    ax.set_ylabel("Latitude (°)")
    if not no_title:
        ax.set_title(map_data.get("title", "Cruise Plan Map"), fontweight="bold")

    # Add grid and legend
    ax.grid(True, alpha=0.3, zorder=0)
    if legend_labels_added and not no_legend:
        ax.legend(loc="upper right", frameon=True, fancybox=True, shadow=True)

    logger.info(
        f"Map displayed with {len(map_data.get('points', []))} points, {len(map_data.get('lines', []))} lines, {len(map_data.get('areas', []))} areas"
    )


def _format_depth(elevation: float) -> str:
    """
    Return a contour label in depth (m, positive down) for an elevation level.

    Parameters
    ----------
    elevation : float
        Contour level as elevation in m, negative below sea level.

    Returns
    -------
    str
        Depth in m as a whole number, e.g. ``"2500"`` for an elevation of -2500,
        and ``"0"`` (not ``"-0"``) at sea level.
    """
    return f"{-elevation + 0.0:.0f}"


def _format_depth_tick(elevation: float, _pos: int | None = None) -> str:
    """
    Return a colorbar tick label in depth (m, positive down) for an elevation.

    Parameters
    ----------
    elevation : float
        Tick value as elevation in m, negative below sea level.
    _pos : int or None, optional
        Tick position, passed by matplotlib's ``FuncFormatter``; not used.

    Returns
    -------
    str
        Depth in m as a whole number, as :func:`_format_depth`.
    """
    return _format_depth(elevation)


def _set_extent(ax: "Axes", display_bounds: tuple[float, float, float, float]) -> None:
    """Set the axes limits and the geographic aspect ratio for the middle latitude."""
    # Set display limits
    final_min_lon, final_max_lon, final_min_lat, final_max_lat = display_bounds
    ax.set_xlim(final_min_lon, final_max_lon)
    ax.set_ylim(final_min_lat, final_max_lat)

    # Set geographic aspect ratio
    mid_lat_deg = (final_min_lat + final_max_lat) / 2
    mid_lat_deg = max(-85.0, min(85.0, mid_lat_deg))
    mid_lat_rad = math.radians(mid_lat_deg)
    try:
        aspect = 1.0 / math.cos(mid_lat_rad)
    except ZeroDivisionError:
        aspect = 1.0
    aspect = max(1.0, min(aspect, 10.0))
    ax.set_aspect(aspect, adjustable="box")


def _plot_areas(ax: "Axes", areas: list[dict], legend_labels_added: set[str]) -> None:
    """Plot each area as a filled polygon, with one legend entry per style."""
    # Plot areas (polygons) first so they appear behind other elements
    for area in areas:
        if not area.get("corners"):
            continue

        # Extract polygon coordinates
        poly_lons = [corner["lon"] for corner in area["corners"]]
        poly_lats = [corner["lat"] for corner in area["corners"]]

        # Close the polygon by connecting back to first point
        poly_lons.append(poly_lons[0])
        poly_lats.append(poly_lats[0])

        # Get styling for areas
        style = get_plot_style("area", area.get("operation_type"), area.get("action"))

        # Plot filled polygon
        ax.fill(
            poly_lons,
            poly_lats,
            facecolor=style.get("facecolor", "#FFD700"),
            edgecolor=style.get("edgecolor", "#B8860B"),
            alpha=style.get("alpha", 0.4),
            linewidth=style.get("linewidth", 2),
            zorder=2,
        )

        # Add to legend if not already added
        label = style.get("label", "Areas")
        if label not in legend_labels_added:
            ax.fill(
                [],
                [],
                facecolor=style.get("facecolor", "#FFD700"),
                edgecolor=style.get("edgecolor", "#B8860B"),
                alpha=style.get("alpha", 0.4),
                label=label,
            )
            legend_labels_added.add(label)


def _plot_lines(ax: "Axes", lines: list[dict], legend_labels_added: set[str]) -> None:
    """Plot each line operation along its waypoints, with one legend entry per style."""
    # Plot lines (scientific transits)
    for line in lines:
        if not line.get("waypoints") or len(line["waypoints"]) < 2:
            continue

        # Extract line coordinates
        line_lons = [wp["lon"] for wp in line["waypoints"]]
        line_lats = [wp["lat"] for wp in line["waypoints"]]

        # Get styling for transits
        style = get_plot_style(
            "transit", line.get("operation_type"), line.get("action")
        )

        # Plot line (currently using straight-line interpolation)
        # TODO: For enhanced geographic accuracy, consider using great circle routes
        # by interpolating waypoints with interpolate_great_circle_position() from
        # cruiseplan.utils.plot_config for more accurate route visualization
        ax.plot(
            line_lons,
            line_lats,
            color=style.get("color", "#0000FF"),
            linewidth=style.get("linewidth", 3),
            linestyle=style.get("linestyle", "-"),
            alpha=style.get("alpha", 0.7),
            zorder=5,
        )

        # Add to legend if not already added
        label = style.get("label", "Scientific Transits")
        if label not in legend_labels_added:
            ax.plot(
                [],
                [],
                color=style.get("color", "#0000FF"),
                linewidth=style.get("linewidth", 3),
                linestyle=style.get("linestyle", "-"),
                alpha=style.get("alpha", 0.7),
                label=label,
            )
            legend_labels_added.add(label)


def _plot_points(
    ax: "Axes", points: list[dict], legend_labels_added: set[str], *, no_labels: bool
) -> None:
    """Plot each point (station, mooring, port), labelled unless *no_labels*."""
    # Plot points (stations, moorings, ports)
    for point in points:
        lat, lon = point["lat"], point["lon"]
        if lat == 0.0 and lon == 0.0:
            continue

        # Get styling based on entity type and operation type
        style = get_plot_style(
            point["entity_type"], point.get("operation_type"), point.get("action")
        )

        # Plot point
        ax.scatter(
            lon,
            lat,
            s=style.get("size", 80),
            c=style.get("color", "#FF0000"),
            marker=style.get("marker", "o"),
            alpha=style.get("alpha", 0.8),
            edgecolors=style.get("edgecolor", "black"),
            linewidth=style.get("linewidth", 1),
            zorder=10,
        )

        # Add point name annotation for all scientific operations
        if not no_labels:
            ax.annotate(
                point["name"],
                (lon, lat),
                xytext=(3, 3),
                textcoords="offset points",
                fontsize=STATION_LABEL_FONTSIZE,
                color="black",
                weight="bold",
                zorder=20,
            )

        # Add to legend if not already added
        label = style.get("label", point["entity_type"].title())
        if label not in legend_labels_added:
            ax.scatter(
                [],
                [],
                s=style.get("size", 80),
                c=style.get("color", "#FF0000"),
                marker=style.get("marker", "o"),
                alpha=style.get("alpha", 0.8),
                edgecolors=style.get("edgecolor", "black"),
                linewidth=style.get("linewidth", 1),
                label=label,
            )
            legend_labels_added.add(label)


def generate_map(
    data_source: "MapDataSource",
    source_type: str = "cruise",
    output_file: str | Path = "cruise_map.png",
    bathy_source: str = "gebco2025",
    bathy_stride: int = 5,
    bathy_dir: str = "data/bathymetry",
    bathy_contours: list | None = None,
    lat_bounds: list | None = None,
    lon_bounds: list | None = None,
    show_plot: bool = False,
    figsize: tuple[float, float] = (10, 8.1),
    include_ports: bool = True,
    no_title: bool = False,
    no_labels: bool = False,
    no_legend: bool = False,
    max_depth: int | None = None,
    include_eez: bool = False,
    contour_smoothing_cells: float = 0,
) -> Path | None:
    """
    Generate a static PNG map from either cruise config or timeline data.

    This is a unified function that can handle both cruise configuration objects
    and timeline data from the scheduler.

    Parameters
    ----------
    data_source : Cruise or list
        Either a Cruise object or timeline data
    source_type : str, optional
        "cruise" for Cruise object, "timeline" for timeline data (default: "cruise")
    output_file : str or Path, optional
        Path or string for the output PNG file. Default is "cruise_map.png".
    bathy_source : str, optional
        Bathymetry dataset to use ("etopo2022" or "gebco2025"). Default is "gebco2025".
    bathy_stride : int, optional
        Downsampling stride for bathymetry contours (higher = faster, less detail).
        Default is 5.
    bathy_dir : str, optional
        Path to the directory containing bathymetry netCDF files.
        Default is ``"data/bathymetry"``.
    bathy_contours : list, optional
        Explicit depth contour levels (m). If None, contours are derived from
        *bathy_stride* automatically. Default is None.
    lat_bounds : list, optional
        ``[latitude_min, latitude_max]`` in decimal degrees. If None, bounds are calculated
        from the cruise track with automatic padding. Default is None.
    lon_bounds : list, optional
        ``[longitude_min, longitude_max]`` in decimal degrees. If None, bounds are calculated
        from the cruise track with automatic padding. Default is None.
    show_plot : bool, optional
        Whether to display the plot inline (useful for notebooks). Default is False.
    figsize : tuple of float, optional
        Figure size as (width, height) in inches. Default is (10, 8.1).
    include_ports : bool, optional
        Whether to include departure/arrival ports in the map. Default is True.
    no_title : bool, optional
        If True, the cruise title is omitted from the map. Default is False.
    no_labels : bool, optional
        If True, station name annotations are omitted. Default is False.
    no_legend : bool, optional
        If True, the legend is omitted. Default is False.
    max_depth : int, optional
        Maximum water depth (m) for the bathymetry colour scale. When provided,
        clips the deep end so shallow-water structure uses the full colour range.
        Example: ``max_depth=1000`` spans -1000 to +200 m. Default is None
        (the deepest point on the map).
    include_eez : bool, optional
        If True, EEZ boundaries from Marine Regions v12 are overlaid
        (visualization only; data downloaded and cached on first use). Default is False.
    contour_smoothing_cells : float, optional
        Gaussian smoothing (standard deviation, grid cells) of the grid for the
        *bathy_contours* lines; the filled colours are not smoothed. Default 0, no smoothing.

    Returns
    -------
    Path or None
        The absolute path to the generated PNG map file, or None if failed.
    """
    # Extract map data using unified function
    map_data = extract_map_data(data_source, source_type, include_ports=include_ports)

    if not map_data["points"]:
        logger.warning(f"No coordinates found in {source_type} data")
        return None

    # Ensure output_file is a Path object
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    bounds = _data_bounds(map_data, lat_bounds, lon_bounds)
    if bounds is None:
        return None
    latitude_min, latitude_max, longitude_min, longitude_max = bounds
    # Only add automatic padding if using auto-calculated bounds
    if not (lat_bounds and lon_bounds):
        latitude_min, latitude_max, longitude_min, longitude_max = _padded_bounds(
            *bounds
        )

    display_bounds = (longitude_min, longitude_max, latitude_min, latitude_max)

    logger.info(
        f"Display bounds: {latitude_min:.1f}°-{latitude_max:.1f}°N, {longitude_min:.1f}°-{longitude_max:.1f}°E"
    )

    # Calculate optimal figure size to match geographic extent
    optimal_figsize = calculate_optimal_figsize(display_bounds)

    # Override the passed figsize with the optimal one for this geographic extent
    if figsize == (10, 8.1):  # Only override if using default figsize
        figsize = optimal_figsize
        logger.info(
            f"Using dynamic figure size: {figsize[0]:.1f}x{figsize[1]:.1f} inches"
        )

    with plt.style.context(str(MAP_STYLE_PATH)):
        _draw_map(
            map_data,
            display_bounds,
            figsize,
            bathy_source=bathy_source,
            bathy_stride=bathy_stride,
            bathy_dir=bathy_dir,
            bathy_contours=bathy_contours,
            max_depth=max_depth,
            contour_smoothing_cells=contour_smoothing_cells,
            include_eez=include_eez,
            no_title=no_title,
            no_labels=no_labels,
            no_legend=no_legend,
        )

        # Show or save
        if show_plot:
            plt.show()
        else:
            plt.savefig(
                output_path,
                bbox_inches="tight",
                facecolor="white",
                edgecolor="none",
            )
            plt.close()
            logger.info(f"Map saved to {output_path.resolve()}")

    return output_path.resolve()


def _data_bounds(
    map_data: dict, lat_bounds: list | None, lon_bounds: list | None
) -> tuple[float, float, float, float] | None:
    """Return (min_lat, max_lat, min_lon, max_lon): the given bounds, else the data's; None without coordinates."""
    # Use custom bounds if provided, otherwise calculate from data
    if lat_bounds and lon_bounds:
        min_lat, max_lat = lat_bounds
        min_lon, max_lon = lon_bounds
        logger.info(
            f"Using custom map bounds: {min_lat:.1f}°-{max_lat:.1f}°N, {min_lon:.1f}°-{max_lon:.1f}°E"
        )
    else:
        # Calculate display bounds from the bounds in map_data
        bounds = map_data.get("bounds")
        if bounds:
            min_lon, max_lon, min_lat, max_lat = bounds
        else:
            # Fallback: calculate from points
            all_lats = [point["lat"] for point in map_data["points"]]
            all_lons = [point["lon"] for point in map_data["points"]]
            if not all_lats:
                logger.warning("No valid coordinates found")
                return None
            min_lat, max_lat = min(all_lats), max(all_lats)
            min_lon, max_lon = min(all_lons), max(all_lons)

    return min_lat, max_lat, min_lon, max_lon


def _padded_bounds(
    min_lat: float, max_lat: float, min_lon: float, max_lon: float
) -> tuple[float, float, float, float]:
    """Pad auto-calculated bounds, choosing the padding that gives the most square map."""
    # Add padding to bounds - choose combination that gives most square map
    padding_percent = 0.20  # 20% padding around data points
    max_padding_deg = 5.0  # maximum padding in degrees

    lat_range = max_lat - min_lat
    lon_range = max_lon - min_lon

    # Handle edge case where all points have same coordinates (single point or line)
    # Ensure minimum 2 degree span for reasonable map display
    lat_range = max(lat_range, 2.0)
    lon_range = max(lon_range, 2.0)

    # Calculate padding options
    lat_padding_pct = padding_percent * lat_range
    lon_padding_pct = padding_percent * lon_range
    lat_padding_fixed = max_padding_deg
    lon_padding_fixed = max_padding_deg

    # Four padding combinations to evaluate
    padding_options = [
        (lat_padding_pct, lon_padding_fixed),  # 20% lat, fixed lon
        (lat_padding_pct, lon_padding_pct),  # 20% lat, 20% lon
        (lat_padding_fixed, lon_padding_pct),  # fixed lat, 20% lon
        (lat_padding_fixed, lon_padding_fixed),  # fixed lat, fixed lon
    ]

    # Find combination that gives most square aspect ratio
    center_lat = (min_lat + max_lat) / 2  # approximate center for Mercator scaling
    best_ratio = float("inf")
    best_padding = padding_options[0]

    for lat_pad, lon_pad in padding_options:
        # Calculate resulting bounds
        total_lat_range = lat_range + 2 * lat_pad
        total_lon_range = lon_range + 2 * lon_pad

        # Account for Mercator projection compression: longitude degrees get compressed by cos(lat) at high latitudes
        mercator_lon_range = total_lon_range * abs(math.cos(math.radians(center_lat)))

        # Calculate aspect ratio (closer to 1.0 is more square)
        aspect_ratio = mercator_lon_range / total_lat_range
        ratio_from_square = abs(aspect_ratio - 1.0)

        if ratio_from_square < best_ratio:
            best_ratio = ratio_from_square
            best_padding = (lat_pad, lon_pad)

    lat_padding, lon_padding = best_padding

    min_lat -= lat_padding
    max_lat += lat_padding
    min_lon -= lon_padding
    max_lon += lon_padding

    return min_lat, max_lat, min_lon, max_lon


def _draw_map(
    map_data: dict,
    display_bounds: tuple[float, float, float, float],
    figsize: tuple,
    *,
    bathy_source: str,
    bathy_stride: int,
    bathy_dir: str,
    bathy_contours: list | None,
    max_depth: float | None,
    contour_smoothing_cells: float,
    include_eez: bool,
    no_title: bool,
    no_labels: bool,
    no_legend: bool,
) -> None:
    """Draw the map on a new current figure: bathymetry, EEZ, cruise elements, colorbar."""
    # Calculate bathymetry bounds with additional padding for coverage
    longitude_min, longitude_max, latitude_min, latitude_max = display_bounds
    bathy_padding = (
        3.0  # Additional padding for bathymetry coverage beyond display area
    )
    bathy_limits = (
        longitude_min - bathy_padding,  # longitude_min
        longitude_max + bathy_padding,  # longitude_max
        latitude_min - bathy_padding,  # latitude_min
        latitude_max + bathy_padding,  # latitude_max
    )

    # Create figure and axis with optimized size
    fig, ax = plt.subplots(figsize=figsize)

    # Plot bathymetry and get contour object for colorbar
    cs_filled = plot_bathymetry(
        ax,
        *bathy_limits,
        bathy_source,
        bathy_stride,
        bathy_dir,
        bathy_contours,
        max_depth=max_depth,
        view_bounds=display_bounds,
        contour_smoothing_cells=contour_smoothing_cells,
    )

    # Overlay EEZ boundaries if requested (drawn before cruise elements so tracks/labels sit on top)
    if include_eez:
        try:
            _add_eez_to_static_map(ax, display_bounds)
        except FileNotFoundError as e:
            logger.warning(f"Could not add EEZ boundaries: {e}")
        except Exception:
            logger.exception("Unexpected error adding EEZ boundaries")

    # Plot cruise elements using new structured data (this applies the final aspect ratio)
    plot_cruise_elements(
        ax,
        map_data,
        display_bounds,
        no_title=no_title,
        no_labels=no_labels,
        no_legend=no_legend,
    )

    # Apply tight layout BEFORE colorbar to finalize axes positioning
    plt.tight_layout()

    # Create colorbar with direct axes manipulation for full height
    if cs_filled and cs_filled is not False:
        # Get current axes position after layout is finalized
        fig = ax.get_figure()
        pos = ax.get_position()

        # Create colorbar axes manually with exact positioning
        # Position: right of main axes, 2% width, full height, small gap
        cbar_ax = fig.add_axes(
            [
                pos.x1
                + 0.02,  # X position: right edge + slightly larger gap (2% of figure width)
                pos.y0,  # Y position: same as main axes bottom
                0.02,  # Width: 2% of figure width
                pos.height,  # Height: exact same as main axes
            ]
        )

        # Create colorbar in the manually positioned axes
        cbar = plt.colorbar(cs_filled, cax=cbar_ax)
        # The grid holds elevation (negative below sea level); label the
        # colorbar in depth, positive down, and leave land levels unlabelled.
        levels = getattr(cs_filled, "levels", None)
        if levels is not None:
            cbar.set_ticks([level for level in levels if level <= 0])
        cbar.ax.yaxis.set_major_formatter(FuncFormatter(_format_depth_tick))
        cbar.set_label("Depth (m)", rotation=270, labelpad=15)


def generate_map_from_yaml(
    cruise: "CruiseInstance",
    output_file: str | Path = "cruise_map.png",
    bathy_source: str = "gebco2025",
    bathy_stride: int = 5,
    bathy_dir: str = "data/bathymetry",
    bathy_contours: list | None = None,
    lat_bounds: list | None = None,
    lon_bounds: list | None = None,
    show_plot: bool = False,
    figsize: tuple[float, float] = (10, 8.1),
    include_ports: bool = True,
    no_title: bool = False,
    no_labels: bool = False,
    no_legend: bool = False,
    include_eez: bool = False,
) -> Path | None:
    """
    Generate a static PNG map directly from a Cruise configuration object.

    Parameters
    ----------
    cruise : CruiseInstance
        Loaded cruise object with station registry and configuration.
    output_file : str or Path, optional
        Output PNG file path. Default is ``"cruise_map.png"``.
    bathy_source : str, optional
        Bathymetry dataset identifier (e.g. ``"gebco2025"``). Default is ``"gebco2025"``.
    bathy_stride : int, optional
        Downsampling stride for bathymetry contours (higher = faster, less detail).
        Default is 5.
    bathy_dir : str, optional
        Path to the directory containing bathymetry netCDF files.
        Default is ``"data/bathymetry"``.
    bathy_contours : list, optional
        Explicit depth contour levels (m). If None, derived from *bathy_stride*.
        Default is None.
    lat_bounds : list, optional
        ``[min_lat, max_lat]`` in decimal degrees. If None, derived from cruise track.
        Default is None.
    lon_bounds : list, optional
        ``[min_lon, max_lon]`` in decimal degrees. If None, derived from cruise track.
        Default is None.
    show_plot : bool, optional
        Display the plot inline (useful for notebooks). Default is False.
    figsize : tuple of float, optional
        Figure size as ``(width, height)`` in inches. Default is ``(10, 8.1)``.
    include_ports : bool, optional
        Include departure and arrival ports on the map. Default is True.
    no_title : bool, optional
        If True, the cruise title is omitted. Default is False.
    no_labels : bool, optional
        If True, station name annotations are omitted. Default is False.
    no_legend : bool, optional
        If True, the legend is omitted. Default is False.
    include_eez : bool, optional
        If True, EEZ boundaries from Marine Regions v12 are overlaid
        (visualization only; data downloaded and cached on first use). Default is False.

    Returns
    -------
    Path or None
        Absolute path to the generated PNG file, or None if generation failed.
    """
    return generate_map(
        data_source=cruise,
        source_type="cruise",
        output_file=output_file,
        bathy_source=bathy_source,
        bathy_stride=bathy_stride,
        bathy_dir=bathy_dir,
        bathy_contours=bathy_contours,
        lat_bounds=lat_bounds,
        lon_bounds=lon_bounds,
        show_plot=show_plot,
        figsize=figsize,
        include_ports=include_ports,
        no_title=no_title,
        no_labels=no_labels,
        no_legend=no_legend,
        include_eez=include_eez,
    )


def generate_map_from_timeline(
    timeline: list[dict[str, Any]],
    output_file: str | Path = "timeline_map.png",
    bathy_source: str = "gebco2025",
    bathy_dir: str = "data/bathymetry",
    bathy_stride: int = 5,
    bathy_contours: list | None = None,
    lat_bounds: list | None = None,
    lon_bounds: list | None = None,
    figsize: tuple[float, float] = (10, 8.1),
    no_ports: bool = False,
    no_title: bool = False,
    no_labels: bool = False,
    no_legend: bool = False,
    config: "CruiseInstance | None" = None,
    max_depth: int | None = None,
    include_eez: bool = False,
) -> Path | None:
    """
    Generate a static PNG map from timeline data showing scheduled sequence.

    This function creates a map showing the actual scheduled sequence of operations
    with cruise tracks between stations.

    Parameters
    ----------
    timeline : list
        Timeline data from scheduler with activities and coordinates
    output_file : str or Path, optional
        Path or string for the output PNG file. Default is "timeline_map.png".
    bathy_source : str, optional
        Bathymetry dataset to use ("etopo2022" or "gebco2025"). Default is "gebco2025".
    bathy_dir : str, optional
        Directory containing bathymetry data. Default is "data/bathymetry".
    bathy_stride : int, optional
        Downsampling stride for bathymetry contours (higher = faster, less detail).
        Default is 5.
    bathy_contours : list, optional
        Explicit depth contour levels (m). If None, derived from *bathy_stride*.
        Default is None.
    lat_bounds : list, optional
        ``[min_lat, max_lat]`` in decimal degrees. If None, derived from timeline.
        Default is None.
    lon_bounds : list, optional
        ``[min_lon, max_lon]`` in decimal degrees. If None, derived from timeline.
        Default is None.
    figsize : tuple of float, optional
        Figure size as ``(width, height)`` in inches. Default is ``(10, 8.1)``.
    no_ports : bool, optional
        If True, departure and arrival ports are excluded from the map. Default is False.
    no_title : bool, optional
        If True, the cruise title is omitted. Default is False.
    no_labels : bool, optional
        If True, station name annotations are omitted. Default is False.
    no_legend : bool, optional
        If True, the legend is omitted. Default is False.
    config : CruiseInstance, optional
        Cruise object used to extract port information. Default is None.
    max_depth : int, optional
        Maximum water depth (m) for the bathymetry colour scale. When provided,
        clips the deep end so shallow-water structure uses the full colour range.
        Default is None (the deepest point on the map).
    include_eez : bool, optional
        If True, EEZ boundaries from Marine Regions v12 are overlaid
        (visualization only; data downloaded and cached on first use). Default is False.

    Returns
    -------
    Path or None
        The absolute path to the generated PNG map file, or None if failed.
    """
    # Create a timeline data structure that includes config for port extraction
    timeline_data = {"timeline": timeline, "cruise": config}

    return generate_map(
        data_source=timeline_data,
        source_type="timeline",
        output_file=output_file,
        bathy_source=bathy_source,
        bathy_dir=bathy_dir,
        bathy_stride=bathy_stride,
        bathy_contours=bathy_contours,
        lat_bounds=lat_bounds,
        lon_bounds=lon_bounds,
        show_plot=False,
        figsize=figsize,
        include_ports=not no_ports,
        no_title=no_title,
        no_labels=no_labels,
        no_legend=no_legend,
        max_depth=max_depth,
        include_eez=include_eez,
    )


def generate_folium_map(
    tracks: list[dict[str, Any]],
    output_file: str | Path = "cruise_map.html",
    include_eez: bool = True,
) -> Path | None:
    """
    Generate an interactive Leaflet map from merged cruise tracks.

    Parameters
    ----------
    tracks : list of dict
        List of track dictionaries with 'latitude', 'longitude', 'label', 'dois' keys.
        Each track contains coordinate lists and metadata.
    output_file : str or Path, optional
        Path or string for the output HTML file. Default is "cruise_map.html".
    include_eez : bool, optional
        Whether to include EEZ boundary overlay. Default is True.

    Returns
    -------
    Path
        The absolute path to the generated map file.

    Notes
    -----
    Map is centered on the average position of the first track. Tracks are
    displayed with different colors. Returns None if no valid tracks provided.
    """
    if not tracks:
        logger.warning("No tracks provided to generate map.")
        return None

    # Ensure output_file is a Path object
    output_path = Path(output_file)

    # Create parent directories if they don't exist
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Determine Map Center (Average of first track's points)
    first_track = tracks[0]

    # Safety check for empty coordinate lists
    if not first_track["latitude"] or not first_track["longitude"]:
        logger.error(f"Track {first_track.get('label')} has no coordinates.")
        return None

    avg_lat = sum(first_track["latitude"]) / len(first_track["latitude"])
    avg_lon = sum(first_track["longitude"]) / len(first_track["longitude"])

    m = folium.Map(location=[avg_lat, avg_lon], zoom_start=6, tiles="Cartodb Positron")

    # 2. Add EEZ boundaries if requested
    if include_eez:
        try:
            _add_eez_boundaries(m, tracks)
        except Exception as e:  # noqa: BLE001 - optional EEZ overlay; map is drawn without it
            logger.warning(f"Could not add EEZ boundaries: {e}")

    # 3. Draw Each Track
    colors = ["blue", "red", "green", "purple", "orange", "darkblue"]

    for i, track in enumerate(tracks):
        lats = track["latitude"]
        lons = track["longitude"]
        label = track.get("label", "Unknown")
        dois = track.get("dois", [])

        if not lats or not lons:
            continue

        # Zip coordinates for Folium (Lat, Lon)
        points = list(zip(lats, lons, strict=False))

        # Pick a color
        color = colors[i % len(colors)]

        # Add the Line
        folium.PolyLine(
            points,
            color=color,
            weight=2,
            opacity=0.6,
            dash_array="5, 10",  # Optional: Dashed line to differentiate from other layers
        ).add_to(m)

        # B. Draw Discrete Stations (The dots themselves)
        # We step through points. If you have 10,000 points, you might want points[::10]
        for point_idx, point in enumerate(points):
            folium.CircleMarker(
                location=point,
                radius=3,  # Small dot
                color=color,  # Border color
                fill=True,
                fill_color=color,  # Fill color
                fill_opacity=1.0,
                popup=f"{label} (St. {point_idx})",  # Simple popup
                tooltip=f"Station {point_idx}",
            ).add_to(m)

        # HTML for popup
        doi_html = "<br>".join(dois) if dois else "None"
        popup_html = f"<b>{label}</b><br><u>Source DOIs:</u><br>{doi_html}"

        # Add Marker at Start
        folium.Marker(
            location=points[0],
            popup=folium.Popup(popup_html, max_width=300),
            icon=folium.Icon(color=color, icon="ship", prefix="fa"),
        ).add_to(m)

        # Add Marker at End
        folium.Marker(
            location=points[-1],
            popup=f"End: {label}",
            icon=folium.Icon(color="gray", icon="stop", prefix="fa"),
        ).add_to(m)

    # 3. Save
    m.save(str(output_path))
    logger.info(f"Map successfully saved to {output_path.resolve()}")

    return output_path.resolve()


def _add_eez_to_static_map(
    ax: Axes, display_bounds: tuple[float, float, float, float]
) -> None:
    """
    Add EEZ boundary overlay to a static matplotlib axis.

    **IMPORTANT WARNING**: EEZ boundaries shown are from Marine Regions database
    and are for visualization purposes only. These may NOT represent officially
    agreed boundaries. Always consult official maritime authorities for legal
    boundary information.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        The matplotlib axis to draw EEZ boundaries on.
    display_bounds : tuple of float
        Map extent as (min_lon, max_lon, min_lat, max_lat).
    """
    min_lon, max_lon, min_lat, max_lat = display_bounds
    bbox = (min_lon, min_lat, max_lon, max_lat)

    logger.debug("Loading EEZ boundary data for static map...")
    eez_gdf = load_eez_data(bbox=bbox)

    if eez_gdf.empty:
        logger.info("No EEZ boundaries found in cruise area")
        return

    logger.info(f"Adding {len(eez_gdf)} EEZ boundaries to static map")
    logger.warning(
        "EEZ boundaries are for visualization only - consult official maritime "
        "authorities for legal boundaries"
    )

    # Plot EEZ polygon boundaries on the matplotlib axis.
    # GeoDataFrame is in WGS84 (lat/lon), matching the plain matplotlib axes.
    eez_gdf.boundary.plot(
        ax=ax,
        color="#E67E22",
        linewidth=0.8,
        linestyle="--",
        alpha=0.65,
        label="EEZ (visualization only)",
        zorder=2,
    )


def _add_eez_boundaries(folium_map: folium.Map, tracks: list[dict[str, Any]]) -> None:
    """
    Add EEZ boundary overlay to a Folium map.

    **IMPORTANT WARNING**: EEZ boundaries shown are from Marine Regions database
    and are for visualization purposes only. These may NOT represent officially
    agreed boundaries by your country or reflect current diplomatic agreements.
    Always consult official maritime authorities for legal boundary information.

    Parameters
    ----------
    folium_map : folium.Map
        The Folium map object to add boundaries to.
    tracks : list of dict
        Track data to determine appropriate bounding box.
    """
    # Calculate bounding box from all tracks
    all_lats = []
    all_lons = []

    for track in tracks:
        if track.get("latitude") and track.get("longitude"):
            all_lats.extend(track["latitude"])
            all_lons.extend(track["longitude"])

    if not all_lats or not all_lons:
        logger.warning("No track coordinates found - cannot determine EEZ area")
        return

    # Create bounding box with padding
    min_lat, max_lat = min(all_lats), max(all_lats)
    min_lon, max_lon = min(all_lons), max(all_lons)

    lat_padding = (max_lat - min_lat) * 0.1
    lon_padding = (max_lon - min_lon) * 0.1

    bbox = (
        min_lon - lon_padding,
        min_lat - lat_padding,
        max_lon + lon_padding,
        max_lat + lat_padding,
    )

    # Load EEZ data for the area
    logger.debug("Loading EEZ boundary data...")
    eez_gdf = load_eez_data(bbox=bbox)

    if eez_gdf.empty:
        logger.info("No EEZ boundaries found in cruise area")
        return

    logger.info(f"Adding {len(eez_gdf)} EEZ boundaries to map")
    logger.warning(
        "EEZ boundaries are for visualization only - consult official maritime authorities for legal boundaries"
    )

    # Add EEZ boundaries to map
    for _idx, eez in eez_gdf.iterrows():
        # Get country and zone info
        country = eez.get("SOVEREIGN1", "Unknown")
        zone_name = eez.get("GEONAME", "Unknown EEZ")

        # Create popup text with disclaimer
        popup_text = f"""
        <b>{zone_name}</b><br>
        Country: {country}<br>
        Area: {eez.get("AREA_KM2", 0):.0f} km²<br>
        <br>
        <small><b>DISCLAIMER:</b> Boundaries shown are for<br>
        visualization only. May not reflect officially<br>
        agreed boundaries. Consult maritime authorities.</small>
        """

        # Add boundary to map
        folium.GeoJson(
            eez.geometry,
            style_function=lambda _feature: {
                "fillColor": "lightblue",
                "color": "navy",
                "weight": 2,
                "fillOpacity": 0.1,
                "opacity": 0.8,
            },
            popup=folium.Popup(popup_text, max_width=250),
            tooltip=f"{country} EEZ (visualization only)",
        ).add_to(folium_map)
