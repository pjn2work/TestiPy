# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

TestiPy is a Python (>=3.9) test selection/execution/reporting tool published to PyPI as `TestiPy`. It is a *runner* for user-written test suites, not a pytest plugin. Version lives in `testipy/__init__.py` (`__version__`); `setup.py` reads it and installs deps from `testipy/requirements.txt`.

## Commands

```bash
# Run from a clone without installing (tests folder must contain package subfolders)
python testipy/run.py -tf /path/to/tests -r echo

# Build wheel and install locally (cleans dist/build/egg-info before and after)
./install.sh            # install.bat on Windows

# Installed entry point
testipy -tf /path/to/tests -r web

# Lint (configured via pre-commit: ruff --fix, ruff-format, flake8 max-line-length=180)
pip install -e ".[dev]"
pre-commit run --all-files
```

There is no unit-test suite in this repo. Example/demo test suites live in a separate repo (github.com/pjn2work/testipy-tests). To exercise a change, run the tool against a suites folder with `--dryrun` (marks everything SKIPPED) or with real execution; `--debug-testipy` shows the selected test structure and stack traces from TestiPy internals, `--debugcode` stops on the first test exception. To run a single test, filter with `-ip <package>` / `-is <suite tag>` / `-it <test tag>`, or point `-sb` at a storyboard JSON.

Pre-commit blocks commits directly to `main`/`develop`. PyPI publishing happens via GitHub Actions on a published release.

## Architecture

Flow (`testipy/run.py`): `ArgsParser` → `ParseStartArguments` builds a `StartArguments` → `ExecutionLogger` → `Runner` (chdir to tests folder, read tests, build `ReportManager`) → `run_selected_tests` repeated `-repeat` times → `results.yaml` summary written to the results folder. Exit code is the number of FAIL tests, capped at 125 (the exact count is in `results.yaml`).

**Discovery (`engine/read_tests.py`)** — walks each subdirectory of the tests folder as a *package* (dotted by `separator_package`), imports every `.py` file, and collects classes prefixed `Suite` and methods prefixed `test_` (prefixes/trimming configured in `configs/default_config.py`). Metadata comes from docstring tags parsed in `read_tests_utils.py`: `@NAME @TAG @LEVEL @PRIO @FEATURES @TN @DEPENDS @ON_SUCCESS @ON_FAILURE` (see `configs/enums_data.py`). Tests tagged `SETUP`/`TEARDOWN` are auto-included; `@DEPENDS <prio>` pulls in other tests by prio. Results are sorted by package, suite `@PRIO`, test `@PRIO`, and given ids. A storyboard JSON (`-sb`) then re-selects/reorders and can override `ncycles`, `param`, and suite `__init__` kwargs.

**Two model layers (`models/`)**:
- `attr.py` — static structure from discovery: `PackageAttr` → `SuiteAttr` → `TestMethodAttr`.
- `package_manager.py` — runtime state: `PackageManager` → `PackageDetails` → `SuiteDetails` → `TestDetails`, each with a `StateCounter`. One `TestMethodAttr` can produce many `TestDetails` (ncycles, or a test method calling `rm.startTest` several times).

**Execution (`engine/execute_tests.py`)** — `Executer` instantiates each suite class per cycle, then calls each test method as `method(sd, rm, ncycles=..., param=...)`. Suites run sequentially or in a thread pool (`-st N`); hence the `@synchronized` decorators throughout `ReportManager`. After each call, any test the method left open is auto-closed (state derived from its test steps); if none was started, one is auto-created. `ExpectedError` (helpers/handle_assertions.py) counts as pass. `@ON_SUCCESS`/`@ON_FAILURE` skip tests based on the state of earlier tests in the same suite by prio. States: `PASS`, `SKIP`, `FAIL`, `FAIL_BUG`.

**Reporting (`reporter/`)** — `ReportManager` (extends `ReportBase` + `ReportManagerAddons`) is the object test code receives as `rm`. Every lifecycle call (`startPackage/startSuite/startTest`, `test_info`, `test_step`, `end_test`, `save_file`, ...) updates `ReportBase` state then fans out to every registered reporter, swallowing reporter exceptions unless `--debugcode`. `ReportManagerAddons` (in `report_interfaces.py`) adds browser management (selenium/playwright via `lib_modules/browser_manager`) and webhook HTTP listeners. `TestStep` is a context manager producing a pass/fail step.

Reporters are loaded **by filename**: `-r foo` loads `reporter/reporters/reporter_foo.py` and takes its class whose name starts with `Reporter`. Existing: `echo, excel, html, junit, log, portalio, slack, web`. To add one, copy `reporter_template.py` (implements `ReportInterface`, constructor `(rm, sa)`). The loader takes the *first* `Reporter*` class in the module's namespace, alphabetically, imports included: subclassing via `from ...reporter_template import ReporterTemplate` makes e.g. `-r webhook` silently load `ReporterTemplate` (T < W) and report nothing. Import the module instead (`from testipy.reporter.reporters import reporter_template`). A reporter whose constructor raises is also dropped with only a warning, so check the execution log for `Added reporter <name>` after a test run. Non-Python assets used by reporters (web templates, `reporter_portalio.yaml`, `execution_logger_config.yaml`) must also be listed in `MANIFEST.in` to ship in the package.
