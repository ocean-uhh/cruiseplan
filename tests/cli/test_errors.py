"""The one CLI error handler: an error is one line on stderr and exit status 1."""

import sys
from pathlib import Path

import pytest
import yaml

import cruiseplan
from cruiseplan.cli._common import handle_errors
from cruiseplan.cli.main import main

FIXTURES = Path(__file__).parents[1] / "fixtures"


def _main(monkeypatch, *argv: str) -> int:
    """Run the CLI with *argv* and return its exit status."""
    monkeypatch.setattr(sys, "argv", ["cruiseplan", *argv])
    with pytest.raises(SystemExit) as exc:
        main()
    return exc.value.code


def _error_lines(captured) -> list[str]:
    return [line for line in captured.err.splitlines() if line.startswith("ERROR: ")]


def test_missing_config_file(tmp_path, monkeypatch, capsys):
    """A configuration that does not exist is one error line, exit 1."""
    status = _main(
        monkeypatch, "schedule", str(tmp_path / "nope.yaml"), "-o", str(tmp_path)
    )
    assert status == 1
    assert len(_error_lines(capsys.readouterr())) == 1


def test_invalid_yaml_is_a_cruiseplan_error(tmp_path, monkeypatch, capsys):
    """A YAML syntax error is reported by its message, without a traceback line of its own."""
    bad = tmp_path / "bad.yaml"
    bad.write_text("cruise_name: x\n  bad: [\n")
    status = _main(monkeypatch, "schedule", str(bad), "-o", str(tmp_path))
    captured = capsys.readouterr()
    errors = _error_lines(captured)
    assert status == 1
    assert len(errors) == 1
    assert errors[0].startswith("ERROR: Invalid YAML syntax in ")
    assert "Traceback" not in captured.err
    assert issubclass(cruiseplan.exceptions.YAMLIOError, cruiseplan.CruisePlanError)


@pytest.mark.parametrize("command", ["schedule", "process", "run"])
def test_config_error_is_one_line_without_a_traceback(
    command, tmp_path, monkeypatch, capsys
):
    """A configuration error raised inside the API reaches stderr once, with no traceback."""
    cfg = yaml.safe_load((FIXTURES / "tc1_single.yaml").read_text())
    leg = cfg["legs"][0]
    leg["activities"] = ["NOT_DEFINED"]
    leg["first_activity"] = leg["last_activity"] = "NOT_DEFINED"
    path = tmp_path / "ref.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    status = _main(monkeypatch, command, str(path), "-o", str(tmp_path))
    captured = capsys.readouterr()
    assert status == 1
    assert len(_error_lines(captured)) == 1
    assert "Traceback" not in captured.err


def test_undefined_activity_is_an_unresolved_reference(tmp_path, monkeypatch, capsys):
    """A leg naming an undefined point fails with UnresolvedReferenceError's message."""
    cfg = yaml.safe_load((FIXTURES / "tc1_single.yaml").read_text())
    cfg["legs"][0]["activities"] = ["NOT_DEFINED"]
    cfg["legs"][0]["first_activity"] = "NOT_DEFINED"
    cfg["legs"][0]["last_activity"] = "NOT_DEFINED"
    path = tmp_path / "ref.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    with pytest.raises(cruiseplan.UnresolvedReferenceError) as exc:
        cruiseplan.schedule(config_path=path, format=None)
    assert "NOT_DEFINED" in str(exc.value)
    assert isinstance(exc.value, cruiseplan.ConfigError)
    assert isinstance(exc.value, ValueError)

    status = _main(monkeypatch, "schedule", str(path), "-o", str(tmp_path))
    assert status == 1
    assert "NOT_DEFINED" in _error_lines(capsys.readouterr())[-1]


@pytest.mark.parametrize(
    ("raised", "line"),
    [
        (cruiseplan.ConfigError("no legs"), "ERROR: no legs"),
        (cruiseplan.BathymetryError("no GEBCO file"), "ERROR: no GEBCO file"),
        (FileNotFoundError(2, "No such file", "x.nc"), "ERROR: file not found: x.nc"),
        (KeyboardInterrupt(), "Cancelled."),
        (
            RuntimeError("boom"),
            "ERROR: RuntimeError: boom (run with --verbose for the traceback)",
        ),
    ],
)
def test_handler_prints_one_line_and_exits_1(raised, line, capsys):
    """Each kind of error prints one line to stderr and exits with status 1."""
    with pytest.raises(SystemExit) as exc, handle_errors():
        raise raised
    captured = capsys.readouterr()
    assert exc.value.code == 1
    assert captured.err.strip() == line
    assert captured.out == ""


def test_verbose_prints_the_traceback_of_a_bug(capsys):
    """With --verbose an unexpected exception shows its traceback."""
    with pytest.raises(SystemExit), handle_errors(verbose=True):
        raise RuntimeError("boom")
    err = capsys.readouterr().err
    assert "Traceback" in err
    assert err.strip().endswith("ERROR: RuntimeError: boom")
