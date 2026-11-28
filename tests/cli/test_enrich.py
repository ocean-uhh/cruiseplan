"""
Test suite for cruiseplan.cli.enrich command - Thin CLI Architecture.

This module implements streamlined tests for the thin CLI layer that only
tests argument passing to the API. Business logic testing happens in API tests.
"""

import argparse
from pathlib import Path
from unittest.mock import patch

import cruiseplan
from cruiseplan.cli.enrich import run


class TestEnrichThinCLI:
    """Test suite for thin CLI enrich functionality."""

    def test_minimal_enrich_command(self):
        """Test minimal enrich command with required arguments."""
        args = argparse.Namespace(
            config_path=Path("test.yaml"),
            output_dir=Path("data"),
            add_depths=False,
            add_coords=False,
            expand_sections=False,
            bathy_source="etopo2022",
            bathy_dir=Path("data"),
            verbose=False,
        )

        with patch("cruiseplan.enrich") as mock_enrich:
            # Mock successful API response
            mock_enrich.return_value = cruiseplan.EnrichResult(
                output_file=Path("data/test_enriched.yaml"),
                files_created=[Path("data/test_enriched.yaml")],
                summary={"stations_enriched": 3},
            )

            run(args)

            # Verify API was called with correct arguments
            mock_enrich.assert_called_once_with(
                config_path=Path("test.yaml"),
                output_dir="data",
                output=None,
                add_depths=False,
                add_coords=False,
                expand_sections=False,
                bathy_source="etopo2022",
                bathy_dir="data",
                verbose=False,
            )

    def test_enrich_with_all_flags_enabled(self):
        """Test enrich command with all enrichment flags enabled."""
        args = argparse.Namespace(
            config_path=Path("tc1_single.yaml"),
            output_dir=Path("custom_output"),
            output="custom_base",
            add_depths=True,
            add_coords=True,
            expand_sections=True,
            bathy_source="gebco2025",
            bathy_dir=Path("custom_bathy"),
            verbose=True,
        )

        with patch("cruiseplan.enrich") as mock_enrich:
            mock_enrich.return_value = cruiseplan.EnrichResult(
                output_file=Path("custom_output/custom_base_enriched.yaml"),
                files_created=[Path("custom_output/custom_base_enriched.yaml")],
                summary={"stations_enriched": 5, "depths_added": 5},
            )

            run(args)

            mock_enrich.assert_called_once_with(
                config_path=Path("tc1_single.yaml"),
                output_dir="custom_output",
                output="custom_base",
                add_depths=True,
                add_coords=True,
                expand_sections=True,
                bathy_source="gebco2025",
                bathy_dir="custom_bathy",
                verbose=True,
            )

    def test_default_argument_handling(self):
        """Test that missing arguments get proper defaults."""
        # Minimal args - missing optional attributes
        args = argparse.Namespace(
            config_path=Path("test.yaml")
            # Missing: output_dir, output, add_depths, etc.
        )

        with patch("cruiseplan.enrich") as mock_enrich:
            mock_enrich.return_value = cruiseplan.EnrichResult(
                output_file=Path("data/test_enriched.yaml"),
                files_created=[Path("data/test_enriched.yaml")],
                summary={},
            )

            run(args)

            # Should use defaults for missing arguments
            mock_enrich.assert_called_once_with(
                config_path=Path("test.yaml"),
                output_dir="data",  # default
                output=None,  # default
                add_depths=False,  # default
                add_coords=False,  # default
                expand_sections=False,  # default
                bathy_source="gebco2025",  # default
                bathy_dir="data/bathymetry",  # default
                verbose=False,  # default
            )


class TestEnrichResultType:
    """Test the EnrichResult type for completeness."""

    def test_enrich_result_creation(self):
        """Test EnrichResult can be created and used."""
        result = cruiseplan.EnrichResult(
            output_file=Path("test.yaml"),
            files_created=[Path("test.yaml"), Path("other.yaml")],
            summary={"stations": 5},
        )

        assert result.output_file == Path("test.yaml")
        assert len(result.files_created) == 2
        assert result.summary["stations"] == 5
        assert "✅ Enrichment complete" in str(result)
        assert "(2 files)" in str(result)
