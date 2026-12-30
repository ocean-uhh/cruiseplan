"""
Depth labels on the map: positive down, in m, from a real bathymetry subset.

The map reads elevation (negative below sea level) from a real GEBCO 2025
subset near Halifax (``tests/fixtures/bathymetry/gebco2025_halifax_subset.nc``,
ocean to -143 m) and must label it as depth.
"""

import matplotlib

matplotlib.use("Agg")  # non-interactive backend, set before pyplot is imported

import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pytest
import xarray as xr

import cruiseplan.data.bathymetry as bathy_module
from cruiseplan.output.map_generator import (
    _deepest_in_view,
    _draw_map,
    _format_depth,
    calculate_optimal_figsize,
    depth_levels,
    plot_bathymetry,
)

HALIFAX = (
    Path(__file__).parent.parent
    / "fixtures"
    / "bathymetry"
    / "gebco2025_halifax_subset.nc"
)


@pytest.mark.parametrize(
    ("elevation", "label"), [(-2500.0, "2500"), (-50.0, "50"), (0.0, "0")]
)
def test_format_depth_is_positive_down(elevation, label):
    """An elevation level is labelled as a positive depth."""
    assert _format_depth(elevation) == label


def test_map_colorbar_and_contours_label_positive_depths(tmp_path):
    """The colorbar and contour labels of a drawn map show positive depths."""
    shutil.copy(HALIFAX, tmp_path / bathy_module.GEBCO_NC_FILENAME)
    map_data = {"title": "test", "points": [], "lines": [], "areas": []}
    _draw_map(
        map_data,
        (-63.9, -63.4, 44.35, 44.75),
        (6, 5),
        bathy_source="gebco2025",
        bathy_stride=1,
        bathy_dir=str(tmp_path),
        bathy_contours=[50, 100],
        max_depth=150,
        contour_smoothing_cells=0,
        include_eez=False,
        no_title=True,
        no_labels=True,
        no_legend=True,
    )
    fig = plt.gcf()
    cbar_ax = fig.axes[-1]
    assert cbar_ax.get_ylabel() == "Depth (m)"
    fig.canvas.draw()
    ticks = [t.get_text() for t in cbar_ax.get_yticklabels() if t.get_text()]
    assert ticks
    assert all(not t.startswith(("-", "\u2212")) for t in ticks)
    contour_labels = [t.get_text() for t in fig.axes[0].texts]
    assert set(contour_labels) <= {"50", "100"}
    assert contour_labels
    plt.close(fig)


def _draw_halifax(tmp_path, **kwargs):
    """Draw the Halifax subset map and return its figure."""
    shutil.copy(HALIFAX, tmp_path / bathy_module.GEBCO_NC_FILENAME)
    options = {
        "bathy_source": "gebco2025",
        "bathy_stride": 1,
        "bathy_dir": str(tmp_path),
        "bathy_contours": [50, 100],
        "max_depth": None,
        "contour_smoothing_cells": 0,
        "include_eez": False,
        "no_title": True,
        "no_labels": True,
        "no_legend": True,
    }
    options.update(kwargs)
    map_data = {"title": "test", "points": [], "lines": [], "areas": []}
    _draw_map(map_data, (-63.9, -63.4, 44.35, 44.75), (6, 5), **options)
    return plt.gcf()


@pytest.mark.parametrize(
    ("max_depth", "step"), [(143, 20), (1000, 100), (2600, 500), (5300, 1000)]
)
def test_depth_levels_use_round_steps(max_depth, step):
    """Levels step by a round number, 5 to 10 water bands, then 0 and 200 m."""
    levels = depth_levels(max_depth)
    water = levels[:-2]
    assert levels[-2:] == [0, 200]
    assert 5 <= len(water) <= 10
    assert all(b - a == step for a, b in zip(water, [*water[1:], 0], strict=True))
    assert water[0] <= -max_depth
    assert all(a < b for a, b in zip(levels, levels[1:], strict=False))


def test_levels_follow_the_depths_on_the_map(tmp_path):
    """Without max_depth, the colour levels span the deepest water on the map."""
    with xr.open_dataset(HALIFAX, engine="netcdf4") as grid:
        in_view = grid.elevation.sel(lon=slice(-63.9, -63.4), lat=slice(44.35, 44.75))
        deepest = -float(in_view.min())
    fig = _draw_halifax(tmp_path)
    levels = fig.axes[0].collections[0].levels
    step = levels[1] - levels[0]
    assert -deepest - step < levels[0] <= -deepest
    assert len(levels) <= 20
    plt.close(fig)


def test_contour_smoothing_changes_only_the_lines(tmp_path):
    """Smoothing makes shorter contour lines and leaves the filled levels alone."""

    def line_vertices(fig):
        lines = fig.axes[0].collections[1]
        return sum(len(path.vertices) for path in lines.get_paths())

    raw = _draw_halifax(tmp_path)
    raw_levels, raw_vertices = (
        list(raw.axes[0].collections[0].levels),
        line_vertices(raw),
    )
    plt.close(raw)
    smooth = _draw_halifax(tmp_path, contour_smoothing_cells=3)
    assert list(smooth.axes[0].collections[0].levels) == raw_levels
    assert line_vertices(smooth) < raw_vertices
    plt.close(smooth)


def test_zero_max_depth_draws_no_bathymetry(tmp_path):
    """A max_depth of 0 is refused; the map is drawn without bathymetry."""
    shutil.copy(HALIFAX, tmp_path / bathy_module.GEBCO_NC_FILENAME)
    fig, ax = plt.subplots()
    assert not plot_bathymetry(
        ax, -63.9, -63.4, 44.35, 44.75, "gebco2025", 1, str(tmp_path), max_depth=0
    )
    plt.close(fig)


@pytest.mark.parametrize(
    ("bounds", "expected"),
    [
        ((-10.0, 10.0, -10.0, 10.0), (6.0, 6.0)),
        ((-63.9, -63.4, 44.35, 44.75), (6.0 * 0.5 * 0.7133 / 0.4, 6.0)),
        ((-40.0, 0.0, 60.0, 62.0), (6.0, 2.0)),
    ],
)
def test_map_figure_is_two_thirds_wide_and_no_taller(bounds, expected):
    """Maps are 6 in wide; a tall map gets a narrower figure, a flat one a minimum height."""
    width, height = calculate_optimal_figsize(bounds)
    assert (width, height) == pytest.approx(expected, rel=1e-3)


def test_fill_value_is_not_the_deepest_point():
    """Masked cells (a fill value in the file) don't set the colour scale."""
    elevation = np.ma.masked_equal(
        np.array([[-120.0, -32768.0], [-40.0, 10.0]]), -32768.0
    )
    grid = np.zeros((2, 2))
    assert _deepest_in_view(grid, grid, elevation, None) == 120.0
