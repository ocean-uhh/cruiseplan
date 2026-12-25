"""Tests for finding the EEZ polygon file (cache names, environment variable)."""

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Polygon

import cruiseplan.data.eez_boundaries as eez


def _write_polygons(path):
    """Write a one-zone GeoPackage with the Marine Regions polygon fields."""
    gpd.GeoDataFrame(
        {"SOVEREIGN1": ["Iceland"], "GEONAME": ["Icelandic EEZ"], "AREA_KM2": [1.0]},
        geometry=[Polygon([(-20, 63), (-10, 63), (-10, 67), (-20, 67)])],
        crs="EPSG:4326",
    ).to_file(path, driver="GPKG")


def _write_lines(path):
    """Write a one-line GeoPackage shaped like the boundary-lines file."""
    gpd.GeoDataFrame(
        {"LINE_NAME": ["Iceland - Faroe"]},
        geometry=[LineString([(-10, 63), (-8, 64)])],
        crs="EPSG:4326",
    ).to_file(path, driver="GPKG")


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    """Point the EEZ cache at an empty folder and clear the variable."""
    monkeypatch.setattr(eez, "EEZ_CACHE_DIR", tmp_path)
    monkeypatch.delenv(eez.EEZ_FILE_ENV, raising=False)
    return tmp_path


def test_marine_regions_name_is_found(cache_dir):
    _write_polygons(cache_dir / "eez_v12.gpkg")
    assert eez.eez_path() == cache_dir / "eez_v12.gpkg"


def test_old_cache_name_is_still_read(cache_dir):
    _write_polygons(cache_dir / "eez_boundaries.gpkg")
    assert eez.eez_path() == cache_dir / "eez_boundaries.gpkg"


def test_nothing_installed_returns_none(cache_dir):
    assert eez.eez_path() is None


def test_boundary_lines_are_refused(cache_dir):
    _write_lines(cache_dir / "eez_boundaries.gpkg")
    with pytest.raises(
        FileNotFoundError, match="boundary lines, not the zone polygons"
    ):
        eez.eez_path()


def test_environment_variable_wins(cache_dir, tmp_path_factory, monkeypatch):
    _write_polygons(cache_dir / "eez_v12.gpkg")
    elsewhere = tmp_path_factory.mktemp("repo") / "eez_v12.gpkg"
    _write_polygons(elsewhere)
    monkeypatch.setenv(eez.EEZ_FILE_ENV, str(elsewhere))
    assert eez.eez_path() == elsewhere
    assert eez.ensure_eez_data() == elsewhere


def test_environment_variable_missing_file(cache_dir, monkeypatch):
    monkeypatch.setenv(eez.EEZ_FILE_ENV, str(cache_dir / "nope.gpkg"))
    with pytest.raises(FileNotFoundError, match="no such file"):
        eez.eez_path()


def test_load_reads_the_found_file(cache_dir):
    _write_polygons(cache_dir / "eez_v12.gpkg")
    zones = eez.load_eez_data(bbox=(-25, 60, -5, 70))
    assert list(zones["GEONAME"]) == ["Icelandic EEZ"]


def test_other_polygons_are_refused(cache_dir):
    gpd.GeoDataFrame(
        {"name": ["box"]},
        geometry=[Polygon([(0, 0), (1, 0), (1, 1)])],
        crs="EPSG:4326",
    ).to_file(cache_dir / "eez_v12.gpkg", driver="GPKG")
    with pytest.raises(FileNotFoundError, match="lacks the EEZ fields"):
        eez.eez_path()


def test_unreadable_file_is_refused(cache_dir):
    (cache_dir / "eez_v12.gpkg").write_text("not a geopackage")
    with pytest.raises(FileNotFoundError, match="cannot be read"):
        eez.eez_path()
