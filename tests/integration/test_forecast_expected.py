"""
Forecast (at-sea re-anchoring) against hand-calculated schedules.

Rule under test (``generate_forecast`` docstring): the operation at
``start_index`` starts at ``start_time`` (a transit row anchors on the
operation it leads to); with a current position, a transit from it comes
first; every later row keeps its planned offset. Expected values come from
``hand_calc`` (``hand_schedule``, ``hand_forecast``), not from the code.
"""

import importlib
import logging
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import xarray as xr
import yaml
from hand_calc import gc_nm, hand_anchor, hand_forecast, hand_schedule

import cruiseplan
from cruiseplan.forecast.generator import generate_forecast
from cruiseplan.forecast.reader import netcdf_to_activity_records, read_schedule
from cruiseplan.utils.units import round_to_minutes

cli_main = importlib.import_module("cruiseplan.cli.main")
ROOT = Path(__file__).parent.parent.parent
CONFIGS = {
    "pycnmix": ROOT / "data" / "pycnmix-2026-v1.yaml",
    "mooring_sequence": ROOT / "tests" / "fixtures" / "mooring_sequence_greenland.yaml",
    "tc2_two_legs": ROOT / "tests" / "fixtures" / "tc2_two_legs.yaml",
    # Leg1 10 kt, Leg2 5 kt, Leg3 15 kt
    "pycnmix_leg_speeds": ROOT / "tests" / "fixtures" / "pycnmix_leg_speeds.yaml",
}
T_TOL_S = 30.0
SHIFT = timedelta(hours=3)


def load(name: str) -> dict:
    """Read a config with yaml.safe_load (not through cruiseplan)."""
    return yaml.safe_load(CONFIGS[name].read_text())


def netcdf_for(tmp_path: Path, cfg: dict, stem: str) -> Path:
    """Write cfg to tmp_path and schedule it to NetCDF."""
    path = tmp_path / f"{stem}.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        logging.disable(logging.WARNING)
        try:
            files = cruiseplan.schedule(
                config_path=path, output_dir=str(tmp_path / stem), format="netcdf"
            ).files_created
        finally:
            logging.disable(logging.NOTSET)
    return next(Path(f) for f in files if str(f).endswith(".nc"))


_DATASETS: dict[Path, object] = {}


def forecast_rows(
    nc_path: Path,
    index: int,
    start: datetime,
    hours: float = 1e6,
    position: tuple[float, float] | None = None,
) -> list[tuple]:
    """Forecast rows from generate_forecast."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if nc_path not in _DATASETS:
            _DATASETS[nc_path] = read_schedule(nc_path).load()
        return generate_forecast(
            _DATASETS[nc_path], index, start.isoformat(), hours, position
        )


def forecast(nc_path: Path, index: int, start: datetime, hours: float = 1e6, **kw):
    """Forecast rows as {original index: start time}."""
    return {row[0]: row[1] for row in forecast_rows(nc_path, index, start, hours, **kw)}


def anchors(n: int) -> range:
    """Anchor indices: all of them, thinned to about 40 for long schedules."""
    return range(0, n, max(1, n // 40))


def seconds(a: datetime, b: datetime) -> float:
    """Absolute difference in seconds."""
    return abs((a - b).total_seconds())


def index_of(hand: list, label: str, nth: int = 0) -> int:
    """Index of the nth hand row with this label (same order as the NetCDF)."""
    return [i for i, r in enumerate(hand) if r.name == label][nth]


# =============================================================================
# Consistency across anchors
# =============================================================================


@pytest.mark.parametrize("name", list(CONFIGS))
def test_anchor_at_original_time_reproduces_schedule(tmp_path, name):
    """From every index i at the hand start of its anchor, later rows get their hand start."""
    cfg = load(name)
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, name)
    worst = 0.0
    for i in anchors(len(hand)):
        k = hand_anchor(hand, i)
        fc = forecast(nc_path, i, hand[k].start)
        assert sorted(fc) == list(range(k, len(hand)))
        worst = max(worst, *(seconds(t, hand[j].start) for j, t in fc.items()))
    assert worst <= T_TOL_S


@pytest.mark.parametrize("name", list(CONFIGS))
def test_shifted_anchor_shifts_everything(tmp_path, name):
    """Anchor i at its anchor's hand start + 3 h: every later row is hand + 3 h."""
    cfg = load(name)
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, name)
    for i in anchors(len(hand)):
        fc = forecast(nc_path, i, hand[hand_anchor(hand, i)].start + SHIFT)
        for j, t in fc.items():
            assert seconds(t, hand[j].start + SHIFT) <= T_TOL_S, (i, j)


@pytest.mark.parametrize("name", list(CONFIGS))
def test_anchors_i_and_i_plus_k_agree(tmp_path, name):
    """Forecasts from i, i+1, i+2 (each at its own shifted start) agree on later ops."""
    cfg = load(name)
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, name)
    for i in anchors(len(hand) - 2):
        runs = [
            forecast(nc_path, i + k, hand[hand_anchor(hand, i + k)].start + SHIFT, 400)
            for k in range(3)
        ]
        common = set(runs[0]) & set(runs[1]) & set(runs[2])
        # The start time and each row are floored to whole seconds: two
        # floors, so up to 2 s apart (e.g. a row on 15:00:00 after a wait
        # that ends exactly at a leg's given start)
        for j in common:
            assert seconds(runs[0][j], runs[1][j]) <= 2
            assert seconds(runs[0][j], runs[2][j]) <= 2


@pytest.mark.parametrize("name", list(CONFIGS))
def test_transit_row_starts_the_transit(tmp_path, name):
    """Anchored on transit row i at T: the transit starts at T, op i+1 at T + its minutes."""
    cfg = load(name)
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, name)
    t0 = datetime(2026, 3, 9, 8, 0)
    transits = [i for i, r in enumerate(hand) if r.kind == "transit"]
    for i in transits[:: max(1, len(transits) // 20)]:
        expected = hand_forecast(hand, i, t0)
        fc = forecast(nc_path, i, t0)
        assert sorted(fc) == [r.index for r in expected]
        assert fc[i] == t0
        assert seconds(fc[i + 1], t0 + timedelta(minutes=hand[i].minutes)) <= T_TOL_S
        for r in expected:
            assert seconds(fc[r.index], r.start) <= T_TOL_S


def test_anchor_on_transit_versus_on_station(tmp_path):
    """
    Same start time T, anchored on 'Transit to NISS' versus on NISS itself.

    On the transit the ship is starting it at T: NISS at T + 33.61 nm / 10 kt
    = T + 201.65 min (11:21:39). On NISS the ship is there: NISS at T.
    """
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_tr = index_of(hand, "Transit to NISS")
    k_op = index_of(hand, "NISS")
    assert k_op == k_tr + 1
    t0 = datetime(2026, 3, 9, 8, 0)
    from_transit = forecast(nc_path, k_tr, t0)
    from_op = forecast(nc_path, k_op, t0)
    assert hand[k_tr].nm == pytest.approx(33.61, abs=0.01)
    assert from_transit[k_tr] == t0
    assert seconds(from_transit[k_op], datetime(2026, 3, 9, 11, 21, 39)) <= T_TOL_S
    assert from_op[k_op] == t0
    assert k_tr not in from_op
    shift = from_transit[k_op] - from_op[k_op]
    for j in from_op:  # times are floored to whole seconds
        assert seconds(from_transit[j] - shift, from_op[j]) <= 1


def test_anchor_rule_is_stated_in_text_and_tex(tmp_path):
    """The text and TeX forecasts say which rule placed the start time."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_tr = index_of(hand, "Transit to NISS")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        text = cruiseplan.forecast(
            nc_path,
            format="text",
            start_index=k_tr,
            start_time="2026-03-09T08:00:00",
            duration_hours=6,
        ).output
        tex = cruiseplan.forecast(
            nc_path,
            format="tex",
            start_index=k_tr + 1,
            start_time="2026-03-09T08:00:00",
            duration_hours=6,
            output_path=tmp_path / "plan.tex",
        )
        here = cruiseplan.forecast(
            nc_path,
            format="text",
            start_index=k_tr,
            start_time="2026-03-09T08:00:00",
            duration_hours=6,
            current_position=(-74.98, 163.48),
        ).output
    assert (
        f"% Anchor = Row {k_tr} (Transit to NISS) starts at 2026-03-09 08:00 UTC"
        in text
    )
    assert "starting this transit now" in text
    assert tex.success
    assert (
        f"Row {k_tr + 1} (NISS) starts at 2026-03-09 08:00 UTC; the ship is there"
        in (tmp_path / "plan.tex").read_text()
    )
    assert "% Anchor = Ship at -74.9800, 163.4800 at 2026-03-09 08:00 UTC" in here
    assert f"row {k_tr + 1} (NISS)" in here


def test_her_i_versus_i_plus_2(tmp_path):
    """
    Anchor 11 (Transit to NISS), 12 (NISS) and 14 (LDEO_heavy_shallow_recovery),
    each at its own planned start + 3 h, agree on row 16.
    """
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    assert [hand[i].name for i in (11, 12, 14, 16)] == [
        "Transit to NISS",
        "NISS",
        "LDEO_heavy_shallow_recovery",
        "Transit to LDEO_heavy_deep_recovery",
    ]
    row16 = {i: forecast(nc_path, i, hand[i].start + SHIFT)[16] for i in (11, 12, 14)}
    for t in row16.values():
        assert seconds(t, hand[16].start + SHIFT) <= T_TOL_S


@pytest.mark.parametrize("index_label", ["Transit to NISS", "NISS"])
def test_current_position_sets_transit(tmp_path, index_label):
    """Ship between Jang Bogo and NISS at T: NISS starts T + gc(P, NISS) / 10 kt."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k = index_of(hand, index_label)
    k_op = index_of(hand, "NISS")
    t0 = datetime(2026, 3, 9, 8, 0)
    here = (-74.98, 163.48)  # on the way from Jang Bogo to NISS
    nm = gc_nm(here, (-75.14, 163.42))
    assert nm == pytest.approx(9.65, abs=0.01)
    rows = forecast_rows(nc_path, k, t0, position=here)
    first = rows[0]
    assert first[0] == -1
    assert first[1] == t0
    assert first[2] == "transit"
    assert first[8] == "Transit to NISS"
    assert first[5] * 60 == pytest.approx(nm * 6, abs=0.5)
    fc = {row[0]: row[1] for row in rows}
    assert seconds(fc[k_op], t0 + timedelta(minutes=nm * 6)) <= T_TOL_S
    expected = hand_forecast(hand, k, t0, position=here)
    assert [r[0] for r in rows] == [r.index for r in expected]
    for row, r in zip(rows, expected, strict=True):
        assert seconds(row[1], r.start) <= T_TOL_S
        assert row[5] * 60 == pytest.approx(r.minutes, abs=0.5)


def test_current_position_shortens_window(tmp_path):
    """The current-position transit takes time out of the window, in every format."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_op = index_of(hand, "NISS")
    t0 = datetime(2026, 3, 9, 8, 0)
    here = (-74.98, 163.48)
    expected = hand_forecast(hand, k_op, t0, position=here)
    # window ends 1 min before the hand start of LDEO_heavy_shallow_deployment
    k_dep = index_of(hand, "LDEO_heavy_shallow_deployment")
    t_dep = next(r.start for r in expected if r.index == k_dep)
    hours = ((t_dep - t0).total_seconds() / 60 - 1) / 60
    with_pos = forecast(nc_path, k_op, t0, hours, position=here)
    without = forecast(nc_path, k_op, t0, hours)
    assert k_dep not in with_pos
    assert k_dep in without
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wp = cruiseplan.forecast(
            nc_path,
            format="waypoints",
            start_index=k_op,
            start_time=t0.isoformat(),
            duration_hours=hours,
            current_position=here,
        )
    assert wp.success
    assert "LDEO_heavy_shallow_recovery" in wp.output
    assert "LDEO_heavy_shallow_deployment" not in wp.output
    assert wp.output.splitlines()[6] == "1\t74 58.80 S\t163 28.80 E\tMerian"


def test_current_position_in_text_and_tex(tmp_path):
    """Text lists the transit from P; TeX prints NISS at T + 57.9 min (rounded 09:00)."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_op = index_of(hand, "NISS")
    here = (-74.98, 163.48)
    minutes = gc_nm(here, (-75.14, 163.42)) * 6
    assert minutes == pytest.approx(57.9, abs=0.05)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        text = cruiseplan.forecast(
            nc_path,
            format="text",
            start_index=k_op,
            start_time="2026-03-09T08:00:00",
            duration_hours=6,
            current_position=here,
        )
        out = tmp_path / "plan.tex"
        tex = cruiseplan.forecast(
            nc_path,
            format="tex",
            start_index=k_op,
            start_time="2026-03-09T08:00:00",
            duration_hours=6,
            output_path=out,
            current_position=here,
        )
    assert text.success
    lines = [line for line in text.output.splitlines() if not line.startswith("%")]
    lines = [line for line in lines if line]
    assert (
        lines[0] == f"1, 74 58.800 S, 163 28.800 E, Transit to NISS, {minutes / 60:.1f}"
    )
    assert lines[1].split(", ")[3] == "NISS"
    assert tex.success
    row = next(line for line in out.read_text().splitlines() if "& NISS &" in line)
    assert row.startswith("09:00")


def test_current_position_in_kml_and_png(tmp_path, monkeypatch):
    """KML and PNG take their times from the same re-timed forecast."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_op = index_of(hand, "NISS")
    t0 = datetime(2026, 3, 9, 8, 0)
    here = (-74.98, 163.48)
    t_niss = t0 + timedelta(minutes=gc_nm(here, (-75.14, 163.42)) * 6)
    captured = {}

    def capture_map(timeline, output_file, **_kwargs):
        captured["timeline"] = timeline
        return output_file

    monkeypatch.setattr(
        "cruiseplan.api.stationplan_api.generate_map_from_timeline", capture_map
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        png = cruiseplan.forecast(
            nc_path,
            format="png",
            start_index=k_op,
            start_time=t0.isoformat(),
            duration_hours=6,
            output_path=tmp_path / "plan.png",
            current_position=here,
        )
        kml = cruiseplan.forecast(
            nc_path,
            format="kml",
            start_index=k_op,
            start_time=t0.isoformat(),
            duration_hours=6,
            output_path=tmp_path / "plan.kml",
            current_position=here,
        )
    assert png.success
    niss = next(r for r in captured["timeline"] if r.label == "NISS")
    assert seconds(niss.start_time, t_niss) <= T_TOL_S
    assert kml.success
    kml_text = (tmp_path / "plan.kml").read_text()
    niss_kml = kml_text[kml_text.index("<name>NISS</name>") :]
    # 08:00 + 9.65 nm / 10 kt = 08:57:54; KML times are rounded to the minute
    assert f"{t_niss:%H:%M:%S}" == "08:57:54"
    assert "Start: 2026-03-09 08:58" in niss_kml.split("</Placemark>")[0]


# =============================================================================
# Delays and buffer through NetCDF into the forecast
# =============================================================================


def with_delays(delays: dict[str, float]) -> dict:
    """pycnmix with per-operation delay_start values."""
    cfg = load("pycnmix")
    for p in cfg["points"]:
        if p["name"] in delays:
            p["delay_start_minutes"] = delays[p["name"]]
    return cfg


@pytest.mark.parametrize(
    ("delays", "label", "prev_label", "transit_change", "wait"),
    [
        # waited 90 min at NIWA_DITN before starting
        ({"NIWA_DITN": 90.0}, "NIWA_DITN", "Option_E", 0.0, 90.0),
        # the 193.08 nm transit into NIWA_DITN took 60 min less
        ({"NIWA_DITN": -60.0}, "NIWA_DITN", "Option_E", -60.0, 0.0),
        # the transit from the Leg2 departure port took 45 min less
        ({"NISS": -45.0}, "NISS", "Jangbogo Station", -45.0, 0.0),
    ],
)
def test_delay_survives_into_forecast(
    tmp_path, delays, label, prev_label, transit_change, wait
):
    """
    Anchor on the record before the transit at T; the operation starts after
    the previous record, the transit (planned + change) and any wait.

    The forecast reads the actual durations and the wait row from the NetCDF.
    """
    cfg = with_delays(delays)
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "delay")
    k = index_of(hand, label)
    k_tr = index_of(hand, f"Transit to {label}")
    k_prev = k_tr - 1
    assert hand[k_prev].name == prev_label
    planned = hand_schedule(load("pycnmix"))
    planned_transit = planned[index_of(planned, f"Transit to {label}")].minutes
    assert hand[k_tr].minutes == pytest.approx(planned_transit + transit_change)
    if wait:
        assert hand[k - 1].name == f"Waiting before {label}"
        assert hand[k - 1].minutes == pytest.approx(wait)
    else:
        assert k == k_tr + 1
    t0 = datetime(2026, 3, 10, 6, 0)
    rows = {row[0]: row for row in forecast_rows(nc_path, k_prev, t0)}
    assert rows[k_tr][5] * 60 == pytest.approx(
        planned_transit + transit_change, abs=0.5
    )
    expected = t0 + timedelta(
        minutes=hand[k_prev].minutes + planned_transit + transit_change + wait
    )
    assert seconds(rows[k][1], expected) <= T_TOL_S
    assert (
        seconds(rows[k + 1][1], expected + timedelta(minutes=hand[k].minutes))
        <= T_TOL_S
    )
    # same values from the independent hand forecast
    for r in hand_forecast(hand, k_prev, t0):
        assert seconds(rows[r.index][1], r.start) <= T_TOL_S
        assert rows[r.index][5] * 60 == pytest.approx(r.minutes, abs=0.5)


def test_negative_delay_rows_do_not_overlap(tmp_path):
    """With NISS -45 and LDEO_heavy_shallow_deployment -30, each row ends where the next starts."""
    cfg = with_delays({"NISS": -45.0, "LDEO_heavy_shallow_deployment": -30.0})
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "neg")
    k0 = index_of(hand, "Jangbogo Station", 1)
    t0 = datetime(2026, 3, 9, 8, 0)
    rows = forecast_rows(nc_path, k0, t0)
    for a, b in zip(rows, rows[1:], strict=False):
        end = a[1] + timedelta(hours=a[5])
        assert seconds(end, b[1]) <= 1, (a[8], b[8])
    k_rec = index_of(hand, "LDEO_heavy_shallow_recovery")
    rec = next(r for r in rows if r[0] == k_rec)
    assert rec[5] * 60 == pytest.approx(120.0 - 30.0, abs=0.5)


def test_buffer_survives_into_forecast(tmp_path):
    """Leg2 buffer: anchored on NIWA_WBAT at T, port arrival at T + 120 + 360 + 24.95."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k = index_of(hand, "NIWA_WBAT")
    assert hand[k + 1].kind == "buffer"
    t0 = datetime(2026, 3, 12, 6, 0)
    fc = forecast(nc_path, k, t0)
    port = next(p for p in cfg["ports"] if p["name"] == "port_jang_bogo")
    nm = gc_nm((-74.6901, 164.2419), (port["latitude"], port["longitude"]))
    assert nm == pytest.approx(4.16, abs=0.01)
    assert seconds(fc[k + 1], t0 + timedelta(minutes=120)) <= T_TOL_S
    assert seconds(fc[k + 3], t0 + timedelta(minutes=120 + 360 + nm * 6)) <= T_TOL_S


def test_netcdf_round_trip_durations(tmp_path):
    """Reader records: start, end and duration_minutes as in the hand schedule."""
    cfg = with_delays({"NIWA_DITN": -60.0})
    hand = hand_schedule(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = read_schedule(netcdf_for(tmp_path, cfg, "rt"))
        records = netcdf_to_activity_records(ds)
        ds.close()
    assert len(records) == len(hand)
    for rec, h in zip(records, hand, strict=True):
        assert rec.label == h.name
        assert seconds(rec.start_time, h.start) <= T_TOL_S
        assert seconds(rec.end_time, h.end) <= T_TOL_S
        assert rec.duration_minutes == pytest.approx(h.minutes, abs=0.01)


def test_netcdf_round_trip_keeps_delay_value(tmp_path):
    """NIWA_DITN delay_start -60 is read back from the NetCDF."""
    cfg = with_delays({"NIWA_DITN": -60.0})
    hand = hand_schedule(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = read_schedule(netcdf_for(tmp_path, cfg, "rt"))
        records = netcdf_to_activity_records(ds)
        ds.close()
    k = index_of(hand, "NIWA_DITN")
    assert records[k].delay_start_minutes == -60.0
    assert records[k - 1].delay_start_minutes is None  # the transit into it
    with xr.open_dataset(netcdf_for(tmp_path, cfg, "rt2")) as ds:
        assert ds.delay_start.attrs["units"] == "minute"


def test_netcdf_without_delay_variable_still_reads(tmp_path):
    """A schedule written before delay_start was stored reads and forecasts the same."""
    cfg = with_delays({"NIWA_DITN": -60.0})
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "new")
    old_path = tmp_path / "old_schedule.nc"
    with xr.open_dataset(nc_path) as ds:
        ds.drop_vars("delay_start").load().to_netcdf(old_path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = read_schedule(old_path)
        records = netcdf_to_activity_records(ds)
        ds.close()
    assert records[index_of(hand, "NIWA_DITN")].delay_start_minutes is None
    t0 = datetime(2026, 3, 10, 6, 0)
    k = index_of(hand, "Transit to NIWA_DITN") - 1
    assert forecast_rows(old_path, k, t0) == forecast_rows(nc_path, k, t0)


# =============================================================================
# Output formatting on the at-sea path
# =============================================================================


def test_tex_rounding_past_midnight(tmp_path):
    """NISS anchored at 23:56 on 09.03.2026 rounds to 00:00 on 10.03.2026."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    out = tmp_path / "plan.tex"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = cruiseplan.forecast(
            nc_path,
            format="tex",
            start_index=index_of(hand, "NISS"),
            start_time="2026-03-09T23:56:00",
            duration_hours=6,
            output_path=out,
        )
    assert result.success
    lines = out.read_text().splitlines()
    row = next(i for i, line in enumerate(lines) if "& NISS &" in line)
    header = next(line for line in reversed(lines[:row]) if "textbf{" in line)
    assert lines[row].startswith("00:00")
    assert "10.03.2026" in header


def run_cli(monkeypatch, args: list[str]) -> int:
    """Run the cruiseplan CLI; return the exit code (0 when it returns)."""
    monkeypatch.setattr(sys, "argv", ["cruiseplan", *args])
    try:
        cli_main.main()
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def test_cli_current_position_southern_equals_form(tmp_path, monkeypatch, capsys):
    """--current-position=-74.62,164.30 works and prints the ship position first."""
    nc_path = netcdf_for(tmp_path, load("pycnmix"), "pycnmix")
    code = run_cli(
        monkeypatch,
        [
            "forecast",
            str(nc_path),
            "--start-index",
            "12",
            "--start-time",
            "2026-03-09 08:00",
            "--duration",
            "6",
            "--format",
            "waypoints",
            "--current-position=-74.62,164.30",
        ],
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "1\t74 37.20 S\t164 18.00 E\tMerian" in out


def test_cli_current_position_southern_space_form(tmp_path, monkeypatch):
    """--current-position -74.62,164.30 (space form) is accepted."""
    nc_path = netcdf_for(tmp_path, load("pycnmix"), "pycnmix")
    code = run_cli(
        monkeypatch,
        [
            "forecast",
            str(nc_path),
            "--start-index",
            "12",
            "--start-time",
            "2026-03-09 08:00",
            "--format",
            "waypoints",
            "--current-position",
            "-74.62,164.30",
        ],
    )
    assert code == 0


@pytest.mark.parametrize(
    "value",
    [["-74.62", "164.30"], ["-74.62,", "164.30"], ["-74.62, 164.30"]],
)
def test_cli_current_position_other_forms(tmp_path, monkeypatch, capsys, value):
    """Two values, a comma then a space, or one quoted value all parse."""
    nc_path = netcdf_for(tmp_path, load("pycnmix"), "pycnmix")
    code = run_cli(
        monkeypatch,
        [
            "forecast",
            str(nc_path),
            "--start-index",
            "12",
            "--start-time",
            "2026-03-09 08:00",
            "--format",
            "waypoints",
            "--current-position",
            *value,
        ],
    )
    assert code == 0
    assert "1\t74 37.20 S\t164 18.00 E\tMerian" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["65.0", "-30.0"], "65 00.00 N\t030 00.00 W"),
        (["65.0", "30.0"], "65 00.00 N\t030 00.00 E"),
        (["65.0,", "-30.0"], "65 00.00 N\t030 00.00 W"),
        (["65.0", ",30.0"], "65 00.00 N\t030 00.00 E"),
        (["65.0, -30.0"], "65 00.00 N\t030 00.00 W"),
        (["65.0,-30.0"], "65 00.00 N\t030 00.00 W"),
        (["-65.0", "-30.0"], "65 00.00 S\t030 00.00 W"),
    ],
)
def test_cli_current_position_any_sign(tmp_path, monkeypatch, capsys, value, expected):
    """Two values work for any sign, and the option after them is still read."""
    nc_path = netcdf_for(tmp_path, load("pycnmix"), "pycnmix")
    code = run_cli(
        monkeypatch,
        [
            "forecast",
            str(nc_path),
            "--start-index",
            "12",
            "--current-position",
            *value,
            "--start-time",
            "2026-03-09 08:00",
            "--duration",
            "2000",
            "--format",
            "waypoints",
        ],
    )
    assert code == 0
    assert f"1\t{expected}\tMerian" in capsys.readouterr().out


def test_cli_current_position_does_not_take_the_next_option():
    """A single value followed by an option is not joined with it."""
    from cruiseplan.cli.forecast import join_position_argv

    argv = ["--current-position", "65.0,-30.0", "--duration", "6"]
    assert join_position_argv(argv) == argv
    argv = ["--current-position", "65.0", "--duration", "6"]
    assert join_position_argv(argv) == argv


def test_cli_current_position_moves_tex_times(tmp_path, monkeypatch):
    """Her generate_stationplan.sh call: --current-position now moves the TeX times."""
    nc_path = netcdf_for(tmp_path, load("pycnmix"), "pycnmix")
    base = [
        "forecast",
        str(nc_path),
        "--start-index",
        "12",
        "--start-time",
        "2026-03-09 08:00",
        "--duration",
        "6",
        "--format",
        "tex",
        "--output-dir",
        str(tmp_path),
    ]
    assert run_cli(monkeypatch, [*base, "--output", "a.tex"]) == 0
    assert (
        run_cli(
            monkeypatch,
            [*base, "--current-position", "-74.98,163.48", "--output", "b.tex"],
        )
        == 0
    )

    def niss_row(name: str) -> str:
        text = (tmp_path / name).read_text()
        return next(line for line in text.splitlines() if "& NISS &" in line)

    assert niss_row("a.tex").startswith("08:00")
    assert niss_row("b.tex").startswith("09:00")


@pytest.mark.parametrize(
    ("given", "rounded"),
    [
        (datetime(2026, 3, 9, 23, 56), datetime(2026, 3, 10, 0, 0)),
        (datetime(2026, 3, 9, 23, 54, 59), datetime(2026, 3, 9, 23, 50)),
        (datetime(2026, 12, 31, 23, 58), datetime(2027, 1, 1, 0, 0)),
        (datetime(2026, 3, 9, 8, 3), datetime(2026, 3, 9, 8, 0)),
        # halves round up, on the full time (MATLAB round in letsgo.m)
        (datetime(2026, 3, 9, 12, 5), datetime(2026, 3, 9, 12, 10)),
        (datetime(2026, 3, 9, 12, 15), datetime(2026, 3, 9, 12, 20)),
        (datetime(2026, 3, 9, 12, 25), datetime(2026, 3, 9, 12, 30)),
        (datetime(2026, 3, 9, 12, 5, 30), datetime(2026, 3, 9, 12, 10)),
        (datetime(2026, 3, 9, 12, 15, 30), datetime(2026, 3, 9, 12, 20)),
        (datetime(2026, 3, 9, 12, 5, 40), datetime(2026, 3, 9, 12, 10)),
        (datetime(2026, 3, 9, 12, 4, 59), datetime(2026, 3, 9, 12, 0)),
        (datetime(2026, 3, 9, 23, 55), datetime(2026, 3, 10, 0, 0)),
    ],
)
def test_round_to_ten_minutes_carries_the_day(given, rounded):
    """Waypoints without --start-time and TeX times round with the date carried."""
    assert round_to_minutes(given, 10) == rounded


# =============================================================================
# Forecast window, short current-position transit, UTC start times
# =============================================================================


def test_window_without_an_operation_is_an_error(tmp_path, monkeypatch, capsys):
    """pycnmix: 1 h from 'Transit to SouthCapeAdair' (1709 nm) holds no operation."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k = index_of(hand, "Transit to SouthCapeAdair")
    assert hand[k].nm == pytest.approx(1709.19, abs=0.01)
    with pytest.raises(ValueError, match="No operation starts within 1 h"):
        forecast_rows(nc_path, k, datetime(2026, 2, 24, 12, 0), 1)
    for fmt in ("tex", "text", "waypoints"):
        code = run_cli(
            monkeypatch,
            [
                "forecast",
                str(nc_path),
                "--start-index",
                str(k),
                "--start-time",
                "2026-02-24T12:00:00",
                "--duration",
                "1",
                "--format",
                fmt,
                "-o",
                str(tmp_path / fmt),
                "--output",
                f"plan.{fmt}",
            ],
        )
        assert code != 0, fmt
        assert "No operation starts within 1 h" in capsys.readouterr().err, fmt
        assert not (tmp_path / fmt / f"plan.{fmt}").exists(), fmt


@pytest.mark.parametrize(
    ("offset_nm", "inserted"), [(0.0, False), (0.04, False), (0.06, True)]
)
def test_short_current_position_transit_is_skipped(tmp_path, offset_nm, inserted):
    """A ship within 0.05 nm of NISS gets no extra transit; at 0.06 nm it does."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_op = index_of(hand, "NISS")
    niss = (-75.14, 163.42)
    # due north: 1 nm of latitude = 1.852 / 6371 rad
    here = (niss[0] + offset_nm * 1.852 / 6371.0 * 180 / 3.141592653589793, niss[1])
    assert gc_nm(here, niss) == pytest.approx(offset_nm, abs=1e-6)
    t0 = datetime(2026, 3, 9, 8, 0)
    rows = forecast_rows(nc_path, k_op, t0, 6, position=here)
    assert (rows[0][0] == -1) is inserted
    niss_start = next(r[1] for r in rows if r[0] == k_op)
    expected = t0 + timedelta(minutes=offset_nm * 6 if inserted else 0)
    assert seconds(niss_start, expected) <= 1


def test_start_time_with_a_zone_is_converted_to_utc(tmp_path):
    """10:00+02:00 is 08:00 UTC; times are whole seconds, without a pandas warning."""
    cfg = load("pycnmix")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "pycnmix")
    k_op = index_of(hand, "NISS")
    schedule = read_schedule(nc_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        zoned = generate_forecast(schedule, k_op, "2026-03-09T10:00:00+02:00", 24)
        naive = generate_forecast(schedule, k_op, "2026-03-09T08:00:00", 24)
    schedule.close()
    assert [r[1] for r in zoned] == [r[1] for r in naive]
    assert zoned[0][1] == datetime(2026, 3, 9, 8, 0)
    assert all(r[1].microsecond == 0 for r in naive)


@pytest.mark.parametrize(
    ("label", "knots"),
    [("NISS", 5.0), ("SouthCapeAdair", 15.0)],
)
def test_current_position_transit_uses_the_leg_speed(tmp_path, label, knots):
    """Leg2 runs at 5 kt, Leg3 at 15 kt: the inserted transit uses that leg's speed."""
    cfg = load("pycnmix_leg_speeds")
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "speeds")
    nth = 1 if label == "SouthCapeAdair" else 0  # SouthCapeAdair in Leg3
    k = index_of(hand, label, nth)
    leg = hand[k].leg
    assert leg == ("Leg2" if knots == 5.0 else "Leg3")
    here = (hand[k].entry[0] + 0.1, hand[k].entry[1])  # 0.1 deg north
    nm = gc_nm(here, hand[k].entry)
    assert nm == pytest.approx(6.0 * 1.0, abs=0.01)  # 0.1 deg = 6.00 nm
    t0 = datetime(2026, 3, 9, 8, 0)
    rows = forecast_rows(nc_path, k, t0, 48, position=here)
    assert rows[0][0] == -1
    assert rows[0][5] * 60 == pytest.approx(nm / knots * 60, abs=0.1)
    expected = hand_forecast(hand, k, t0, position=here, knots=knots)
    assert [row[0] for row in rows] == [r.index for r in expected[: len(rows)]]
    for row, r in zip(rows, expected[: len(rows)], strict=True):
        assert seconds(row[1], r.start) <= T_TOL_S


def test_leg_speeds_in_the_schedule(tmp_path):
    """Transit records carry 10, 5 and 15 kt by leg; times match the hand schedule."""
    cfg = load("pycnmix_leg_speeds")
    hand = hand_schedule(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        path = tmp_path / "speeds.yaml"
        path.write_text(yaml.safe_dump(cfg, sort_keys=False))
        tl = cruiseplan.schedule(config_path=path, format=None).timeline
    speeds = {
        leg: {
            r.vessel_speed_kt for r in tl if r.kind == "transit" and r.leg_name == leg
        }
        for leg in ("Leg1", "Leg2", "Leg3")
    }
    assert speeds == {"Leg1": {10.0}, "Leg2": {5.0}, "Leg3": {15.0}}
    for rec, h in zip(tl, hand, strict=True):
        assert rec.label == h.name
        assert seconds(rec.start_time, h.start) <= T_TOL_S
        assert rec.duration_minutes == pytest.approx(h.minutes, abs=0.5)


def test_forecast_uses_transit_minutes(tmp_path):
    """Anchored on the Leg2 Jang Bogo row at T: NISS at T + 150 min, not T + 201.65."""
    cfg = load("pycnmix")
    for p in cfg["points"]:
        if p["name"] == "NISS":
            p["transit_minutes"] = 150.0
    hand = hand_schedule(cfg)
    nc_path = netcdf_for(tmp_path, cfg, "tm")
    k0 = index_of(hand, "Jangbogo Station", 1)
    k_op = index_of(hand, "NISS")
    t0 = datetime(2026, 3, 9, 8, 0)
    fc = forecast(nc_path, k0, t0, 12)
    assert seconds(fc[k_op], t0 + timedelta(minutes=150)) <= T_TOL_S
    for r in hand_forecast(hand, k0, t0):
        if r.index in fc:
            assert seconds(fc[r.index], r.start) <= T_TOL_S
    # the current-position transit still uses the leg's 10 kt
    here = (-75.04, 163.42)  # 6.00 nm north of NISS
    rows = forecast_rows(nc_path, k_op, t0, 6, position=here)
    assert rows[0][5] * 60 == pytest.approx(gc_nm(here, (-75.14, 163.42)) * 6, abs=0.1)
