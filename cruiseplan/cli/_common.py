"""What every subcommand shares: the one error handler."""

import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager

from cruiseplan.exceptions import CruisePlanError


@contextmanager
def handle_errors(verbose: bool = False) -> Iterator[None]:
    """
    Print an error on one line to stderr and exit 1.

    A problem with the user's input (:class:`CruisePlanError`, a missing file)
    prints its message. Any other exception is a bug: its message, and the
    traceback with ``--verbose``.

    Parameters
    ----------
    verbose : bool
        Print the traceback of an unexpected exception.
    """
    try:
        yield
    except CruisePlanError as e:
        _exit(f"ERROR: {e}")
    except FileNotFoundError as e:
        _exit(f"ERROR: file not found: {e.filename or e}")
    except KeyboardInterrupt:
        _exit("Cancelled.")
    except Exception as e:  # noqa: BLE001 - CLI top level: report any error and exit 1
        if verbose:
            traceback.print_exc()
            _exit(f"ERROR: {type(e).__name__}: {e}")
        _exit(f"ERROR: {type(e).__name__}: {e} (run with --verbose for the traceback)")


def _exit(message: str) -> None:
    """Print *message* to stderr and exit with status 1."""
    print(message, file=sys.stderr)
    sys.exit(1)
