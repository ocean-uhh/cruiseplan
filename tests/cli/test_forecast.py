"""cruiseplan list and cruiseplan forecast on a real schedule (tc2_two_legs)."""

import sys
from pathlib import Path

import pytest

import cruiseplan
from cruiseplan.cli.main import main

FIXTURE = Path(__file__).parents[1] / "fixtures" / "tc2_two_legs.yaml"
START = "2026-08-30T14:00:00"


@pytest.fixture(scope="module")
def schedule_nc(tmp_path_factory) -> Path:
    """The NetCDF schedule of tc2_two_legs."""
    out = tmp_path_factory.mktemp("tc2")
    files = cruiseplan.schedule(
        FIXTURE, output_dir=str(out), format="netcdf"
    ).files_created
    return next(Path(f) for f in files if str(f).endswith("_schedule.nc"))


def _cli(monkeypatch, *argv: str) -> int:
    """Run the CLI and return its exit status (0 when it returns)."""
    monkeypatch.setattr(sys, "argv", ["cruiseplan", *argv])
    try:
        main()
    except SystemExit as exc:
        return exc.code
    return 0


def test_list_prints_every_activity_with_its_index(schedule_nc, monkeypatch, capsys):
    """list_activities and `cruiseplan list` give the same table."""
    table = cruiseplan.list_activities(schedule_nc).output
    assert _cli(monkeypatch, "list", str(schedule_nc)) == 0
    assert capsys.readouterr().out.strip() == table.strip()
    assert "STN_001" in table


def test_text_forecast_goes_to_stdout(schedule_nc, monkeypatch, capsys):
    """The text forecast states its anchor, as cruiseplan.forecast returns it."""
    expected = cruiseplan.forecast(
        schedule_nc, start_index=2, start_time=START, duration_hours=12
    ).output
    status = _cli(
        monkeypatch,
        "forecast",
        str(schedule_nc),
        "--start-index",
        "2",
        "--start-time",
        START,
        "--duration",
        "12",
    )
    assert status == 0
    assert capsys.readouterr().out.strip() == expected.strip()
    assert "% Anchor = Row 2" in expected


def test_tex_without_a_window_is_the_station_table(
    schedule_nc, tmp_path, monkeypatch, capsys
):
    """--format tex without --start-index writes the whole-schedule station table."""
    status = _cli(
        monkeypatch,
        "forecast",
        str(schedule_nc),
        "--format",
        "tex",
        "-o",
        str(tmp_path),
        "--output",
        "plan.tex",
    )
    assert status == 0
    assert "Generated TeX station table" in capsys.readouterr().out
    assert "STN" in (tmp_path / "plan.tex").read_text()


@pytest.mark.parametrize("fmt", ["kml", "png"])
def test_map_formats_need_a_window(schedule_nc, monkeypatch, capsys, fmt):
    """KML and PNG without --start-index and --start-time fail with one line."""
    assert _cli(monkeypatch, "forecast", str(schedule_nc), "--format", fmt) == 1
    assert "requires --start-index and --start-time" in capsys.readouterr().err
    with pytest.raises(cruiseplan.ConfigError, match="needs start_index"):
        cruiseplan.forecast(schedule_nc, format=fmt)


def test_start_index_alone_is_an_error(schedule_nc, monkeypatch, capsys):
    """--start-index needs --start-time (and start_index= needs start_time=)."""
    assert _cli(monkeypatch, "forecast", str(schedule_nc), "--start-index", "1") == 1
    assert "--start-index requires --start-time" in capsys.readouterr().err
    with pytest.raises(cruiseplan.ConfigError, match="given together"):
        cruiseplan.forecast(schedule_nc, start_index=1)


def test_unknown_format_is_an_error(schedule_nc):
    with pytest.raises(cruiseplan.ConfigError, match="expected one of"):
        cruiseplan.forecast(schedule_nc, format="pdf", start_index=1, start_time=START)


def test_missing_schedule_file(tmp_path, monkeypatch, capsys):
    assert _cli(monkeypatch, "list", str(tmp_path / "none.nc")) == 1
    assert "ERROR" in capsys.readouterr().err
