"""Report changes to source files ported from design-technology.

Usage:
    python tools/source_parity.py --source PATH [--ref origin/main] [--json] [--check]

Compare committed file states, not working files. For changed files, line counts
are the net diff; the history lists commits at the selected ref but not the pin.
An entry may name "folders" too: a file that appeared there since the pin, and that no
entry tracks, is reported as new, because a tool often grows by gaining files.
A file may carry its own "commit" when it was brought up to date before the rest of
its entry.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/product/source-parity.json"
STATUS_LABELS = {
    "unchanged": "unchanged",
    "changed": "changed",
    "deleted": "deleted",
    "missing_at_pin": "missing at pin",
    "new": "new",
}


def _nonempty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _relative_path(value: object) -> bool:
    return (
        isinstance(value, str)
        and not any(char in value for char in "\\:\0")
        and all(part not in {"", ".", ".."} for part in value.split("/"))
    )


def _commit_sha(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{40}", value) is not None


def load_manifest(path: Path) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1:
        raise ValueError("expected schema_version 1")
    if not _nonempty_text(manifest.get("source_repository")):
        raise ValueError("source_repository must be a nonempty string")
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("entries must be a nonempty list")

    ids = set()
    for entry in entries:
        if not isinstance(entry, dict) or not _nonempty_text(entry.get("id")):
            raise ValueError("each entry needs a nonempty id")
        entry_id = entry["id"]
        if entry_id in ids:
            raise ValueError(f"duplicate entry id: {entry_id}")
        ids.add(entry_id)
        if not _nonempty_text(entry.get("title")):
            raise ValueError(f"{entry_id}: title must be a nonempty string")
        if not _commit_sha(entry.get("commit")):
            raise ValueError(f"{entry_id}: commit must be a 40-hex SHA")
        files = entry.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError(f"{entry_id}: files must be a nonempty list")
        for file in files:
            if not isinstance(file, dict) or not _relative_path(file.get("source")):
                raise ValueError(f"{entry_id}: expected a relative, forward-slash source path")
            source = file["source"]
            if "commit" in file and not _commit_sha(file["commit"]):
                raise ValueError(f"{entry_id}: {source}: commit must be a 40-hex SHA")
            if "note" in file and not _nonempty_text(file["note"]):
                raise ValueError(f"{entry_id}: {source}: note must be a nonempty string")
            targets = file.get("targets")
            if not isinstance(targets, list) or not targets:
                raise ValueError(f"{entry_id}: {source}: targets must be a nonempty list")
            for target in targets:
                if not _relative_path(target):
                    raise ValueError(f"{entry_id}: invalid relative target path: {target!r}")
                if not (ROOT / target).is_file():
                    raise ValueError(f"{entry_id}: target file does not exist: {target}")
        folders = entry.get("folders", [])
        if not isinstance(folders, list) or not all(_relative_path(folder) for folder in folders):
            raise ValueError(f"{entry_id}: folders must be relative, forward-slash paths")
    return manifest


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "--literal-pathspecs", "--no-replace-objects", "-C", str(repo), *args],
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def _resolve_commit(repo: Path, revision: str, label: str) -> str:
    try:
        return _git(repo, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"unknown {label}: {revision}") from exc


def _file_state(repo: Path, commit: str, path: str) -> str | None:
    record = _git(repo, "ls-tree", "-z", commit, "--", path)
    metadata = record.partition("\t")[0]
    # A directory or submodule at this path is not the file that was ported.
    return metadata if " blob " in metadata else None


def _compare_file(repo: Path, pin: str, ref: str, file: dict) -> dict:
    source = file["source"]
    before = _file_state(repo, pin, source)
    if before is None:
        return {**file, "status": "missing_at_pin"}
    after = _file_state(repo, ref, source)
    if after is None:
        return {**file, "status": "deleted"}
    if before == after:
        return {**file, "status": "unchanged"}

    stats = _git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--numstat", "-z", pin, ref, "--", source)
    # A mode-only change adds and removes no lines. Git uses '-' for binary counts.
    added, removed = (stats.split("\t", 2)[:2] if stats else ("0", "0"))
    history = _git(repo, "log", "--full-history", "--no-show-signature", "--encoding=UTF-8", "--abbrev=7",
                   "--format=%h%x00%cs%x00%s", "-z", f"{pin}..{ref}", "--", source)
    fields = history.removesuffix("\0").split("\0") if history else []
    commits = [
        {"sha": sha, "date": date, "subject": subject}
        for sha, date, subject in zip(fields[::3], fields[1::3], fields[2::3])
    ]
    return {
        **file,
        "status": "changed",
        "commit_count": len(commits),
        "insertions": None if added == "-" else int(added),
        "deletions": None if removed == "-" else int(removed),
        "commits": commits,
    }


def _files_under(repo: Path, commit: str, folder: str) -> set[str]:
    listing = _git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", commit, "--", folder + "/")
    return {path for path in listing.split("\0") if path}


def compare(repo: Path, ref: str, manifest: dict) -> dict:
    try:
        repo = repo / _git(repo, "rev-parse", "--show-cdup").rstrip("\r\n")
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"not a git repository: {repo}") from exc
    ref_commit = _resolve_commit(repo, ref, "ref")
    entries = []
    totals = dict.fromkeys(STATUS_LABELS, 0)
    tracked = {file["source"] for entry in manifest["entries"] for file in entry["files"]}
    reported: set[str] = set()
    for entry in manifest["entries"]:
        pin = _resolve_commit(repo, entry["commit"], f"pinned commit for {entry['id']}")
        files = []
        for file in entry["files"]:
            own = file.get("commit")
            file_pin = _resolve_commit(repo, own, f"pinned commit for {file['source']}") if own else pin
            files.append(_compare_file(repo, file_pin, ref_commit, file))
        added: set[str] = set()
        for folder in entry.get("folders", []):
            added |= _files_under(repo, ref_commit, folder) - _files_under(repo, pin, folder) - tracked - reported
        reported |= added  # entries may watch overlapping folders
        files.extend({"source": source, "targets": [], "status": "new"} for source in sorted(added))
        for file in files:
            totals[file["status"]] += 1
        entries.append({**entry, "files": files})
    return {
        "source_repository": manifest["source_repository"],
        "ref": ref,
        "ref_commit": ref_commit,
        "entries": entries,
        "totals": totals,
    }


def _print_report(report: dict) -> None:
    print(f"{report['source_repository']}: {report['ref']} ({report['ref_commit']})")
    for entry in report["entries"]:
        print(f"\n{entry['id']} - {entry['title']} ({entry['commit']})")
        for file in entry["files"]:
            status = file["status"]
            label = STATUS_LABELS[status]
            if status == "changed":
                added = file["insertions"]
                removed = file["deletions"]
                counts = "binary diff (no line counts)" if added is None else f"+{added} / -{removed}"
                count = file["commit_count"]
                noun = "commit" if count == 1 else "commits"
                label += f" ({count} {noun}, {counts})"
            print(f"  {file['source']}: {label}")
            for commit in file.get("commits", []):
                print(f"    {commit['sha']} {commit['date']} {commit['subject']}")
    summary = ", ".join(f"{count} {STATUS_LABELS[status]}" for status, count in report["totals"].items())
    print(f"\nTotal: {summary}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, type=Path, help="path to the local source checkout")
    parser.add_argument("--ref", default="HEAD", help="local ref to compare (default: HEAD)")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--check", action="store_true", help="exit 1 if any file is not unchanged")
    args = parser.parse_args(argv)

    try:
        manifest = load_manifest(MANIFEST)
    except (OSError, ValueError) as exc:
        print(f"error: invalid manifest {MANIFEST}: {exc}", file=sys.stderr)
        return 2
    try:
        report = compare(args.source, args.ref, manifest)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        message = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        print(f"error: {message}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_report(report)
    return int(args.check and any(report["totals"][status] for status in STATUS_LABELS if status != "unchanged"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
