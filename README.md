# Editable Origin Check

Fail a test job if an editable Python distribution was installed from a
different checkout. One shared virtual environment can keep pointing at
the main worktree while you run tests in a topic worktree. See
[corvidae issue 1359](https://github.com/schuyler/corvidae/issues/1359)
and [dismech issue 16165](https://github.com/monarch-initiative/dismech/issues/16165).

In a local Windows reproduction with two Git worktrees, pip 26.1.2 and
uv 0.13.9 each passed their dependency checks while an isolated Python
import returned the other worktree's value. `pip list --editable` can
show the location. This script checks it against explicit expectations
and returns a failure code for automation.

## Install and run

Download and extract the source ZIP from Releases. Copy
`editable_origin_check.py` anywhere. Use a trusted Python 3.9+ interpreter
outside the target environment. Only the optional version check needs
third-party packages.

Run from the checkout you intend to test. Supply one existing site-packages
directory, a distribution name as in project metadata and the existing
project directory you would pass to `pip install -e` (usually the directory
containing pyproject.toml). Relative paths use the current working directory.

```powershell
py -3.14 -I .\editable_origin_check.py .\.venv\Lib\site-packages --expect demo-origin .
if ($LASTEXITCODE -ne 0) { throw "Check editable installation" }
.\.venv\Scripts\python.exe -m pytest
```

For multiple packages, repeat the option. Adjust the Python version and
site path to your installation.

```sh
python3 -I editable_origin_check.py .venv/lib/python3.12/site-packages \
  --expect demo-origin . --expect demo-utils packages/utils --json
```

Example output when the second package is installed from another checkout

```json
[{"name": "demo-origin", "status": "match"}, {"name": "demo-utils", "status": "wrong-root"}]
```

| Exit | Meaning |
| --- | --- |
| 0 | Every requested check passed |
| 1 | One or more checks failed |
| 2 | Invalid arguments, missing expected directory or filesystem error |

A `missing` or `ambiguous` result means zero or multiple matching
dist-info names. `no-origin` means no direct_url.json. `not-editable`
includes archive installs. Malformed or unsupported records can report
`invalid-metadata` or `unsupported-subdirectory`. For `wrong-root`, check
the editable location locally. Prefer a separate environment per worktree.
In a dedicated environment reinstall the trusted project from its root
with that environment's `python -m pip install -e .` and rerun the check.
Reinstalling into a shared environment may break another worktree.

## Detect a stale editable version

After a version bump, imports can reflect the latest code while
`importlib.metadata.version()` still reports the old release.
[pip documents the need to reinstall after metadata changes](https://pip.pypa.io/en/latest/topics/local-project-installs/).
In a local test, changing 1.0 to 2.0 left both `pip check` and the root
check passing. The following check caught the difference.

Create a separate checker environment. Use its interpreter without
`-S` so it can load its own dependencies.

~~~powershell
py -3.11 -m venv .checker
.\.checker\Scripts\python.exe -m pip install "packaging>=24.2" "tomli>=2.2.1; python_version < '3.11'"
.\.checker\Scripts\python.exe -I editable_origin_check.py .venv\Lib\site-packages --expect demo-origin . --static-version --json
~~~

For each matching `--expect` root, after any requested path checks,
compare the static `[project]` version in pyproject.toml with the
installed METADATA Version using PEP 440 equality. For example, 1.0
and 1.0.0 match. A `version-mismatch` means you should verify the
checkout and reinstall in the target environment. No build backend runs.

* `dynamic-version` means this check cannot establish a match. Use a
  backend-specific check instead. `wrong-project` means the source name
  differs from the requested distribution.
* `no-pyproject` and `missing-metadata` identify absent files. Use regular
  UTF-8 files up to 1 MiB and 8 MiB respectively. Invalid fields and
  unsupported files can yield `invalid-metadata`.
* These findings exit 1. Missing checker dependencies and combining the
  flag with `--check-roots` exit 2. Other metadata such as scripts and
  dependencies is outside the comparison.

## Find editable installs left behind after moving a checkout

When a cache or worktree disappears, you may not know which installed
packages used it. See [Amplifier issue 299](https://github.com/microsoft/amplifier/issues/299).
From a separate trusted interpreter, scan a known site-packages directory.

~~~sh
python -I -S editable_origin_check.py .venv/lib/python3.12/site-packages --check-roots --json
~~~

This standalone mode checks the local directory recorded by each modern
editable install. It skips ordinary installs and entries without a direct
URL. No package names or expected paths are required. Example after moving
the source directory of an editable package:

~~~json
[{"name":"demo-moved","status":"missing-root"}]
~~~

Exit 0 means each detected editable root is present, including when
there are no detected editables. Exit 1 covers missing-root, not-directory,
inaccessible and invalid or unsupported metadata. Malformed distribution
names can appear as null. Exit 2 covers usage and directory listing errors.
In a Windows test, pip check passed after the move even though importing
the module failed. Restoring the directory fixed both the import and
the root check.

Use trusted local installations only. This mode asks the filesystem
about paths from metadata, which may follow links or mounted volumes.
It omits recorded URLs from results. A present directory could be empty
or belong to another checkout. Use --expect separately to verify the path,
or reinstall from the intended trusted source in an isolated environment.

## Check for missing packages after pulling new code

Some setuptools editable installations register an import finder instead
of adding a source directory to the search path. Its generated mapping can
become stale when a pull adds a top-level package. See
[Hermes issue 134413](https://github.com/NousResearch/hermes-agent/issues/134413).
In a local setuptools 84.2.1 test, both the root check and pip check passed
while the new package failed to import. Reinstalling refreshed the mapping.

For a project named demo-app with a new directory named reports containing
an __init__.py file, run the following from the project root.

~~~sh
python -I -S editable_origin_check.py .venv/lib/python3.12/site-packages \
  --expect demo-app . --finder-package demo-app reports reports
~~~

Supply the distribution, top-level import name and directory relative to
the expected checkout. Repeat for additional packages. Use existing regular
packages with `__init__.py`. An invalid expectation exits 2. Do not combine
with `--static-pth`, `--pth-encoding` or a `--source` for that distribution.

* `unmapped-package` means the generated MAPPING lacks a requested key.
  `wrong-mapping` means its path differs. Check package discovery settings,
  reinstall the trusted project in the target environment and retest.
* The check requires a single RECORD-listed setuptools finder and its
  standard import hook. Unexpected layouts give `unsupported-finder`.
  Missing files give `missing-finder`, absent RECORD gives `no-record`.
  Malformed mappings give `invalid-metadata`.
* The checker parses a literal string dictionary in the finder source
  (UTF-8, up to 256 KiB) without importing it. Only requested keys are
  compared. This does not simulate Python startup, detect later changes
  to the mapping or validate namespace packages, modules or custom hooks.

## Check static paths for editors

An editable install can work at runtime and still be invisible to a
static analyzer. See [setuptools issue 3518](https://github.com/pypa/setuptools/issues/3518).
Add this optional check if your project expects simple path entries.

```sh
python3 -I editable_origin_check.py .venv/lib/python3.12/site-packages \
  --expect demo-origin . --static-pth
```

After each origin matches, the checker reads the distribution's RECORD
CSV and looks for top-level, non-hidden .pth files. It requires at least
one directory line overall. Every path must be an existing directory
lexically inside the project root or the root itself. Relative entries
start at site-packages. Parent traversals are rejected. Import lines
produce `dynamic-pth` without executing code, even if static paths
are also present. Filesystem aliases are outside the check.
Use trusted local files only.

Missing records, absent declarations and deleted files produce
`no-record`, `no-pth` and `missing-pth` respectively. Other findings
include `empty-pth`, `outside-root` and `missing-directory`.

`hidden-pth` means a recorded .pth file has the Windows hidden attribute
or the macOS hidden flag. Python can skip it even when its name and
contents look correct. See [uv #16977](https://github.com/astral-sh/uv/issues/16977).
In a trusted environment, run the affected interpreter with
`python -v -c "import demo"` (replace `demo` with your module) and look
for `Skipping hidden .pth file`. Check sync settings and consider
recreating the environment outside a synced directory. The static
check flags any such file regardless of interpreter version or redundant
paths. It never changes attributes. Dot-prefixed names are ignored.

Use UTF-8 RECORD files up to 8 MiB and .pth files up to 64 KiB.
Malformed input can give `invalid-metadata`.

### Check a target interpreter's path encoding

If an editable project has a non-ASCII path, the installer and Python
may interpret the same bytes differently. See
[setuptools #3937](https://github.com/pypa/setuptools/issues/3937).
For example, to check a Windows environment that reads paths as GBK,
run this from the project root with a separate trusted interpreter.

```powershell
py -3.14 -I .\editable_origin_check.py .\.venv\Lib\site-packages --expect demo . --pth-encoding cp936
```

`--pth-encoding` enables static checking for **all** requested projects.
It changes only the .pth decoder. RECORD stays UTF-8. The default
`utf-8-sig` strips an optional UTF-8 BOM. Plain `utf-8` keeps it as
part of the first line. See `--help` for the supported code pages.
An undecodable file gives `invalid-metadata`. A mismatched decoder can
also produce a valid but incorrect path.

This tests one explicit interpretation without guessing the target
locale or simulating fallback decoders. In a Windows CP936 test,
Python 3.11.9 loaded a GBK path but missed the same path in UTF-8.
Python 3.14.6 loaded both. Check the target environment before
changing an installation.

In a Windows flat-layout fixture with setuptools 84.2.1, the default
editable hook allowed Python imports but Pyright 1.1.414 reported a
missing import. A static path from the same backend in compatibility
mode worked in both. Backend support varies. Check your editor's
environment and source search paths before changing packaging.
Dynamic hooks are valid for runtime use. This option checks a specific
path policy and cannot guarantee successful static analysis.

## Check the exact source layout

A checkout can match while an editable install exposes `widgets`
instead of `acme.widgets`. See [uv #10628](https://github.com/astral-sh/uv/issues/10628)
for a namespace example. With code at `src/acme/widgets/__init__.py`,
check that the recorded search directory is `src`, one level above
`acme`.

```sh
python -I editable_origin_check.py .venv/lib/python3.12/site-packages --expect demo . --source demo src
```

Each `--source` names an expected distribution and an existing directory
relative to its project root. Use `.` for the root itself. Repeat in
the intended order for multiple directories. Absolute paths, parent
traversals, colons, duplicates and unknown distributions cause exit 2.
This enables static checks for the named distributions. Add
`--static-pth` to check other expected distributions too.

The checker visits recorded .pth filenames in sorted order and keeps
the first occurrence of each directory in line order. Paths use the
host's pathlib comparison rules. Extra or missing directories produce
`wrong-sources`. A different sequence of the same directories produces
`wrong-order`. Both cause exit 1. This checks the distribution's own
declarations. Other installations and earlier search paths can still
change import resolution.

## Scope

* Reads modern dist-info directory names and
  [direct URL records](https://packaging.python.org/en/latest/specifications/direct-url/)
  up to 64 KiB. No project imports, activation, hooks, URL requests or
  edits. Reports normalized distribution names and statuses. Argument
  errors may echo command-line input.
* Compare local file URLs after percent decoding against absolute paths
  on the same OS. Exact spelling matters except for drive letter case
  and trailing slash. Use ordinary local paths without symlink aliases,
  UNC shares or parent traversals. Use trusted, stable directories.
* A matching record does not prove import resolution. Other stale metadata,
  legacy egg-link installs, other site directories, .pth behavior,
  PYTHONPATH and local shadowing are outside the check. Confirm the
  actual import separately in a trusted environment when needed.
* Tested on Windows. Run `python -m unittest -v` from the extracted
  directory. Version comparison tests skip if the optional packages are missing.

MIT license.
