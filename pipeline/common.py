"""Shared plumbing: table IO with encoding fallback, hashing, rules, manifest rows.

Kept deliberately small. Every stage imports from here so that "how a table is
read" and "how a hash is computed" have exactly one implementation.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules"
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "latin-1")


class StructuredStageError(Exception):
    """A domain failure that maps to an explicit error code and details."""
    code = "E_STAGE_FAILED"

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.details = details


class ValueParseError(StructuredStageError):
    code = "E_VALUE_PARSE"


class DuplicatePrimaryKeyError(StructuredStageError):
    code = "DUPLICATE_PRIMARY_KEY"


class FieldMissingError(StructuredStageError):
    code = "E_FIELD_MISSING"


def load_rules() -> dict:
    return {p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted(RULES.glob("*.yaml"))}


def read_json(path: Path) -> dict:
    with open(Path(path), "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, payload) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, default=_json_default)
        fh.write("\n")
    return path


def _json_default(obj):
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return round(float(obj), 10)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    return str(obj)


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def natural_key(text):
    return [int(p) if p.isdigit() else str(p).lower() for p in re.split(r"(\d+)", str(text))]


def natural_sort(values) -> list:
    return sorted({str(v) for v in values}, key=natural_key)


def read_table(path: Path, nulls: set[str] | None = None) -> tuple[pd.DataFrame, dict]:
    """Read CSV/TSV/XLSX, trying encodings in order. Records what worked."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"table not found: {path}")
    log = {"path": str(path), "sha256": sha256(path), "bytes": path.stat().st_size}
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path)
        log.update(encoding="binary", reader="openpyxl")
        return df, log
    last = None
    for enc in ENCODINGS:
        try:
            df = pd.read_csv(path, sep=None, engine="python", encoding=enc)
            log.update(encoding=enc, reader="csv")
            break
        except Exception as exc:  # noqa: BLE001 - walk the encoding chain
            last = exc
    else:
        raise ValueError(f"could not parse {path.name}: {last}")
    if nulls:
        df = df.replace({v: np.nan for v in nulls})
    log["rows_read"] = int(len(df))
    log["columns_read"] = [str(c) for c in df.columns]
    return df, log


class StepRecorder:
    """Append-only step ledger for one run.

    Each stage gets one record with an attempts list. A failed first attempt and a
    successful retry are the same step, not two unrelated steps, because the next
    stage consumes the retry's output. The file is JSONL so a reader can tail it
    while the run is still going and still get complete JSON objects.
    """

    def __init__(self, work: Path, case_id: str):
        self.work = Path(work)
        self.case_id = str(case_id)
        self.path = self.work / "steps.jsonl"
        self.work.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")
        self.records: list[dict] = []

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def add(self, record: dict) -> dict:
        payload = {
            "case_id": self.case_id,
            "step_id": record["step_id"],
            "parent_step": record.get("parent_step"),
            "stage": record["stage"],
            "tool": record.get("tool"),
            "status": record.get("status"),
            "attempts": record.get("attempts", []),
            "inputs": record.get("inputs", []),
            "outputs": record.get("outputs", []),
            "assertions": record.get("assertions", []),
            "error": record.get("error"),
            "fallback": record.get("fallback"),
            "started_at": record.get("started_at"),
            "ended_at": record.get("ended_at"),
            "seconds": record.get("seconds"),
        }
        with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, default=_json_default) + "\n")
        self.records.append(payload)
        return payload

    def summary(self) -> list[dict]:
        out = []
        for record in self.records:
            assertions = record.get("assertions") or []
            out.append({
                "step_id": record["step_id"],
                "parent_step": record.get("parent_step"),
                "stage": record["stage"],
                "tool": record.get("tool"),
                "status": record.get("status"),
                "attempt_count": len(record.get("attempts") or []),
                "inputs": [item.get("path") if isinstance(item, dict) else item for item in record.get("inputs", [])],
                "outputs": [item.get("path") if isinstance(item, dict) else item for item in record.get("outputs", [])],
                "assertions_passed": sum(1 for item in assertions if item.get("ok")),
                "assertions_total": len(assertions),
                "error": record.get("error"),
                "fallback": record.get("fallback"),
            })
        return out

    def by_stage(self) -> dict:
        out: dict[str, list[str]] = {}
        for record in self.records:
            out.setdefault(record["stage"], []).append(record["step_id"])
        return out


class Stage:
    """One stage run: timing, outputs, status. Written into manifest.json."""

    def __init__(self, name: str, work: Path):
        self.name = name
        self.work = Path(work)
        self.started = time.time()
        self.inputs: list[dict] = []
        self.outputs: list[dict] = []
        self.rows_in: int | None = None
        self.rows_out: int | None = None
        self.status = "running"
        self.notes: list[str] = []

    def add_input(self, path: Path, rows: int | None = None):
        p = Path(path)
        self.inputs.append({"path": str(p), "sha256": sha256(p) if p.exists() else None, "rows": rows})

    def add_output(self, path: Path, rows: int | None = None):
        p = Path(path)
        self.outputs.append({"path": str(p), "sha256": sha256(p) if p.exists() else None, "rows": rows,
                             "bytes": p.stat().st_size if p.exists() else None})

    def finish(self, status: str = "ok", rows_out: int | None = None, note: str | None = None) -> dict:
        self.status = status
        if rows_out is not None:
            self.rows_out = rows_out
        if note:
            self.notes.append(note)
        return {
            "stage": self.name,
            "status": status,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "rows_in": self.rows_in,
            "rows_out": self.rows_out,
            "seconds": round(time.time() - self.started, 3),
            "notes": self.notes,
        }


def update_manifest(work: Path, entry: dict) -> dict:
    path = Path(work) / "manifest.json"
    manifest = read_json(path) if path.exists() else {"stages": [], "generated_by": "pipeline"}
    stages = [s for s in manifest.get("stages", []) if s["stage"] != entry["stage"]]
    stages.append(entry)
    order = ["import", "clean", "stats", "figure", "report"]
    stages.sort(key=lambda s: order.index(s["stage"]) if s["stage"] in order else 99)
    manifest["stages"] = stages
    manifest["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    write_json(path, manifest)
    return manifest


def stage_done(work: Path, stage_name: str, expected_outputs: list[Path]) -> bool:
    """A stage counts as done only when it says ok *and* its outputs still exist
    with the recorded hash. That is what makes --resume safe."""
    path = Path(work) / "manifest.json"
    if not path.exists():
        return False
    manifest = read_json(path)
    entry = next((s for s in manifest.get("stages", []) if s["stage"] == stage_name), None)
    if not entry or entry.get("status") != "ok":
        return False
    recorded = {o["path"]: o.get("sha256") for o in entry.get("outputs", [])}
    for out in expected_outputs:
        if str(out) not in recorded:
            return False
        # A deleted or truncated output means the stage is not done. Reading its hash
        # used to raise FileNotFoundError and take the resume path down with it.
        if not Path(out).exists():
            return False
        if recorded[str(out)] != sha256(out):
            return False
    return True