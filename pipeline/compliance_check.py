"""Compliance scan for the submission package.

Rules enforced (the platform's, not mine):
  - at most 50 text files, no binary payloads, no base64 blobs;
  - every file decodes as UTF-8, every file at most 500KB, total at most 2MB;
  - SKILL.md at most 8KB;
  - no symlinks, no absolute paths baked into deliverables;
  - every Python file still compiles.

    python pipeline/compliance_check.py --json compliance.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = set()
FORBIDDEN = {"_t", "_tmp", "work", "__pycache__"}
TEXT_SUFFIXES = {".md", ".py", ".yaml", ".yml", ".json", ".txt", ".csv", ".jsonl"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".pdf", ".svg", ".zip", ".xlsx", ".docx", ".png.bak"}
MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
MAX_SKILL_BYTES = 8 * 1024
BASE64_HINT = re.compile(r"[A-Za-z0-9+/]{400,}={0,2}")


def iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        parts = set(relative.split("/"))
        if parts & SKIP_DIRS:
            continue
        yield path, relative


def scan(root: Path) -> dict:
    files, p0, p1 = [], [], []
    for path, relative in iter_files(root):
        size = path.stat().st_size
        entry = {"path": relative, "bytes": size, "suffix": path.suffix.lower()}
        files.append(entry)

        if set(relative.split("/")) & FORBIDDEN:
            p0.append({"path": relative, "rule": "forbidden_workdir",
                       "detail": "self-test output directory inside the package"})
        if path.is_symlink():
            p0.append({"path": relative, "rule": "symlink", "detail": "symlinks are not allowed"})
        if path.suffix.lower() in BINARY_SUFFIXES:
            p0.append({"path": relative, "rule": "binary", "detail": "binary payload in package"})
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            p1.append({"path": relative, "rule": "unexpected_suffix",
                       "detail": f"{path.suffix or 'no suffix'} is not a declared text type"})
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            p0.append({"path": relative, "rule": "not_utf8", "detail": str(error)})
            continue
        if size > MAX_FILE_BYTES:
            p0.append({"path": relative, "rule": "file_too_large",
                       "detail": f"{size} bytes > {MAX_FILE_BYTES}"})
        if BASE64_HINT.search(text.replace("\n", "")):
            p0.append({"path": relative, "rule": "base64_blob",
                       "detail": "a long base64-looking run was found"})
        if re.search(r"[A-Za-z]:\\Users\\", text):
            p0.append({"path": relative, "rule": "absolute_path",
                       "detail": "absolute Windows path baked into a deliverable"})
        if path.suffix == ".py":
            try:
                compile(text, str(path), "exec")
            except SyntaxError as error:
                p0.append({"path": relative, "rule": "syntax_error", "detail": str(error)})

    skill = root / "SKILL.md"
    if not skill.exists():
        p0.append({"path": "SKILL.md", "rule": "missing_entry", "detail": "package has no SKILL.md"})
    elif skill.stat().st_size > MAX_SKILL_BYTES:
        p0.append({"path": "SKILL.md", "rule": "skill_too_large",
                   "detail": f"{skill.stat().st_size} bytes > {MAX_SKILL_BYTES}"})

    total = sum(item["bytes"] for item in files)
    if len(files) > MAX_FILES:
        p0.append({"path": "*", "rule": "too_many_files", "detail": f"{len(files)} > {MAX_FILES}"})
    if total > MAX_TOTAL_BYTES:
        p0.append({"path": "*", "rule": "package_too_large", "detail": f"{total} bytes > {MAX_TOTAL_BYTES}"})

    return {
        "verdict": "pass" if not p0 else "fail",
        "files": len(files),
        "total_bytes": total,
        "total_kb": round(total / 1024, 1),
        "largest": max(files, key=lambda item: item["bytes"]) if files else None,
        "p0": p0,
        "p1": p1,
        "inventory": files,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="compliance scan")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--json", dest="json_path", default="compliance.json")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    payload = scan(root)
    target = Path(args.json_path)
    if not target.is_absolute():
        target = root / target
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[compliance] files={payload['files']} total={payload['total_kb']}KB "
          f"largest={payload['largest']['path'] if payload['largest'] else '-'}")
    print(f"[compliance] p0={len(payload['p0'])} p1={len(payload['p1'])} verdict={payload['verdict']}")
    for item in payload["p0"]:
        print(f"           P0 {item['rule']} @ {item['path']}: {item['detail']}")
    for item in payload["p1"]:
        print(f"           P1 {item['rule']} @ {item['path']}: {item['detail']}")
    return 0 if payload["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())