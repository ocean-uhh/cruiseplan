"""
EEZ Boundary Data Management.

Handles downloading, caching, and processing of Exclusive Economic Zone (EEZ)
boundary data for marine research cruise planning and visualization.

Notes
-----
Uses Marine Regions (marineregions.org) EEZ v12 dataset as the authoritative
source for global EEZ boundaries. Data is cached locally to minimize repeated
downloads.

Data citation
-------------
Flanders Marine Institute (2023). Maritime Boundaries Geodatabase: Maritime
Boundaries and Exclusive Economic Zones (200NM), version 12. Available online
at https://www.marineregions.org/. https://doi.org/10.14284/632
"""

import contextlib
import logging
import os
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.request import urlretrieve

import geopandas as gpd
from shapely.geometry import Point

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# Marine Regions EEZ v12 (2023) - Global EEZ boundaries
# Note: marineregions.org requires accepting a terms-of-service form for download.
# Automated download is attempted but may fail; see ensure_eez_data() for manual
# placement instructions.
EEZ_DOWNLOAD_URLS = [
    "https://www.marineregions.org/download_file.php?name=World_EEZ_v12_20231025_gpkg.zip",
]

EEZ_CITATION = (
    "Flanders Marine Institute (2023). Maritime Boundaries Geodatabase: Maritime "
    "Boundaries and Exclusive Economic Zones (200NM), version 12. Available online "
    "at https://www.marineregions.org/. https://doi.org/10.14284/632"
)

# Expected fields in EEZ GeoPackage for validation
EXPECTED_EEZ_FIELDS = ["SOVEREIGN1", "GEONAME", "AREA_KM2", "geometry"]
EEZ_CACHE_DIR = Path.home() / ".cruiseplan" / "eez_data"
#: Marine Regions' own name for the zone polygons; new downloads are saved under it.
EEZ_FILENAME = "eez_v12.gpkg"
#: Name used by cruiseplan before 0.7.0; a file already cached under it is still read.
EEZ_OLD_FILENAME = "eez_boundaries.gpkg"
#: Environment variable naming an EEZ polygon file to use instead of the cache.
EEZ_FILE_ENV = "CRUISEPLAN_EEZ_FILE"

_MANUAL_INSTALL = (
    "To install manually:\n"
    "  1. Go to https://www.marineregions.org/eez.php\n"
    "  2. Under 'World EEZ v12', click [GeoPackage], fill in the form, "
    "and download.\n"
    "  3. From the zip, copy eez_v12.gpkg (the zone polygons, not "
    "eez_boundaries_v12.gpkg, which holds the boundary lines) to:\n"
    f"     {EEZ_CACHE_DIR / EEZ_FILENAME}\n"
    f"  or set {EEZ_FILE_ENV} to the path of eez_v12.gpkg wherever it is kept."
)


def _check_eez_fields(gpkg_path: Path) -> list[str]:
    """
    Return the problems with a GeoPackage as an EEZ polygon file.

    Only the first row is read, so the check is quick on the 165 MB global file.

    Parameters
    ----------
    gpkg_path : Path
        GeoPackage to check.

    Returns
    -------
    list[str]
        One message per problem; empty when the file has the EEZ polygon fields.
    """
    try:
        first_row = gpd.read_file(gpkg_path, rows=1)
    except Exception as exc:  # noqa: BLE001 - any read failure is reported as a problem
        return [f"{gpkg_path} cannot be read as a GeoPackage: {exc}"]
    missing = [field for field in EXPECTED_EEZ_FIELDS if field not in first_row.columns]
    if not missing:
        return []
    if first_row.geom_type.isin(["LineString", "MultiLineString"]).any():
        return [
            f"{gpkg_path} holds the EEZ boundary lines, not the zone polygons; "
            "use eez_v12.gpkg from the same Marine Regions zip"
        ]
    return [f"{gpkg_path} lacks the EEZ fields {missing}"]


def eez_path() -> Path | None:
    """
    Return the EEZ polygon file to use, or None when none is installed.

    The file named by ``CRUISEPLAN_EEZ_FILE`` comes first, then ``eez_v12.gpkg``
    and the older ``eez_boundaries.gpkg`` in ``~/.cruiseplan/eez_data/``.

    Returns
    -------
    Path or None
        Path of an EEZ polygon GeoPackage; None when the variable is unset and the
        cache holds neither file.

    Raises
    ------
    FileNotFoundError
        If ``CRUISEPLAN_EEZ_FILE`` names a file that does not exist, or the file
        found is not an EEZ polygon GeoPackage (for example the boundary lines).
    """
    env_value = os.environ.get(EEZ_FILE_ENV)
    if env_value:
        candidates = [Path(env_value).expanduser()]
        if not candidates[0].is_file():
            raise FileNotFoundError(f"{EEZ_FILE_ENV}={env_value}: no such file")
    else:
        candidates = [
            EEZ_CACHE_DIR / name
            for name in (EEZ_FILENAME, EEZ_OLD_FILENAME)
            if (EEZ_CACHE_DIR / name).is_file()
        ]
    if not candidates:
        return None
    problems = _check_eez_fields(candidates[0])
    if problems:
        raise FileNotFoundError(problems[0] + "\n" + _MANUAL_INSTALL)
    return candidates[0]


def ensure_eez_data() -> Path:
    """
    Ensure EEZ boundary data is available locally.

    Uses the file from :func:`eez_path` when there is one; otherwise downloads
    the Marine Regions EEZ v12 dataset into ``~/.cruiseplan/eez_data/``.

    Returns
    -------
    Path
        Path to the local EEZ GeoPackage file.

    Raises
    ------
    FileNotFoundError
        If download fails, the extracted file is not found, or the file found is
        not an EEZ polygon GeoPackage.
    """
    found_path = eez_path()
    if found_path is not None:
        logger.debug(f"EEZ data found at: {found_path}")
        return found_path

    EEZ_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    eez_file_path = EEZ_CACHE_DIR / EEZ_FILENAME

    logger.info("Downloading EEZ boundary data from Marine Regions...")
    zip_path = EEZ_CACHE_DIR / "eez_data.zip"

    try:
        # Try each download URL until one works
        for url in EEZ_DOWNLOAD_URLS:
            try:
                logger.info(f"Attempting download from: {url}")
                urlretrieve(url, zip_path)
                # Marine Regions redirects unauthenticated requests to an HTML
                # acceptance page (HTTP 200, not a network error).  Check that we
                # actually got a zip before accepting it.
                if not zipfile.is_zipfile(zip_path):
                    logger.warning(
                        f"Download from {url} returned non-zip content "
                        "(likely a terms-of-service page requiring browser interaction)"
                    )
                    zip_path.unlink(missing_ok=True)
                    continue
                break
            except Exception as e:  # noqa: BLE001 - download fallback: try the next URL
                logger.warning(f"Download failed from {url}: {e}")
                zip_path.unlink(missing_ok=True)
                continue
        else:
            raise FileNotFoundError(
                "Automated EEZ data download failed. "
                "Marine Regions requires accepting a terms-of-service form in a browser.\n"
                + _MANUAL_INSTALL
            )
        logger.info(f"Downloaded EEZ data to: {zip_path}")

        # Extract and validate the GeoPackage file
        if not _extract_and_validate_eez_data(zip_path, eez_file_path):
            raise FileNotFoundError(
                "Downloaded EEZ data does not contain valid EEZ boundaries "
                "with expected schema (SOVEREIGN1, GEONAME, AREA_KM2).\n"
                + _MANUAL_INSTALL
            )

        # Clean up zip file
        zip_path.unlink()
        logger.info(f"EEZ data extracted to: {eez_file_path}")

    except FileNotFoundError:
        # Expected failures (ToS redirect, schema mismatch) — clean up zip and
        # re-raise without adding a redundant traceback on top of the message.
        if zip_path.exists():
            zip_path.unlink()
        raise
    except Exception:
        logger.exception("Failed to download or extract EEZ data")
        if zip_path.exists():
            zip_path.unlink()
        raise

    return eez_file_path


def _extract_and_validate_eez_data(zip_path: Path, eez_file_path: Path) -> bool:
    """
    Extract GeoPackage from zip and validate it contains expected EEZ schema.

    Parameters
    ----------
    zip_path : Path
        Path to the downloaded zip file
    eez_file_path : Path
        Target path for the validated EEZ GeoPackage

    Returns
    -------
    bool
        True if extraction and validation succeeded, False otherwise
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            # Look for .gpkg files in the zip
            gpkg_files = [name for name in zip_ref.namelist() if name.endswith(".gpkg")]
            if not gpkg_files:
                logger.warning("No GeoPackage (.gpkg) file found in downloaded zip")
                return False

            # Try each GeoPackage file until we find one with valid EEZ data
            for gpkg_name in gpkg_files:
                try:
                    # Extract to temporary location for validation
                    gpkg_basename = Path(gpkg_name).name
                    temp_path = eez_file_path.parent / f"temp_{gpkg_basename}"
                    zip_ref.extract(gpkg_name, eez_file_path.parent)
                    extracted_path = eez_file_path.parent / gpkg_name
                    extracted_dir = extracted_path.parent
                    extracted_path.rename(temp_path)
                    # Remove any subdirectory created by extract() (e.g. World_EEZ_v12_20231025/)
                    if extracted_dir != eez_file_path.parent:
                        with contextlib.suppress(OSError):
                            extracted_dir.rmdir()

                    # Validate the GeoPackage contains expected EEZ schema
                    if _validate_eez_schema(temp_path):
                        # Valid EEZ data found - move to final location
                        temp_path.rename(eez_file_path)
                        logger.info(f"Successfully validated EEZ data from {gpkg_name}")
                        return True
                    # Invalid schema - clean up and try next file
                    logger.warning(
                        f"GeoPackage {gpkg_name} does not contain valid EEZ schema"
                    )
                    temp_path.unlink(missing_ok=True)

                except Exception as e:  # noqa: BLE001 - skip unreadable GeoPackage, try the next one
                    logger.warning(f"Failed to process {gpkg_name}: {e}")
                    continue

            logger.error("No valid EEZ GeoPackage found in zip file")
            return False

    except Exception:
        logger.exception("Failed to extract GeoPackage")
        return False


def _validate_eez_schema(gpkg_path: Path) -> bool:
    """
    Validate that a GeoPackage contains expected EEZ fields and data.

    Parameters
    ----------
    gpkg_path : Path
        Path to the GeoPackage file to validate

    Returns
    -------
    bool
        True if the GeoPackage contains valid EEZ data with expected schema
    """
    try:
        import geopandas as gpd

        # Try to read the GeoPackage
        gdf = gpd.read_file(gpkg_path)

        # Check if it has the expected EEZ fields
        missing_fields = [
            field for field in EXPECTED_EEZ_FIELDS if field not in gdf.columns
        ]
        if missing_fields:
            logger.warning(f"GeoPackage missing expected EEZ fields: {missing_fields}")
            return False

        # Check if it has geometry data
        if gdf.empty or gdf.geometry.isna().all():
            logger.warning("GeoPackage contains no valid geometry data")
            return False

        # Basic sanity check - should have reasonable number of EEZ zones
        if len(gdf) < 100:  # Real EEZ data should have 200+ zones globally
            logger.warning(
                f"GeoPackage contains suspiciously few EEZ zones: {len(gdf)}"
            )
            return False

        logger.debug(
            f"EEZ validation successful: {len(gdf)} zones, expected fields present"
        )
        return True

    except Exception as e:  # noqa: BLE001 - schema check returns False on any read failure
        logger.warning(f"Failed to validate EEZ schema: {e}")
        return False


def load_eez_data(
    bbox: tuple[float, float, float, float] | None = None,
) -> gpd.GeoDataFrame:
    """
    Load EEZ boundary data as a GeoDataFrame with optional spatial filtering.

    Parameters
    ----------
    bbox : tuple of float, optional
        Bounding box to filter EEZ data (min_lon, min_lat, max_lon, max_lat).
        If None, loads global EEZ dataset. Spatial filtering is applied at
        read-time for optimal performance.

    Returns
    -------
    geopandas.GeoDataFrame
        EEZ boundaries with country information and geometry.

    Notes
    -----
    Uses GeoPandas spatial windowing (bbox parameter to read_file) for efficient
    filtering at read-time, avoiding memory overhead of loading the full global
    dataset when only a small cruise area is needed.
    """
    eez_file = ensure_eez_data()

    logger.debug(f"Loading EEZ data from: {eez_file}")

    # Use GeoPandas spatial windowing for efficient bbox filtering at read-time
    if bbox is not None:
        # GeoPandas expects bbox as (minx, miny, maxx, maxy) - same as our format
        logger.debug(f"Loading EEZ data with spatial filter: {bbox}")
        eez_gdf = gpd.read_file(eez_file, bbox=bbox)
        logger.debug(f"Spatially filtered to {len(eez_gdf)} EEZ zones in bounding box")
    else:
        # Load full global dataset when no bbox specified
        logger.debug("Loading full global EEZ dataset")
        eez_gdf = gpd.read_file(eez_file)
        logger.debug(f"Loaded {len(eez_gdf)} EEZ zones globally")

    return eez_gdf


def get_eez_for_point(lat: float, lon: float) -> dict | None:
    """
    Determine which EEZ contains a given point.

    Parameters
    ----------
    lat : float
        Latitude in decimal degrees.
    lon : float
        Longitude in decimal degrees.

    Returns
    -------
    dict or None
        Dictionary with EEZ information (country, zone name, etc.) if point
        is within an EEZ, None if in international waters.

    Notes
    -----
    For single point queries, this function loads only EEZ zones near the
    point to optimize performance.
    """
    # Create a small bounding box around the point for efficient loading
    buffer = 1.0  # degrees
    bbox = (lon - buffer, lat - buffer, lon + buffer, lat + buffer)

    eez_gdf = load_eez_data(bbox=bbox)

    if eez_gdf.empty:
        return None

    # Create point geometry
    point = Point(lon, lat)

    # Find EEZ containing the point
    containing_eez = eez_gdf[eez_gdf.geometry.contains(point)]

    if containing_eez.empty:
        return None

    # Return information about the first matching EEZ
    eez_info = containing_eez.iloc[0]
    return {
        "country": eez_info.get("SOVEREIGN1", "Unknown"),
        "eez_name": eez_info.get("GEONAME", "Unknown"),
        "area_km2": eez_info.get("AREA_KM2", 0),
        "iso_code": eez_info.get("ISO_SOV1", "Unknown"),
    }
