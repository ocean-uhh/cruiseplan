"""
Operations wait for their day or night window, and every such wait is a row.

The mooring sequence fixture (tests/fixtures/mooring_sequence_greenland.yaml,
derived from the COLDSNAP 2028 plan) has 47 mooring recoveries and
deployments, one CTD station and three survey areas, scheduled back to back
from St. John's. Without windows most moorings fall at night. With
``time_windows: {mooring: day}`` and a 06:00-18:00 day, every mooring starts
and ends inside the window, and each one that had to wait has a "Waiting
before" row with the window as its comment.
"""

import logging
import warnings
from datetime import datetime
from pathlib import Path

import pytest
import yaml

import cruiseplan
from cruiseplan.timeline.duration import window_wait_minutes
from cruiseplan.timeline.scheduler import timeline_minutes

FIXTURES = Path(__file__).parents[1] / "fixtures"
FIXTURE = FIXTURES / "mooring_sequence_greenland.yaml"
WINDOW_COMMENT = "day window 06:00-18:00"


def _timeline(tmp_path, edit=None, fixture=FIXTURE):
    cfg = yaml.safe_load(fixture.read_text())
    if edit is not None:
        edit(cfg)
    path = tmp_path / "moorings.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return cruiseplan.schedule(config_file=path, format=None).timeline


def _day_moorings(cfg):
    cfg["day_start_hour"] = 6
    cfg["day_end_hour"] = 18
    cfg["time_windows"] = {"mooring": "day"}


def _in_day(record, start=6, end=18):
    s, e = record.start_time, record.end_time
    return (
        s.date() == e.date()
        and s.hour >= start
        and e <= e.replace(hour=end, minute=0, second=0, microsecond=0)
    )


def _window_waits(timeline):
    return [r for r in timeline if r.kind == "wait" and r.comment == WINDOW_COMMENT]


def test_without_windows_moorings_run_at_night(tmp_path):
    """The plain schedule has moorings outside 06:00-18:00 and no window waits."""
    tl = _timeline(tmp_path)
    moorings = [r for r in tl if r.kind == "mooring"]
    assert len(moorings) == 47
    assert any(not _in_day(r) for r in moorings)
    assert not [r for r in tl if r.kind == "wait" and "window" in (r.comment or "")]


def test_moorings_fit_the_day_window(tmp_path):
    """With {mooring: day} every mooring runs between 06:00 and 18:00."""
    tl = _timeline(tmp_path, _day_moorings)
    moorings = [r for r in tl if r.kind == "mooring"]
    assert len(moorings) == 47
    assert all(_in_day(r) for r in moorings)


def test_each_window_wait_is_a_row_before_its_mooring(tmp_path):
    """A window wait ends when its mooring starts, at 06:00, at the mooring."""
    tl = _timeline(tmp_path, _day_moorings)
    waits = _window_waits(tl)
    assert waits
    for wait in waits:
        nxt = tl[tl.index(wait) + 1]
        assert nxt.kind == "mooring"
        assert wait.label == f"Waiting before {nxt.label}"
        assert wait.end_time == nxt.start_time
        assert nxt.start_time.hour == 6 and nxt.start_time.minute == 0
        assert (wait.entry_lat, wait.entry_lon) == (nxt.entry_lat, nxt.entry_lon)


def test_window_waits_add_to_the_elapsed_time(tmp_path):
    """The schedule is longer by exactly the window waits; records stay contiguous."""
    plain = _timeline(tmp_path)
    windowed = _timeline(tmp_path, _day_moorings)
    added = sum(r.duration_minutes for r in _window_waits(windowed))
    assert timeline_minutes(windowed) == pytest.approx(timeline_minutes(plain) + added)
    for a, b in zip(windowed, windowed[1:], strict=False):
        assert a.end_time == b.start_time


def test_own_time_window_overrides_the_cruise_setting(tmp_path):
    """A mooring with time_window: any is left where it falls."""
    windowed = _timeline(tmp_path, _day_moorings)
    first = _window_waits(windowed)[0]
    label = first.label.removeprefix("Waiting before ")

    def edit(cfg):
        _day_moorings(cfg)
        for point in cfg["points"]:
            if point["name"] == label:
                point["time_window"] = "any"

    tl = _timeline(tmp_path, edit)
    assert f"Waiting before {label}" not in [w.label for w in _window_waits(tl)]


def test_operation_type_keys_are_case_insensitive(tmp_path):
    """{Mooring: day} works like {mooring: day}."""

    def edit(cfg):
        _day_moorings(cfg)
        cfg["time_windows"] = {"Mooring": "day"}

    tl = _timeline(tmp_path, edit)
    assert all(_in_day(r) for r in tl if r.kind == "mooring")


@pytest.mark.parametrize(
    ("arrival", "minutes", "window", "expected"),
    [
        # K7 recovery (240 min) arriving at 04:30 waits until 06:00
        (datetime(2028, 6, 3, 4, 30), 240, "day", 90),
        # arriving at 15:00 it would end at 19:00: wait until 06:00 next day
        (datetime(2028, 6, 3, 15, 0), 240, "day", 15 * 60),
        # arriving at 13:00 it ends at 17:00: no wait
        (datetime(2028, 6, 3, 13, 0), 240, "day", 0),
        # ending exactly at 18:00 fits
        (datetime(2028, 6, 3, 14, 0), 240, "day", 0),
        # longer than the day window: start at 06:00 and run over
        (datetime(2028, 6, 3, 6, 0), 800, "day", 0),
        # ...or at once when ready inside the window (no wait for the next day)
        (datetime(2028, 6, 3, 7, 0), 800, "day", 0),
        # ...ready before the window opens: wait for 06:00
        (datetime(2028, 6, 3, 4, 0), 800, "day", 120),
        # ...ready after the window closes: wait for 06:00 next day
        (datetime(2028, 6, 3, 19, 0), 800, "day", 11 * 60),
        # a night operation arriving at 10:00 waits for 18:00
        (datetime(2028, 6, 3, 10, 0), 120, "night", 8 * 60),
        (datetime(2028, 6, 3, 22, 0), 120, "night", 0),
        (datetime(2028, 6, 3, 2, 0), 240, "any", 0),
        (datetime(2028, 6, 3, 2, 0), 240, None, 0),
    ],
)
def test_window_wait_minutes(arrival, minutes, window, expected):
    assert window_wait_minutes(arrival, minutes, window, 6, 18) == pytest.approx(
        expected
    )


def test_operation_longer_than_the_day_window_runs_over(tmp_path, caplog):
    """A mooring longer than 12 h starts when the window is open, with a warning."""

    points = yaml.safe_load(FIXTURE.read_text())["points"]
    index = next(i for i, p in enumerate(points) if p["operation_type"] == "mooring")
    name = points[index]["name"]

    def edit(cfg):
        _day_moorings(cfg)
        cfg["points"][index]["duration_minutes"] = 800

    with caplog.at_level(logging.WARNING, logger="cruiseplan"):
        timeline = _timeline(tmp_path, edit)
    record = next(r for r in timeline if r.label == name)
    assert 6 <= record.start_time.hour < 18
    assert record.duration_minutes == pytest.approx(800)
    assert f"{name} takes 800 min, longer than the day window" in caplog.text


def test_unknown_operation_type_in_time_windows_warns(tmp_path, caplog):
    """A time_windows key that matches no operation type warns and changes nothing."""

    def edit(cfg):
        _day_moorings(cfg)
        cfg["time_windows"] = {"moooring": "day"}

    with caplog.at_level(logging.WARNING, logger="cruiseplan"):
        timeline = _timeline(tmp_path, edit)
    assert "no operation has operation_type 'moooring'" in caplog.text
    assert not [
        r for r in timeline if r.kind == "wait" and "window" in (r.comment or "")
    ]


def test_night_wait_comment_names_the_hours_outside_the_day(tmp_path):
    """A night wait says when the operation may not run, not the day hours alone."""

    def edit(cfg):
        _day_moorings(cfg)
        cfg["time_windows"] = {"mooring": "night"}

    timeline = _timeline(tmp_path, edit)
    comments = {r.comment for r in timeline if r.kind == "wait" and r.comment}
    assert "night window (outside 06:00-18:00)" in comments


def test_day_window_must_not_run_past_midnight(tmp_path):
    """day_end_hour before day_start_hour is an error, not an empty window."""

    def edit(cfg):
        cfg["day_start_hour"] = 20
        cfg["day_end_hour"] = 6
        cfg["time_windows"] = {"mooring": "night"}

    with pytest.raises(ValueError, match="day window that runs past midnight"):
        _timeline(tmp_path, edit)


def test_expanded_section_keeps_its_time_window(tmp_path):
    """Stations expanded from a section line keep the line's time_window."""
    cfg = yaml.safe_load((FIXTURES / "tc5_sections.yaml").read_text())
    cfg["lines"][0]["time_window"] = "night"
    cfg["lines"][0]["duration_minutes"] = 120
    cfg["day_start_hour"] = 6
    cfg["day_end_hour"] = 18
    path = tmp_path / "sections.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cruiseplan.enrich(config_file=path, output_dir=tmp_path, add_depths=False)
        enriched = next(tmp_path.glob("*_enriched.yaml"))
        timeline = cruiseplan.schedule(config_file=enriched, format=None).timeline
    stations = [r for r in timeline if r.kind == "station"]
    assert len(stations) > 1
    assert all(not 6 <= r.start_time.hour < 18 for r in stations)
