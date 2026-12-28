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
outside the target environment. No activation or dependencies required.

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
| 0 | Every requested root matches |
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
* A matching record does not prove import resolution. Stale metadata,
  legacy egg-link installs, other site directories, .pth behavior,
  PYTHONPATH and local shadowing are outside the check. Confirm the
  actual import separately in a trusted environment when needed.
* Tested on Windows. Run `python -m unittest -v` from the extracted
  directory for the standard-library tests.

MIT license.
