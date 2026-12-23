"""
A leg's ``first_activity`` and ``last_activity`` should name a defined activity.

Built on the two-leg fixture ``tests/fixtures/tc2_two_legs.yaml``: each case
changes one reference. An undefined anchor is a warning until
``UNDEFINED_ANCHOR_ERROR_IN``; a point, an inline activity or a port is defined.
"""

import warnings
from pathlib import Path

import pytest

from cruiseplan import validate
from cruiseplan.runtime.cruise import UNDEFINED_ANCHOR_ERROR_IN, CruiseInstance

TC2 = Path(__file__).parent.parent / "fixtures" / "tc2_two_legs.yaml"


def _write_case(tmp_path: Path, old: str, new: str) -> Path:
    """Write the fixture with its first ``old`` replaced by ``new``."""
    text = TC2.read_text()
    assert old in text
    path = tmp_path / "case.yaml"
    path.write_text(text.replace(old, new, 1))
    return path


def _anchor_warnings(path: Path) -> list[str]:
    """Load ``path`` and return the anchor warnings raised."""
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        CruiseInstance(path)
    return [str(w.message) for w in record if "_activity '" in str(w.message)]


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("first_activity: STN_001", "first_activity: STN_009", "first_activity"),
        ("last_activity: STN_001", "last_activity: STN_009", "last_activity"),
    ],
)
def test_undefined_leg_anchor_warns(tmp_path, old, new, field):
    """Loading warns, naming the leg, the field, the name and the error release."""
    messages = _anchor_warnings(_write_case(tmp_path, old, new))
    assert len(messages) == 1
    assert all(s in messages[0] for s in ("Leg_Atlantic", field, "STN_009"))
    assert UNDEFINED_ANCHOR_ERROR_IN in messages[0]


def test_validate_counts_undefined_leg_anchor(tmp_path):
    """``validate`` passes but lists the undefined anchor among its warnings."""
    path = _write_case(tmp_path, "first_activity: STN_001", "first_activity: STN_009")
    result = validate(config_path=path)
    assert result.success
    assert any("STN_009" in warning for warning in result.warnings)


@pytest.mark.parametrize("port", ["port_halifax", "PORT_HALIFAX"])
def test_port_anchor_does_not_warn(tmp_path, port):
    """A port from the global registry, in any case, is a defined anchor."""
    path = _write_case(tmp_path, "first_activity: STN_001", f"first_activity: {port}")
    assert _anchor_warnings(path) == []


def test_defined_leg_anchors_do_not_warn():
    """The unchanged fixture, whose anchors are all points, loads without a warning."""
    assert _anchor_warnings(TC2) == []
