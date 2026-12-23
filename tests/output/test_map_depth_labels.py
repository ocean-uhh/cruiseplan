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
import pytest

import cruiseplan.data.bathymetry as bathy_module
from cruiseplan.output.map_generator import _draw_map, _format_depth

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
