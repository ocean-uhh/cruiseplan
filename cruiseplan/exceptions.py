"""Errors raised for problems with the user's input; the CLI prints each on one line."""


class CruisePlanError(Exception):
    """Base class for every error about the user's configuration, files or data."""


class ConfigError(CruisePlanError, ValueError):
    """The cruise configuration is invalid."""


class UnresolvedReferenceError(ConfigError):
    """A leg, cluster or section names a point, line, area or port that is not defined."""


class FileError(CruisePlanError):
    """A file cannot be read or written."""


class YAMLIOError(FileError):
    """A YAML file cannot be read, parsed or written."""


class BathymetryError(CruisePlanError):
    """Bathymetry data is missing or cannot be read."""
