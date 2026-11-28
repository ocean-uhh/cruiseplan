"""
Test suite for cruiseplan.cli.map command - Thin CLI Architecture.

This module implements streamlined tests for the thin CLI layer that only
tests argument passing to the API. Business logic testing happens in API tests.
"""

import argparse
from pathlib import Path
from unittest.mock import patch

import pytest

import cruiseplan
from cruiseplan.cli.map import run


class TestMapThinCLI:
    """Test suite for thin CLI map functionality."""

    def test_minimal_map_command(self):
        """Test minimal map command with required arguments."""
        args = argparse.Namespace(
            config_path=Path("test.yaml"),
            output_dir="data",
            output=None,
            format=None,
            bathy_source="etopo2022",
            bathy_dir="data",
            bathy_stride=5,
            figsize=None,
            show_plot=False,
            no_ports=False,
            no_title=False,
            no_labels=False,
            no_legend=False,
            verbose=False,
        )

        with patch("cruiseplan.map") as mock_map:
            # Mock successful map response
            mock_map.return_value = cruiseplan.MapResult(
                map_files=[Path("data/test_map.png"), Path("data/test_catalog.kml")],
                format="all",
                summary={
                    "config_file": "test.yaml",
                    "format": "all",
                    "files_generated": 2,
                    "output_dir": "data",
                },
            )

            run(args)

            # Verify API was called with correct arguments
            mock_map.assert_called_once_with(
                config_path=Path("test.yaml"),
                output_dir="data",
                output=None,
                format="all",
                bathy_source="etopo2022",
                bathy_dir="data",
                bathy_stride=5,
                bathy_contours=None,
                lat_bounds=None,
                lon_bounds=None,
                figsize=None,
                show_plot=False,
                no_ports=False,
                no_title=False,
                no_labels=False,
                no_legend=False,
                verbose=False,
                max_depth=None,
                include_eez=False,
            )

    def test_map_with_custom_options(self):
        """Test map command with custom options."""
        args = argparse.Namespace(
            config_path=Path("custom.yaml"),
            output_dir="/custom/output",
            output="custom_map",
            format=["png"],
            bathy_source="gebco2025",
            bathy_dir="/custom/bathy",
            bathy_stride=10,
            figsize=[12.0, 8.0],
            show_plot=True,
            no_ports=True,
            no_title=False,
            no_labels=False,
            no_legend=False,
            verbose=True,
        )

        with patch("cruiseplan.map") as mock_map:
            mock_map.return_value = cruiseplan.MapResult(
                map_files=[Path("/custom/output/custom_map_map.png")],
                format="png",
                summary={
                    "config_file": "custom.yaml",
                    "format": "png",
                    "files_generated": 1,
                    "output_dir": "/custom/output",
                },
            )

            run(args)

            mock_map.assert_called_once_with(
                config_path=Path("custom.yaml"),
                output_dir="/custom/output",
                output="custom_map",
                format="png",
                bathy_source="gebco2025",
                bathy_dir="/custom/bathy",
                bathy_stride=10,
                bathy_contours=None,
                lat_bounds=None,
                lon_bounds=None,
                figsize=[12.0, 8.0],
                show_plot=True,
                no_ports=True,
                no_title=False,
                no_labels=False,
                no_legend=False,
                verbose=True,
                max_depth=None,
                include_eez=False,
            )

    def test_map_failure(self):
        """Test map command when generation fails."""
        args = argparse.Namespace(
            config_path=Path("invalid.yaml"), output_dir="data", verbose=False
        )

        with patch("cruiseplan.map") as mock_map:
            mock_map.return_value = cruiseplan.MapResult(
                map_files=[],
                format="all",
                summary={
                    "config_file": "invalid.yaml",
                    "format": "all",
                    "files_generated": 0,
                    "error": "Configuration invalid",
                },
            )

            with pytest.raises(SystemExit) as exc_info:
                run(args)

            assert exc_info.value.code == 1

    def test_default_argument_handling(self):
        """Test that missing arguments get proper defaults."""
        # Minimal args - missing optional attributes
        args = argparse.Namespace(
            config_path=Path("test.yaml")
            # Missing: output_dir, format, bathy_source, etc.
        )

        with patch("cruiseplan.map") as mock_map:
            mock_map.return_value = cruiseplan.MapResult(
                map_files=[Path("data/test_map.png")],
                format="all",
                summary={"config_file": "test.yaml", "files_generated": 1},
            )

            run(args)

            # Should use defaults for missing arguments
            mock_map.assert_called_once_with(
                config_path=Path("test.yaml"),
                output_dir="data",  # default
                output=None,  # default
                format="all",  # default
                bathy_source="gebco2025",  # default
                bathy_dir="data/bathymetry",  # default
                bathy_stride=5,  # default
                bathy_contours=None,  # default
                lat_bounds=None,  # default
                lon_bounds=None,  # default
                figsize=None,  # default
                show_plot=False,  # default
                no_ports=False,  # default
                no_title=False,  # default
                no_labels=False,  # default
                no_legend=False,  # default
                verbose=False,  # default
                max_depth=None,  # default
                include_eez=False,  # default
            )


class TestMapResultType:
    """Test the MapResult type for completeness."""

    def test_map_result_success(self):
        """Test MapResult with successful map generation."""
        map_files = [Path("map.png"), Path("catalog.kml")]
        result = cruiseplan.MapResult(
            map_files=map_files,
            format="all",
            summary={"files_generated": 2, "config_file": "test.yaml"},
        )

        assert result.map_files == map_files
        assert bool(result) is True
        assert len(result.map_files) == 2
        assert "✅ Map generation (all) complete" in str(result)
        assert "(2 files)" in str(result)

    def test_map_result_failure(self):
        """Test MapResult with failed map generation."""
        result = cruiseplan.MapResult(
            map_files=[],
            format="all",
            summary={"files_generated": 0, "error": "Generation failed"},
        )

        assert result.map_files == []
        assert bool(result) is False
        assert len(result.map_files) == 0
        assert "❌ Map generation (all) failed" in str(result)
