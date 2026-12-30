import json
import os
import stat
from types import SimpleNamespace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import editable_origin_check as check


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).absolute()
        self.root = self.base / "绉佸瘑 #1 + %20"
        self.root.mkdir()
        self.site = self.base / "site"
        self.info = self.site / "Demo_app-1.0.dist-info"
        self.info.mkdir(parents=True)
        self.record = self.info / "direct_url.json"
        self.url = self.root.as_uri()
        self.save(self.url)

    def save(self, url, **extra):
        obj = dict(url=url, dir_info={"editable": True})
        obj.update(extra)
        self.record.write_text(json.dumps(obj), encoding="utf8")

    def status(self, expected):
        rows = check.audit(self.site, [("demo.APP", self.root)])
        self.assertEqual(rows, [{"name": "demo-app", "status": expected}])

    def compare(self, status, declaration='version="1.0.0"', metadata="Name: Demo_App\nVersion: 1.0\n"):
        try:
            check.version_tools()
        except ImportError:
            self.skipTest("install version extras")
        if declaration is not None:
            (self.root / "pyproject.toml").write_text(
                '[project]\nname="demo.app"\n' + declaration, encoding="utf8")
        if metadata is not None:
            (self.info / "METADATA").write_text(metadata, encoding="utf8")
        rows = check.audit(self.site, [("demo-app", self.root)], static_version=True)
        self.assertEqual(rows, [dict(name="demo-app", status=status)])

    def finder(self, expected, *names):
        rows = check.audit(self.site, [("demo-app", self.root)],
                           finder_packages=[("demo.app", name, name) for name in names])
        self.assertEqual(rows, [dict(name="demo-app", status=expected)])

    def test_finder(self):
        for name in ("a", "b"):
            (self.root / name).mkdir()
            (self.root / name / "__init__.py").touch()
        self.finder("no-record", "a")
        module = "__editable___demo_app_1_0_finder"
        hook = self.site / "__editable__.demo_app-1.0.pth"
        script = self.site / (module + ".py")
        record = self.info / "RECORD"
        record.write_text(f"{hook.name},,\n{script.name},,\n")
        self.finder("missing-finder", "a")
        hook.write_text(f"import {module}; {module}.install()\n")
        script.write_text("raise RuntimeError\nMAPPING: dict = " + repr({"a": str(self.root / "a")}),
                          encoding="utf8")
        self.finder("match", "a")
        self.finder("unmapped-package", "a", "b")
        script.write_text("MAPPING = {'a': 'elsewhere'}")
        self.finder("wrong-mapping", "a")
        hook.write_text("import something_else")
        self.finder("unsupported-finder", "a")
        record.write_text(f"{hook.name},,\n../{script.name},,\n")
        self.finder("unsupported-finder", "a")

    def test_finder_literals_only(self):
        for value in ("dict()", "{'a': call()}", "{**d}", "{1: 'a'}", "{'a':'x','a':'y'}",
                      "{}\nMAPPING = {}", "["):
            with self.assertRaises(ValueError):
                check.finder_mapping("MAPPING = " + value)

    def test_finder_inputs(self):
        (self.root / "__init__.py").touch()
        for package, folder in [("a.b", "."), ("a", ".."), ("a", "missing")]:
            with self.assertRaises(ValueError):
                check.audit(self.site, [("demo-app", self.root)],
                            finder_packages=[("demo-app", package, folder)])
        with self.assertRaises(ValueError):
            self.finder("match", "..")

    def test_static_version(self):
        self.compare("match")
        self.compare("version-mismatch", 'version="1.0+local"')
        self.status("match")
        self.compare("dynamic-version", 'dynamic=["version"]')
        self.compare("invalid-metadata", 'version="1"\ndynamic=["version"]')
        self.compare("invalid-metadata", "version=1")
        self.compare("invalid-metadata", 'version="??"')
        self.compare("invalid-metadata", "[")

    def test_missing_version_files(self):
        self.compare("no-pyproject", None, None)
        self.compare("missing-metadata", metadata=None)
        self.compare("invalid-metadata", metadata="Name: other\nVersion: 1")
        self.compare("invalid-metadata", metadata="Name: demo-app\nVersion: 1\nVersion: 2")
        self.compare("invalid-metadata", metadata="Name: demo-app\n\nVersion: 1")
        self.compare("invalid-metadata", metadata="Name: demo-app\nVersion: ???")

    def test_version_source_identity(self):
        (self.root / "pyproject.toml").write_text('[project]\nname="other"\nversion="1"')
        self.compare("wrong-project", None)
        self.save(self.base.as_uri())
        self.compare("wrong-root", "[")

    def test_version_cli_errors(self):
        for args in (["--check-roots"], ["--expect", "demo-app", self.root]):
            p = subprocess.run([sys.executable, "-I", "-S", check.__file__, self.site,
                                "--static-version", *args], capture_output=True)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertNotIn(b"Traceback", p.stderr)

    def roots(self, code=0, *args):
        p = subprocess.run([sys.executable, "-I", "-S", check.__file__, self.site,
                            "--check-roots", "--json", *args], capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn(b"private", p.stdout + p.stderr)
        self.assertNotIn(b"%20", p.stdout)
        return json.loads(p.stdout) if p.stdout else None

    def test_root_inventory(self):
        self.assertEqual(self.roots(), [dict(name="demo-app", status="present")])
        self.root.rmdir()
        self.assertEqual(self.roots(1)[0]["status"], "missing-root")
        self.root.touch()
        self.assertEqual(self.roots(1)[0]["status"], "not-directory")

    def test_skip_ordinary_installations(self):
        self.save(self.url, dir_info={})
        self.assertEqual(self.roots(), [])
        self.record.unlink()
        self.assertEqual(self.roots(), [])

    def test_bad_url_does_not_hide_next(self):
        self.save("file://private/share")
        other = self.site / "second-1.dist-info"
        other.mkdir()
        (other / self.record.name).write_text(json.dumps(
            dict(url=self.url, dir_info=dict(editable=True))), encoding="utf-8")
        self.assertEqual(self.roots(1), [dict(name="demo-app", status="invalid-metadata"),
                                         dict(name="second", status="present")])

    def test_drive_or_system_root(self):
        self.save(Path(self.root.anchor).as_uri())
        self.assertEqual(self.roots()[0]["status"], "present")

    def test_inventory_modes(self):
        for args in [("--expect", "demo", "."), ("--static-pth",),
                     ("--source", "demo", "."), ("--pth-encoding", "ascii")]:
            self.roots(2, *args)

    def run_cli(self, code, *args):
        p = subprocess.run([sys.executable, "-I", check.__file__, self.site,
                            "--expect", "demo-app", self.root, *args], capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn(b"private", p.stderr + p.stdout)
        self.assertNotIn(b"%20", p.stderr + p.stdout)
        return p.stdout

    def pth(self, content):
        (self.info / "RECORD").write_bytes(b'"a,b.pth",,\n../other.pth,,\n')
        path = self.site / "a,b.pth"
        path.write_bytes(content.encode("utf-8"))
        return path

    def use_relative_root(self):
        self.root = self.site / "项目"
        self.root.mkdir()
        self.save(self.root.as_uri())

    def test_code_page(self):
        self.use_relative_root()
        path = self.pth("")
        path.write_bytes((self.root.name + "\n").encode("gbk"))
        self.assertIn(b"match", self.run_cli(0, "--pth-encoding", "CP936"))
        self.assertIn(b"match", self.run_cli(0, "--pth-encoding", "gbk",
                                             "--source", "demo-app", "."))
        self.run_cli(1, "--static-pth")
        self.run_cli(1, "--pth-encoding", "ascii")
        self.run_cli(2, "--pth-encoding", "not-a-codec")

    def test_encoding_preserves_record_and_hook_policy(self):
        self.use_relative_root()
        self.pth("")
        (self.info / "RECORD").write_bytes("路径.pth,,\n".encode())
        path = self.site / "路径.pth"
        path.write_bytes(self.root.name.encode("gbk"))
        self.run_cli(0, "--pth-encoding", "gbk")
        path.write_bytes(b"import sys; sys.exit(42)\n")
        self.assertIn(b"dynamic-pth", self.run_cli(1, "--pth-encoding", "gbk"))

    def test_bom_policy(self):
        self.pth("\ufeff" + str(self.root))
        self.run_cli(0, "--pth-encoding", "utf-8-sig")
        self.run_cli(1, "--pth-encoding", "utf-8")

    def test_hidden_flags(self):
        self.assertTrue(check.hidden_pth(SimpleNamespace(st_flags=stat.UF_HIDDEN)))
        self.assertTrue(check.hidden_pth(SimpleNamespace(st_file_attributes=2)))
        self.assertFalse(check.hidden_pth(SimpleNamespace(st_flags=1, st_file_attributes=32)))
        self.assertFalse(check.hidden_pth(SimpleNamespace()))

    @unittest.skipUnless(os.name == "nt", "Windows file attributes")
    def test_hidden_editable(self):
        path = self.pth(str(self.root))
        subprocess.run(["attrib.exe", "+H", path], check=True)
        try:
            self.status("match")
            for flags in (["--static-pth"], ["--source", "demo-app", "."]):
                self.assertIn(b"hidden-pth", self.run_cli(1, *flags))
        finally:
            subprocess.run(["attrib.exe", "-H", path], check=True)
        self.run_cli(0, "--static-pth")

    def test_source_nested(self):
        nested = self.root / "src" / "acme"
        nested.mkdir(parents=True)
        self.pth(str(nested))
        self.assertIn(b"match", self.run_cli(0, "--static-pth"))
        self.assertIn(b"wrong-sources", self.run_cli(1, "--source", "Demo.app", "src"))
        self.assertIn(b"match", self.run_cli(0, "--source", "Demo.app", "src/acme"))

    def test_source_order(self):
        src = self.root / "src"
        src.mkdir()
        self.pth(f"{src}\n{self.root}\n{src}\n")
        a = ("--source", "demo-app", "src")
        b = ("--source", "demo_app", ".")
        self.assertIn(b"match", self.run_cli(0, *a, *b))
        self.assertIn(b"wrong-order", self.run_cli(1, *b, *a))
        self.assertIn(b"wrong-sources", self.run_cli(1, *a))

    def test_source_invalid(self):
        for path in ("", "..", str(self.root), "missing", "a:b"):
            self.run_cli(2, "--source", "demo-app", path)
        self.run_cli(2, "--source", "other", ".")
        self.run_cli(2, "--source", "demo-app", ".", "--source", "demo.app", ".")

    def test_source_dynamic(self):
        self.pth(f"{self.root}\nimport private")
        self.assertIn(b"dynamic-pth", self.run_cli(1, "--source", "demo-app", "."))

    def test_source_missing_record(self):
        self.assertIn(b"no-record", self.run_cli(1, "--source", "demo-app", "."))

    def test_static_match(self):
        src = self.root / "src"
        src.mkdir()
        self.pth("\ufeff# comment\r\n\n" + str(src) + "\n")
        self.run_cli(0, "--static-pth")

    def test_dynamic(self):
        self.pth("import\tsys; sys.exit(42)\n")
        self.run_cli(0)
        self.assertIn(b"dynamic-pth", self.run_cli(1, "--static-pth"))

    def test_no_csv_record(self):
        self.assertIn(b"no-record", self.run_cli(1, "--static-pth"))

    def test_nested_record(self):
        (self.info / "RECORD").write_bytes(b'../outside.pth,,\nsub/other.pth,,\n')
        self.assertIn(b"no-pth", self.run_cli(1, "--static-pth"))

    def test_missing_pth(self):
        self.pth("").unlink()
        self.assertIn(b"missing-pth", self.run_cli(1, "--static-pth"))

    def test_empty_pth(self):
        self.pth("# ignored\n\n")
        self.assertIn(b"empty-pth", self.run_cli(1, "--static-pth"))

    def test_missing_directory(self):
        self.pth(str(self.root / "private"))
        self.assertIn(b"missing-directory", self.run_cli(1, "--static-pth"))

    def test_extra_path(self):
        self.pth(str(self.root) + "\n" + str(self.base / "private"))
        self.assertIn(b"outside-root", self.run_cli(1, "--static-pth"))

    def test_malformed_record(self):
        (self.info / "RECORD").write_bytes(b'"broken,,\n')
        self.assertIn(b"invalid-metadata", self.run_cli(1, "--static-pth"))

    def test_root_before_pth(self):
        self.save(self.base.as_uri())
        self.assertIn(b"wrong-root", self.run_cli(1, "--static-pth"))


    def test_encoded(self):
        self.status("match")
        self.assertIn(b"demo-app match", self.run_cli(0))

    def test_local_host(self):
        self.save(self.url.replace("file://", "file://localhost") + "/")
        self.status("match")

    def test_different_root(self):
        self.save((self.base / "private").as_uri())
        self.status("wrong-root")
        self.run_cli(1)

    def test_many(self):
        rows = json.loads(self.run_cli(1, "--json", "--expect", "other", self.base))
        self.assertEqual([row["status"] for row in rows], ["match", "missing"])

    def test_no_record(self):
        self.record.unlink()
        self.status("no-origin")

    def test_normal_install(self):
        for info in ({}, {"editable": False}):
            self.save(self.url, dir_info=info)
            self.status("not-editable")

    def test_archive(self):
        self.record.write_bytes(b'{"url":"https://example.invalid","archive_info":{}}')
        self.status("not-editable")

    def test_duplicates(self):
        (self.site / "demo_app-2.dist-info").mkdir()
        self.status("ambiguous")

    def test_malformed(self):
        for raw in (b"[", b"\xff", b"null", b"{}",
                    b'{"url":"private","url":"private"}', b" " * 66000):
            self.record.write_bytes(raw)
            self.status("invalid-metadata")

    def test_bad_type(self):
        for info in (1, None, {"editable": 1}, {"editable": "true"}):
            self.save(self.url, dir_info=info)
            self.status("invalid-metadata")

    def test_invalid_url(self):
        for url in ("file://remote/private", "file:relative", "https://private",
                    self.url + "%2f", self.url + "%", self.url + "/..",
                    self.url + "#private", self.url + "?param", self.url + "%00"):
            self.save(url)
            self.status("invalid-metadata")
        self.run_cli(1)

    def test_subdirectory(self):
        self.save(self.url, subdirectory="src")
        self.status("unsupported-subdirectory")

    def test_conflicting(self):
        self.save(self.url, vcs_info={})
        self.status("invalid-metadata")

    def test_invalid_requests(self):
        self.run_cli(2, "--expect", "demo__app", self.base)
        self.run_cli(2, "--expect", "other", self.base / "private")
        self.run_cli(2, "--expect", "private/name", self.base)

    def test_skip_startup(self):
        (self.site / "private.pth").write_text("import sys; sys.exit(99)\n")
        self.run_cli(0)


if __name__ == "__main__":
    unittest.main()
