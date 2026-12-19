"""Shared plumbing: table IO with encoding fallback, hashing, rules, manifest rows.

Kept deliberately small. Every stage imports from here so that "how a table is
read" and "how a hash is computed" have exactly one implementation.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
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


class EmptyTableError(StructuredStageError):
    code = "E_EMPTY_TABLE"


class EncodingReadError(StructuredStageError):
    code = "E_ENCODING"


class PermissionDeniedError(StructuredStageError):
    code = "E_PERMISSION_DENIED"


class SqliteConnectionError(StructuredStageError):
    code = "E_SQLITE_CONNECTION"


class DivisionByZeroError(StructuredStageError):
    code = "E_DIVISION_BY_ZERO"


class UnsupportedChartError(StructuredStageError):
    code = "E_UNSUPPORTED_CHART"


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
    """Read CSV/TSV/XLSX/SQLite with explicit, auditable failure boundaries."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"table not found: {path}")
    try:
        raw = path.read_bytes()
    except PermissionError as exc:
        raise PermissionDeniedError(f"cannot read table '{path}': {exc}",
                                    path=str(path), stage="import", action="rejected") from exc
    except OSError as exc:
        raise PermissionDeniedError(f"cannot access table '{path}': {exc}",
                                    path=str(path), stage="import", action="rejected") from exc
    log = {"path": str(path), "sha256": sha256(path), "bytes": len(raw)}
    if path.suffix.lower() in (".sqlite", ".db", ".sqlite3"):
        conn = None
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            tables = [row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
            if not tables:
                raise SqliteConnectionError(
                    f"SQLite database '{path.name}' has no readable table",
                    path=str(path), stage="import", reason="no_tables", action="rejected")
            table = tables[0]
            df = pd.read_sql_query(f'SELECT * FROM "{table}"', conn)
            log.update(encoding="sqlite", reader="sqlite3", sqlite_table=table,
                       sqlite_tables=tables)
        except StructuredStageError:
            raise
        except Exception as exc:  # noqa: BLE001 - connection/corruption/permission
            raise SqliteConnectionError(
                f"SQLite connection failed for '{path.name}': {type(exc).__name__}: {exc}",
                path=str(path), stage="import", reason=type(exc).__name__, action="rejected") from exc
        finally:
            if conn is not None:
                conn.close()
    elif path.suffix.lower() in (".xlsx", ".xls"):
        try:
            df = pd.read_excel(path)
        except PermissionError as exc:
            raise PermissionDeniedError(f"cannot read '{path.name}': {exc}",
                                        path=str(path), stage="import", action="rejected") from exc
        except Exception as exc:  # noqa: BLE001
            raise EncodingReadError(f"could not decode workbook '{path.name}': {type(exc).__name__}: {exc}",
                                    path=str(path), stage="import", action="rejected") from exc
        log.update(encoding="binary", reader="openpyxl")
    else:
        if len(raw) == 0 or not raw.strip():
            raise EmptyTableError(f"table '{path.name}' is empty",
                                  path=str(path), stage="import", rows=0, columns=0, action="rejected")
        last = None
        df = None
        attempted = []
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            attempted.append(enc)
            try:
                df = pd.read_csv(path, sep=None, engine="python", encoding=enc)
                log.update(encoding=enc, reader="csv")
                break
            except PermissionError as exc:
                raise PermissionDeniedError(f"cannot read '{path.name}': {exc}",
                                            path=str(path), stage="import", action="rejected") from exc
            except pd.errors.EmptyDataError as exc:
                raise EmptyTableError(f"table '{path.name}' has no readable columns",
                                      path=str(path), stage="import", rows=0, columns=0, action="rejected") from exc
            except Exception as exc:  # noqa: BLE001 - try next encoding
                last = exc
        if df is None:
            binary_like = b"\x00" in raw or any(b < 9 or 13 < b < 32 for b in raw[:4096])
            if not binary_like and all(9 <= b <= 13 or 32 <= b <= 255 for b in raw[:4096]):
                try:
                    df = pd.read_csv(path, sep=None, engine="python", encoding="latin-1")
                    log.update(encoding="latin-1-fallback", reader="csv")
                except Exception as exc:  # noqa: BLE001
                    last = exc
                    df = None
        if df is None:
            raise EncodingReadError(
                f"could not decode table '{path.name}' with {attempted}: {last}",
                path=str(path), stage="import", attempted_encodings=attempted,
                bytes=len(raw), reason=type(last).__name__ if last else "decode_failed",
                action="rejected") from last
    if nulls:
        df = df.replace({v: np.nan for v in nulls})
    if df is None or len(df.columns) == 0 or len(df) == 0:
        raise EmptyTableError(f"table '{path.name}' has no data rows",
                              path=str(path), stage="import",
                              rows=int(len(df)) if df is not None else 0,
                              columns=int(len(df.columns)) if df is not None else 0, action="rejected")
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