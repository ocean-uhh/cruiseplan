"""Former home of the error classes; they live in :mod:`cruiseplan.exceptions`."""

from cruiseplan import _deprecated
from cruiseplan import exceptions as _exceptions


def __getattr__(name: str) -> object:
    """Resolve the moved error classes with a warning."""
    return _deprecated.module_getattr(
        __name__,
        name,
        {
            "ValidationError": _exceptions.ConfigError,
            "FileError": _exceptions.FileError,
            "BathymetryError": _exceptions.BathymetryError,
        },
    )
