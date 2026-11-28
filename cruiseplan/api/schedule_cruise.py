"""
Cruise schedule generation API.

This module provides the main schedule() function that generates cruise timelines
and various output formats (HTML, CSV, NetCDF, PNG, LaTeX).
"""

import logging
from pathlib import Path

from cruiseplan import _deprecated
from cruiseplan.api.init_utils import (
    _parse_schedule_formats,
    generate_csv_format,
    generate_html_format,
    generate_latex_format,
    generate_netcdf_format,
    generate_png_format,
    generate_specialized_netcdf,
)
from cruiseplan.api.types import ScheduleResult
from cruiseplan.exceptions import ConfigError, CruisePlanError, FileError
from cruiseplan.output.provenance import record_source_config
from cruiseplan.runtime.cruise import CruiseInstance
from cruiseplan.timeline.scheduler import generate_timeline, timeline_minutes
from cruiseplan.utils.io import setup_output_paths, validate_input_file
from cruiseplan.utils.logging import honors_verbose

logger = logging.getLogger(__name__)


@_deprecated.verb
@honors_verbose
def schedule(
    config_path: str | Path,
    *,
    output_dir: str = "data",
    output: str | None = None,
    format: str | None = "all",
    leg: str | None = None,
    derive_netcdf: bool = False,
    bathy_source: str = "gebco2025",
    bathy_dir: str = "data/bathymetry",
    bathy_stride: int = 10,
    bathy_contours: list | None = None,
    lat_bounds: list | None = None,
    lon_bounds: list | None = None,
    figsize: list | None = None,
    no_ports: bool = False,
    no_title: bool = False,
    no_labels: bool = False,
    no_legend: bool = False,
    verbose: bool = False,
    max_depth: int | None = None,
    include_eez: bool = False,
) -> ScheduleResult:
    """
    Generate cruise schedule (mirrors: cruiseplan schedule).

    Parameters
    ----------
    config_path : str or Path
        Input YAML configuration file
    output_dir : str
        Output directory for schedule files (default: "data")
    output : str, optional
        Base filename for outputs (default: use cruise name from config)
    format : str or None
        Output formats: "html", "latex", "csv", "kml", "netcdf", "png", "all", or None (default: "all").
        If None, only computes timeline without generating files.
    leg : str, optional
        Process specific leg only (default: process all legs)
    derive_netcdf : bool
        Generate specialized NetCDF files (_points.nc, _lines.nc, _areas.nc) (default: False)
    bathy_source : str
        Bathymetry dataset (default: "gebco2025")
    bathy_dir : str
        Directory containing bathymetry data (default: "data/bathymetry")
    bathy_stride : int
        Bathymetry contour stride for PNG maps (default: 10)
    bathy_contours : list, optional
        Explicit list of depth contours (m) to draw on PNG maps. If None, contours
        are generated automatically from the bathymetry stride (default: None).
    lat_bounds : list, optional
        Latitude bounds [min_lat, max_lat] for PNG map extent. If None, bounds are
        derived from the cruise track (default: None).
    lon_bounds : list, optional
        Longitude bounds [min_lon, max_lon] for PNG map extent. If None, bounds are
        derived from the cruise track (default: None).
    figsize : list, optional
        Figure size for PNG maps [width, height] in inches. If None, [10, 8.1]
        is used (default: None).
    no_ports : bool
        Exclude ports from PNG schedule maps (default: False)
    no_title : bool
        Omit the map title from PNG output (default: False)
    no_labels : bool
        Omit station name annotations from PNG output (default: False)
    no_legend : bool
        Omit the legend from PNG output (default: False)
    max_depth : int, optional
        Maximum water depth (m) for the bathymetry colour scale on PNG maps. When
        provided, clips the deep end so shallow-water structure uses the full colour
        range. Example: ``max_depth=1000`` spans -1000 to +200 m. Default is None
        (full -8000 to +200 m range).
    include_eez : bool
        Overlay EEZ boundaries on PNG maps (visualization only; data downloaded on
        first use). Default is False.
    verbose : bool
        Enable verbose logging (default: False)

    Returns
    -------
    ScheduleResult
        Structured result containing timeline, generated files, and summary information.
        Timeline contains computed schedule data for programmatic use.
        Files list contains paths to all generated files (HTML, CSV, NetCDF, etc.).
        Summary contains metadata about the generation process.

    Examples
    --------
    >>> import cruiseplan
    >>> # Generate all formats and get timeline for analysis
    >>> result = cruiseplan.schedule(config_path="cruise.yaml", format="all")
    >>> print(f"Generated files: {result.files_created}")
    >>> print(f"Timeline has {len(result.timeline)} activities")
    >>>
    >>> # Find specific file type from generated files
    >>> netcdf_file = next(f for f in result.files_created if f.suffix == '.nc')
    >>> html_file = next(f for f in result.files_created if f.suffix == '.html')
    >>>
    >>> # Get only timeline data without generating files
    >>> result = cruiseplan.schedule(config_path="cruise.yaml", format=None)
    >>> for activity in result.timeline:
    ...     print(f"{activity['label']}: {activity['start_time']} -> {activity['end_time']}")
    >>>
    >>> # Load NetCDF file with xarray
    >>> result = cruiseplan.schedule(config_path="cruise.yaml", format="netcdf")
    >>> netcdf_file = result.files_created[0]  # NetCDF file
    >>> import xarray as xr
    >>> ds = xr.open_dataset(netcdf_file)
    """
    if figsize is None:
        figsize = [12, 8]

    # Validate input file path using centralized utility

    try:
        config_path = validate_input_file(config_path)
    except ValueError as e:
        raise FileError(str(e)) from e

    logger.info(f"Generating schedule from {config_path}")

    try:
        # Load and validate cruise configuration
        cruise = CruiseInstance(config_path)
        record_source_config(cruise.config, config_path)

        # Handle specific leg processing if requested
        target_legs = cruise.runtime_legs
        if leg:
            target_legs = [
                runtime_leg
                for runtime_leg in cruise.runtime_legs
                if runtime_leg.name == leg
            ]
            if not target_legs:
                logger.error(f"Leg '{leg}' not found in cruise configuration")
                raise ConfigError(f"Leg '{leg}' not found in cruise configuration")
            logger.info(f"Processing specific leg: {leg}")

        if not target_legs:
            logger.error("No legs found in cruise configuration")
            raise ConfigError("No legs found in cruise configuration")

        # Generate timeline for specified legs
        timeline = generate_timeline(cruise, legs=target_legs)

        if not timeline:
            logger.error("Failed to generate timeline")
            raise CruisePlanError("Failed to generate timeline")

        # Handle format=None case (timeline only)
        if format is None:
            logger.info("Computing timeline only (no file output)")
            return ScheduleResult(
                timeline=timeline,
                files_created=[],
                summary={
                    "activities": len(timeline),
                    "files_generated": 0,
                    "total_duration_hours": timeline_minutes(timeline) / 60.0,
                },
            )

        # Setup output paths using helper function

        output_dir_path, base_name = setup_output_paths(config_path, output_dir, output)

        # Modify base name to include leg when filtering by specific leg
        if leg:
            base_name = f"{base_name}_{leg}"

        # Parse format list
        formats = _parse_schedule_formats(format, derive_netcdf)

        # Import generator helpers

        generated_files = []

        # Generate each requested format
        for fmt in formats:
            if fmt == "html":
                output_file = generate_html_format(
                    cruise.config, timeline, output_dir_path, base_name
                )
                if output_file:
                    generated_files.append(output_file)

            elif fmt == "latex":
                output_file = generate_latex_format(
                    cruise.config, timeline, output_dir_path, base_name
                )
                if output_file:
                    generated_files.append(output_file)

            elif fmt == "csv":
                output_file = generate_csv_format(
                    cruise.config, timeline, output_dir_path, base_name
                )
                if output_file:
                    generated_files.append(output_file)

            elif fmt == "netcdf":
                output_file = generate_netcdf_format(
                    cruise.config, timeline, output_dir_path, base_name
                )
                if output_file:
                    generated_files.append(output_file)

            elif fmt == "netcdf_specialized" and derive_netcdf:
                specialized_files = generate_specialized_netcdf(
                    cruise.config, timeline, output_dir_path
                )
                generated_files.extend(specialized_files)

            elif fmt == "png":
                output_file = generate_png_format(
                    cruise,
                    timeline,
                    output_dir_path,
                    base_name,
                    bathy_source,
                    bathy_dir,
                    bathy_stride,
                    tuple(figsize) if isinstance(figsize, list) else figsize,
                    bathy_contours=bathy_contours,
                    lat_bounds=lat_bounds,
                    lon_bounds=lon_bounds,
                    no_ports=no_ports,
                    no_title=no_title,
                    no_labels=no_labels,
                    no_legend=no_legend,
                    suffix="schedule",
                    max_depth=max_depth,
                    include_eez=include_eez,
                )
                if output_file:
                    generated_files.append(output_file)

            else:
                logger.warning(
                    f"Format '{fmt}' not supported or generator not available"
                )

        if generated_files:
            logger.info(
                f"Schedule generation complete! Generated {len(generated_files)} files"
            )
            return ScheduleResult(
                timeline=timeline,
                files_created=generated_files,
                summary={
                    "activities": len(timeline),
                    "total_duration_hours": timeline_minutes(timeline) / 60.0,
                    "files_generated": len(generated_files),
                    "formats": list(formats),
                    "leg": leg,
                },
            )
        logger.error("No schedule files were generated")
        raise CruisePlanError(
            "Schedule generation failed: No output files were created"
        )

    except Exception:
        logger.exception("Schedule generation failed")
        if verbose:
            import traceback

            traceback.print_exc()
        raise  # Re-raise the exception so caller knows it failed
