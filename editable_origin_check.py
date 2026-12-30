"""Check installed editable project roots without running the target environment."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
from urllib.parse import unquote_to_bytes, urlsplit


def canonical(name):
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?", name, re.ASCII | re.I):
        raise ValueError
    return re.sub(r"[-_.]+", "-", name).lower()


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def local_path(url):
    if not isinstance(url, str) or not url.lower().startswith("file://"):
        raise ValueError
    if re.search(r"[\x00-\x20?#\\]|%(?![a-fA-F0-9]{2})|%2[fF]", url):
        raise ValueError
    parts = urlsplit(url)
    if parts.netloc.lower() not in ("", "localhost"):
        raise ValueError
    path = unquote_to_bytes(parts.path)
    if not path.startswith(b"/") or b"//" in path or b"\0" in path:
        raise ValueError
    if any(part in (b".", b"..") for part in path.split(b"/")):
        raise ValueError
    if os.name == "nt":
        if not re.match(rb"^/[A-Za-z]:/", path) or b"\\" in path:
            raise ValueError
        path = path[:2].lower() + path[2:]
    return path.rstrip(b"/") or b"/"


def inspect(info, expected):
    if not stat.S_ISDIR(info.lstat().st_mode):
        return "invalid-metadata"
    record = info / "direct_url.json"
    try:
        mode = record.lstat().st_mode
    except FileNotFoundError:
        return "no-origin"
    if not stat.S_ISREG(mode):
        return "invalid-metadata"
    with record.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        return "invalid-metadata"
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    if not isinstance(obj, dict) or not isinstance(obj.get("url"), str):
        raise ValueError
    if "dir_info" not in obj:
        return "not-editable"
    directory = obj["dir_info"]
    if not isinstance(directory, dict) or "vcs_info" in obj or "archive_info" in obj:
        raise ValueError
    editable = directory.get("editable", False)
    if not isinstance(editable, bool):
        raise ValueError
    if not editable:
        return "not-editable"
    if obj.get("subdirectory"):
        return "unsupported-subdirectory"
    raw = local_path(obj["url"])
    if expected is not None:
        return "match" if raw == expected else "wrong-root"
    if os.name == "nt":
        raw = raw[1:]
        if b":" in raw[2:]:
            raise ValueError
        if len(raw) == 2:
            raw += b"/"
    try:
        mode = Path(os.fsdecode(raw)).stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return "missing-root"
    return "present" if stat.S_ISDIR(mode) else "not-directory"


def check_roots(site):
    rows = []
    for info in sorted(Path(site).iterdir()):
        if not info.name.lower().endswith(".dist-info"):
            continue
        name, _, version = info.name[:-10].rpartition("-")
        try:
            key = canonical(name)
            if not version:
                raise ValueError
        except ValueError:
            rows.append(dict(name=None, status="invalid-metadata"))
            continue
        try:
            status = inspect(info, None)
        except (ValueError, RecursionError, OverflowError):
            status = "invalid-metadata"
        except OSError:
            status = "inaccessible"
        if status not in ("no-origin", "not-editable"):
            rows.append(dict(name=key, status=status))
    return rows


def read_local(file, limit, encoding="utf-8-sig"):
    if not stat.S_ISREG(file.lstat().st_mode):
        raise ValueError
    with file.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError
    return data.decode(encoding)


def hidden_pth(metadata):
    return bool(getattr(metadata, "st_flags", 0) & stat.UF_HIDDEN or
                getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN)


def static_paths(info, root, sources=None, encoding="utf-8-sig"):
    try:
        record = read_local(info / "RECORD", 8 * 1024 * 1024)
    except FileNotFoundError:
        return "no-record"
    names = set()
    for row in csv.reader(io.StringIO(record, newline=""), strict=True):
        if len(row) != 3:
            raise ValueError
        name = row[0]
        if name.endswith(".pth") and "/" not in name and "\\" not in name:
            if ":" in name or "\0" in name:
                raise ValueError
            if not name.startswith("."):
                names.add(name)
    if not names:
        return "no-pth"
    folders = {}
    for name in sorted(names):
        try:
            path = info.parent / name
            metadata = path.lstat()
            if stat.S_ISREG(metadata.st_mode) and hidden_pth(metadata):
                return "hidden-pth"
            text = read_local(path, 65536, encoding)
        except FileNotFoundError:
            return "missing-pth"
        for line in io.StringIO(text, newline=None):
            if line.startswith(("import ", "import\t")):
                return "dynamic-pth"
            if line.startswith("#") or not line.strip():
                continue
            entry = Path(line.rstrip())
            if entry.drive and not entry.is_absolute():
                return "outside-root"
            if ".." in entry.parts or (os.name == "nt" and ":" in str(entry)[len(entry.drive):]):
                return "outside-root"
            folder = info.parent / entry
            if not folder.is_relative_to(root):
                return "outside-root"
            if not folder.is_dir():
                return "missing-directory"
            folders[folder] = None
    if not folders:
        return "empty-pth"
    if sources:
        if folders.keys() != sources.keys():
            return "wrong-sources"
        if list(folders) != list(sources):
            return "wrong-order"
    return "match"



def audit(site, requests, static=False, sources=(), pth_encoding=None):
    wanted = {}
    for name, root in requests:
        key = canonical(name)
        path = Path(os.path.abspath(root))
        if not root or not path.is_dir() or key in wanted:
            raise ValueError
        wanted[key] = (local_path(path.as_uri()), path)
    layouts = {}
    for name, value in sources:
        key = canonical(name)
        child = Path(value)
        if not value or key not in wanted or child.anchor or ".." in child.parts or ":" in str(child):
            raise ValueError
        folder = wanted[key][1] / child
        layout = layouts.setdefault(key, {})
        if folder in layout or not folder.is_dir():
            raise ValueError
        layout[folder] = None
    found = {key: [] for key in wanted}
    for entry in Path(os.path.abspath(site)).iterdir():
        if not entry.name.lower().endswith(".dist-info"):
            continue
        name, sep, version = entry.name[:-10].rpartition("-")
        if sep and version:
            try:
                key = canonical(name)
            except ValueError:
                continue
            if key in found:
                found[key].append(entry)
    rows = []
    for name, entries in found.items():
        if not entries:
            status = "missing"
        elif len(entries) > 1:
            status = "ambiguous"
        else:
            try:
                expected, root = wanted[name]
                status = inspect(entries[0], expected)
                if (static or pth_encoding or name in layouts) and status == "match":
                    status = static_paths(entries[0], root, layouts.get(name),
                                          pth_encoding or "utf-8-sig")
            except (ValueError, RecursionError, csv.Error):
                status = "invalid-metadata"
        rows.append({"name": name, "status": status})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", help="one site-packages directory")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-roots", action="store_true",
                      help="find unavailable editable directories without a project list")
    mode.add_argument("--expect", nargs=2, action="append",
                        metavar=("DISTRIBUTION", "ROOT"))
    parser.add_argument("--static-pth", action="store_true",
                        help="require recorded static .pth directories inside each root")
    parser.add_argument("--pth-encoding", type=str.lower,
                        choices=("utf-8-sig", "utf-8", "gbk", "cp936", "cp932", "cp949",
                                 "big5", "cp1252", "cp1251", "ascii"),
                        help="enable --static-pth and decode .pth files with this codec")
    parser.add_argument("--source", nargs=2, action="append", default=[],
                        metavar=("DISTRIBUTION", "SUBDIR"),
                        help="expect exact static paths relative to an expected root, in order")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.check_roots and (args.static_pth or args.source or args.pth_encoding):
        parser.error("static path checks require --expect")
    try:
        if args.check_roots:
            rows = check_roots(args.site)
        else:
            rows = audit(args.site, args.expect, args.static_pth, args.source, args.pth_encoding)
    except (OSError, ValueError, OverflowError):
        print("Check site access, distribution names, roots and unique relative source directories.",
              file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows))
    else:
        for row in rows:
            print(row["name"], row["status"])
    success = "present" if args.check_roots else "match"
    return int(any(row["status"] != success for row in rows))


if __name__ == "__main__":
    sys.exit(main())
