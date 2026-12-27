"""Exercise the source parity CLI against a local fixture, not the source repository."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import source_parity  # noqa: E402


class SourceParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.temp = Path(folder.name)
        cls.source = cls.temp / "test source & history"
        cls.source.mkdir()
        cls.manifest_path = cls.temp / "source-parity.json"
        cls.unchanged = "unchanged & file.txt"
        cls.changed = "folder & files/changed file.txt"
        cls.deleted = "deleted & file.txt"
        cls.missing = "added & file.txt"

        cls.git("init", "--quiet", "--template=", "--object-format=sha1")
        cls.git("config", "--local", "user.name", "Formwork Test")
        cls.git("config", "--local", "user.email", "noreply@openai.com")
        cls.git("config", "--local", "commit.gpgsign", "false")
        cls.git("config", "--local", "core.autocrlf", "false")
        cls.git("config", "--local", "core.hooksPath", ".git/hooks")

        (cls.source / cls.changed).parent.mkdir()
        cls.write(cls.unchanged, "steady\n")
        cls.write(cls.changed, "first\nsecond\n")
        cls.write(cls.deleted, "old source\n")
        cls.pin = cls.commit("Pinned source", "2026-01-01")

        cls.first_subject = "Expand caf\u00e9 example"
        cls.write(cls.changed, "first\nsecond\nthird\n")
        cls.first_change = cls.commit(cls.first_subject, "2026-01-02")
        cls.write(cls.changed, "first\nthird\nfourth\n")
        cls.second_change = cls.commit("Replace second line", "2026-01-03")

        (cls.source / cls.deleted).unlink()
        cls.write(cls.missing, "new source\n")
        cls.head = cls.commit("Remove and add unrelated files", "2026-01-04")
        cls.git("update-ref", "refs/remotes/origin/main", cls.head)

        # One more commit, then back to HEAD, so the counts above stay as they are.
        cls.grown = "folder & files/grown later.py"
        cls.write(cls.grown, "new module\n")
        cls.with_growth = cls.commit("Split a module out", "2026-01-05")
        cls.git("reset", "--quiet", "--hard", cls.head)

        target = "docs/product/RELEASE_RECORD.md"
        cls.manifest = {
            "schema_version": 1,
            "source_repository": "fixture",
            "entries": [{
                "id": "R01",
                "title": "Fixture import",
                "commit": cls.pin,
                "files": [
                    {"source": source, "targets": [target]}
                    for source in (cls.unchanged, cls.changed, cls.deleted, cls.missing)
                ],
            }],
        }
        cls.manifest_path.write_text(json.dumps(cls.manifest), encoding="utf-8")

    @classmethod
    def git(cls, *args: str, date: str = "2026-01-01") -> str:
        timestamp = f"{date}T12:00:00+00:00"
        return subprocess.run(
            ["git", "-C", str(cls.source), *args],
            env={**os.environ, "GIT_AUTHOR_DATE": timestamp, "GIT_COMMITTER_DATE": timestamp},
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        ).stdout.strip()

    @classmethod
    def write(cls, path: str, content: str) -> None:
        (cls.source / path).write_bytes(content.encode("utf-8"))

    @classmethod
    def commit(cls, subject: str, date: str) -> str:
        cls.git("add", "--all")
        cls.git("-c", "i18n.commitEncoding=UTF-8", "commit", "--quiet", "-m", subject, date=date)
        return cls.git("rev-parse", "HEAD")

    def run_cli(self, *args: str, source: Path | None = None, manifest: Path | None = None) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(source_parity, "MANIFEST", manifest or self.manifest_path),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = source_parity.main(["--source", str(source or self.source), *args])
        return code, out.getvalue(), err.getvalue()

    def test_reports_statuses_counts_and_history_as_text(self) -> None:
        code, out, err = self.run_cli("--ref", "origin/main")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"R01 - Fixture import ({self.pin})", out)
        self.assertIn(f"{self.unchanged}: unchanged", out)
        self.assertIn(f"{self.changed}: changed (2 commits, +2 / -1)", out)
        self.assertIn(f"{self.deleted}: deleted", out)
        self.assertIn(f"{self.missing}: missing at pin", out)
        self.assertIn(f"{self.first_change[:7]} 2026-01-02 {self.first_subject}", out)
        self.assertIn(f"{self.second_change[:7]} 2026-01-03 Replace second line", out)
        self.assertNotIn("Remove and add unrelated files", out)
        self.assertTrue(out.endswith("Total: 1 unchanged, 1 changed, 1 deleted, 1 missing at pin, 0 new\n"))

    def test_json_reports_same_statuses_and_history_and_defaults_to_head(self) -> None:
        code, out, err = self.run_cli("--json")
        self.assertEqual((code, err), (0, ""))
        report = json.loads(out)
        self.assertEqual((report["ref"], report["ref_commit"]), ("HEAD", self.head))
        self.assertEqual(report["totals"], {"unchanged": 1, "changed": 1, "deleted": 1, "missing_at_pin": 1, "new": 0})
        files = {file["source"]: file for file in report["entries"][0]["files"]}
        self.assertEqual(files[self.unchanged]["status"], "unchanged")
        self.assertEqual(files[self.deleted]["status"], "deleted")
        self.assertEqual(files[self.missing]["status"], "missing_at_pin")
        changed = files[self.changed]
        self.assertEqual(changed["status"], "changed")
        self.assertEqual((changed["commit_count"], changed["insertions"], changed["deletions"]), (2, 2, 1))
        self.assertEqual(changed["commits"], [
            {"sha": self.second_change[:7], "date": "2026-01-03", "subject": "Replace second line"},
            {"sha": self.first_change[:7], "date": "2026-01-02", "subject": self.first_subject},
        ])

    def test_reports_files_that_appeared_in_a_watched_folder(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        entry = manifest["entries"][0]
        entry["files"] = [{"source": self.unchanged, "targets": ["docs/product/RELEASE_RECORD.md"]}]
        entry["folders"] = ["folder & files"]
        path = self.temp / "watched.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.run_cli("--check", manifest=path)[0], 0)  # nothing new at HEAD
        code, out, _ = self.run_cli("--check", "--ref", self.with_growth, manifest=path)
        self.assertEqual(code, 1)
        self.assertIn(f"{self.grown}: new", out)
        entry["folders"] = ["folder & files", "folder & files"]  # overlapping folders count a file once
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertIn("1 new", self.run_cli("--ref", self.with_growth, manifest=path)[1])
        self.assertNotIn(self.changed, out)  # there at the pin, so not new
        # Tracking the file is what clears it.
        entry["files"].append({"source": self.grown, "targets": ["docs/product/RELEASE_RECORD.md"]})
        entry["commit"] = self.with_growth
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.run_cli("--check", "--ref", self.with_growth, manifest=path)[0], 0)
        entry["folders"] = ["../outside"]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "folders must be relative"):
            source_parity.load_manifest(path)

    def test_check_exit_code_for_each_status(self) -> None:
        path = self.temp / "single-file.json"
        for mapping, expected in zip(self.manifest["entries"][0]["files"], (0, 1, 1, 1)):
            with self.subTest(source=mapping["source"]):
                manifest = copy.deepcopy(self.manifest)
                manifest["entries"][0]["files"] = [mapping]
                path.write_text(json.dumps(manifest), encoding="utf-8")
                code, _, err = self.run_cli("--check", manifest=path)
                self.assertEqual((code, err), (expected, ""))

    def test_a_file_may_be_pinned_ahead_of_its_entry(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        entry = manifest["entries"][0]
        entry["files"] = [{**entry["files"][1], "commit": self.first_change}]
        path = self.temp / "file-pin.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        code, out, _ = self.run_cli("--check", manifest=path)
        self.assertEqual(code, 1)
        self.assertIn(f"{self.changed}: changed (1 commit, +1 / -1)", out)
        entry["files"][0]["commit"] = self.second_change
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.run_cli("--check", manifest=path)[0], 0)
        entry["files"][0]["commit"] = "HEAD"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "commit must be a 40-hex SHA"):
            source_parity.load_manifest(path)

    def test_bad_ref_and_unknown_pin(self) -> None:
        code, out, err = self.run_cli("--check", "--ref", "nonexistent")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("unknown ref: nonexistent", err)
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"][0]["commit"] = "a" * 40
        path = self.temp / "unknown-pin.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        code, out, err = self.run_cli(manifest=path)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("unknown pinned commit for R01", err)

    def test_not_a_repository(self) -> None:
        code, out, err = self.run_cli(source=self.temp)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not a git repository", err)

    def test_malformed_manifest(self) -> None:
        path = self.temp / "malformed.json"
        path.write_text("{", encoding="utf-8")
        code, out, err = self.run_cli(manifest=path)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("invalid manifest", err)
        self.assertNotIn("Traceback", err)

    def test_manifest_rejects_invalid_fields(self) -> None:
        path = self.temp / "invalid-fields.json"
        for field, value, message in (
            ("commit", "short-sha", "commit must be a 40-hex SHA"),
            ("source", "../file", "relative, forward-slash source path"),
            ("source", "C:/file", "relative, forward-slash source path"),
            ("source", r"folder\file", "relative, forward-slash source path"),
            ("targets", ["/file"], "invalid relative target path"),
            ("targets", ["no-such-target.txt"], "target file does not exist"),
        ):
            with self.subTest(field=field, value=value):
                manifest = copy.deepcopy(self.manifest)
                entry = manifest["entries"][0]
                mapping = entry if field == "commit" else entry["files"][0]
                mapping[field] = value
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    source_parity.load_manifest(path)

        manifest = copy.deepcopy(self.manifest)
        manifest["entries"].append(manifest["entries"][0])
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate entry id: R01"):
            source_parity.load_manifest(path)

    def test_committed_manifest_has_valid_targets_and_release_entries(self) -> None:
        manifest = source_parity.load_manifest(source_parity.MANIFEST)
        self.assertEqual(manifest["source_repository"], "design-technology")
        root = source_parity.MANIFEST.parents[2]
        record = (root / "docs/product/RELEASE_RECORD.md").read_text(encoding="utf-8")
        for entry in manifest["entries"]:
            with self.subTest(entry=entry["id"]):
                self.assertIn("
## {} - ".format(entry["id"]), record)
                for file in entry["files"]:
                    for target in file["targets"]:
                        self.assertTrue((root / target).is_file(), target)


if __name__ == "__main__":
    unittest.main()
