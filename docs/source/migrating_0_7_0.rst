.. _migrating-0-7-0:

=========================
Upgrading from 0.6 to 0.7
=========================

0.7.0 gives the verbs the same shape as the command line: the file they work
on comes first, named ``config_path`` (a path ends in ``_path``, a folder in
``_dir``), and every option is given by keyword. It also gives every error
about your input one base class,
:class:`cruiseplan.CruisePlanError`, and moves the error classes to
:mod:`cruiseplan.exceptions`. The old names still work: they warn and are
removed in 0.8.0.

Verb arguments (removed in 0.8.0)
---------------------------------

The old keyword still works and warns; giving it with the new one is an error.
Options given by position (``cruiseplan.schedule("cruise.yaml", "out")``) also
still work, with a warning; give them by keyword
(``cruiseplan.schedule("cruise.yaml", output_dir="out")``).

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Old keyword
     - New keyword
   * - ``config_file=``
     - ``config_path=``

Errors (removed in 0.8.0)
-------------------------

``except cruiseplan.CruisePlanError`` catches every error about the
configuration, files or bathymetry. :class:`~cruiseplan.exceptions.ConfigError`
and :class:`~cruiseplan.exceptions.UnresolvedReferenceError` are also
``ValueError``, so code that catches ``ValueError`` still catches them.

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Old name
     - New name
   * - ``cruiseplan.ValidationError``
     - ``cruiseplan.ConfigError``
   * - ``cruiseplan.config.exceptions.ValidationError``
     - ``cruiseplan.exceptions.ConfigError``
   * - ``cruiseplan.config.exceptions.FileError``
     - ``cruiseplan.exceptions.FileError``
   * - ``cruiseplan.config.exceptions.BathymetryError``
     - ``cruiseplan.exceptions.BathymetryError``
   * - ``cruiseplan.runtime.organizational.ReferenceError``
     - ``cruiseplan.exceptions.UnresolvedReferenceError``

Command-line errors
-------------------

Every command reports an error the same way: one line on standard error,
starting ``ERROR:``, and exit status 1. An error that is not about your input
(a bug) also names its exception type; ``--verbose`` prints its traceback.
