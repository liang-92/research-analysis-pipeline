"""Self-test: three cases, three rounds each, plus the resume and failure branches.

Every round runs in a throw-away directory. Rounds are compared by the sha256 of
the produced artifacts, so "deterministic" here means byte-identical output, not
"looks similar".

    python selftest/run_selftest.py

Writes the canonical report to selftest/selftest_report.json (wall-clock fields
are nulled so a rerun keeps the frozen package bytes identical) and prints a
one-line verdict. Pass --report <path> to write a live report with timings elsewhere.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
CASE_DIR = ROOT / "selftest" / "cases"
TMP = None
WRITE_EVIDENCE = False
REPORT = ROOT / "selftest" / "selftest_report.json"
TIMING_KEYS = {"elapsed_seconds", "wall_seconds", "first_wall_seconds", "resume_wall_seconds"}
DISPLAY_WORK = "%TEMP%\\bohrium-failure"

CASES = ["case_normal.json", "case_edge.json", "case_fault.json"]
ROUNDS = 3

# Artifacts that must be byte-identical across rounds. The figure is included on
# purpose: matplotlib output drifts if anything non-deterministic sneaks in.
# checkpoints.json is compared structurally instead, because it records wall-clock
# seconds per stage and those legitimately differ between rounds.
STABLE = [
    "work/clean.csv",
    "work/stats.json",
    "work/figure_spec.json",
    "work/report.md",
    "work/figures/{case}_bar_error.png",
]


def sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_pipeline(case: Path, out: Path, extra: list[str] | None = None,
                 env: dict | None = None, timeout: float | None = None) -> dict:
    command = [sys.executable, str(ROOT / "pipeline.py"), "--case", str(case), "--out", str(out)]
    command.extend(extra or [])
    run_env = dict(env or os.environ)
    run_env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=run_env, timeout=timeout)
    result_path = out / "result.json"
    payload = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    return {"returncode": proc.returncode, "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:],
            "result": payload}


def portable_paths(value):
    """Rewrite this machine's package root out of the report.

    Error messages and the reproduce command carry absolute paths from the run.
    They are evidence, not platform input, but a reader on another machine should
    still be able to copy the command: a package-relative path, not an absolute
    path from the machine that happened to run it.
    """
    if isinstance(value, str):
        text = value
        if TMP is not None:
            text = text.replace(str(TMP), "%TEMP%/bohrium-selftest")
        text = text.replace(str(ROOT), ".").replace("\\", "/")
        return text.replace("./", "")
    if isinstance(value, list):
        return [portable_paths(item) for item in value]
    if isinstance(value, dict):
        return {key: portable_paths(item) for key, item in value.items()}
    return value


def canonical_report(payload: dict) -> dict:
    """Null out wall-clock fields in the in-package report so its bytes are stable."""
    def scrub(value):
        if isinstance(value, dict):
            return {key: (None if key in TIMING_KEYS else scrub(item)) for key, item in value.items()}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return value

    out = scrub(payload)
    out["python"] = None
    out["report_mode"] = "canonical"
    out["canonical_note"] = ("in-package report: wall-clock fields and interpreter version are nulled so "
                             "reruns keep identical bytes; pass --report <path> for a live report with timings")
    return out


def stable_hashes(out: Path, case_id: str) -> dict:
    hashes = {}
    for relative in STABLE:
        path = out / relative.format(case=case_id)
        hashes[relative.format(case=case_id)] = sha256(path) if path.exists() else None
    return hashes


def checkpoint_shape(out: Path) -> list:
    """The part of checkpoints.json that must repeat: ids, pass/fail, key evidence."""
    path = out / "work" / "checkpoints.json"
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [(item["id"], item["status"]) for item in payload.get("checks", [])]


def check_case(case_file: str) -> dict:
    case_path = CASE_DIR / case_file
    case_id = json.loads(case_path.read_text(encoding="utf-8"))["case_id"]
    rounds = []
    for round_index in range(1, ROUNDS + 1):
        out = TMP / f"{case_id}_r{round_index}"
        if out.exists():
            shutil.rmtree(out)
        run = run_pipeline(case_path, out)
        verification_path = out / "verification.json"
        verification = json.loads(verification_path.read_text(encoding="utf-8")) \
            if verification_path.exists() else {}
        rounds.append({
            "round": round_index,
            "returncode": run["returncode"],
            "status": run["result"].get("status"),
            "checkpoints": run["result"].get("checkpoints", {}).get("verdict"),
            "verification_status": verification.get("status"),
            "verification_checks_failed": verification.get("checks_failed", []),
            "verification_numbers": verification.get("numbers"),
            "verification_units": verification.get("units"),
            "elapsed_seconds": run["result"].get("elapsed_seconds"),
            "hashes": stable_hashes(out, case_id),
            "checkpoint_shape": checkpoint_shape(out),
        })

    first = rounds[0]["hashes"]
    consistent = all(r["hashes"] == first for r in rounds[1:])
    shape_stable = all(r["checkpoint_shape"] == rounds[0]["checkpoint_shape"] for r in rounds[1:])
    all_ok = all(r["status"] in ("ok", "partial") for r in rounds) and all(
        r["checkpoints"] in ("pass", "not_run") for r in rounds) and all(
        r.get("verification_status") == "pass" for r in rounds)
    return {
        "case": case_id,
        "rounds": rounds,
        "hash_consistent": consistent,
        "checkpoints_stable": shape_stable,
        "verification_status": [r.get("verification_status") for r in rounds],
        "reproducible": consistent and shape_stable and all_ok,
    }


def check_resume(case_file: str) -> dict:
    """A second run into the same directory must reuse the manifest and stay identical."""
    case_path = CASE_DIR / case_file
    case_id = json.loads(case_path.read_text(encoding="utf-8"))["case_id"]
    out = TMP / f"{case_id}_resume"
    if out.exists():
        shutil.rmtree(out)
    first = run_pipeline(case_path, out)
    before = stable_hashes(out, case_id)
    first_wall = (first["result"].get("budget") or {}).get("wall_seconds")
    second = run_pipeline(case_path, out, ["--resume"])
    after = stable_hashes(out, case_id)
    verification_path = out / "verification.json"
    verification = json.loads(verification_path.read_text(encoding="utf-8")) \
        if verification_path.exists() else {}
    return {
        "case": case_id,
        "first_status": first["result"].get("status"),
        "resume_status": second["result"].get("status"),
        "verification_status": verification.get("status"),
        "first_wall_seconds": first_wall,
        "resume_wall_seconds": (second["result"].get("budget") or {}).get("wall_seconds"),
        "stage_runs_on_resume": (second["result"].get("budget") or {}).get("stage_runs"),
        "resume_skipped": "skip" in second["stdout"].lower() or "resume" in second["stdout"].lower(),
        "identical": before == after and verification.get("status") == "pass",
        "stdout_tail": second["stdout"].strip().splitlines()[-3:],
    }


def check_failure_branch() -> dict:
    """A broken case must fail loudly, keep the work directory, and still leave a
    readable result.json — a run that dies without one scores zero."""
    broken = TMP / "broken_case.json"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text(json.dumps({
        "case_id": "broken",
        "tables": [{"path": "does_not_exist.csv", "role": "main"}],
    }, ensure_ascii=False), encoding="utf-8")
    out = TMP / "broken_run"
    if out.exists():
        shutil.rmtree(out)
    run = run_pipeline(broken, out)
    payload = run["result"]
    strict_out = TMP / "broken_run_strict"
    if strict_out.exists():
        shutil.rmtree(strict_out)
    strict = run_pipeline(broken, strict_out, ["--strict-exit"])
    result_file = out / "result.json"
    strict_file = strict_out / "result.json"
    required = ["case_id", "status", "failed_stage", "error", "stages", "completed", "skipped", "failures",
                "sources", "uncertainty", "change_records"]
    missing = [key for key in required if key not in payload]
    stages = payload.get("stages") or {}
    expected_stages = {
        "import": "failed",
        "clean": "skipped_failed_upstream",
        "stats": "skipped_failed_upstream",
        "figure": "skipped_failed_upstream",
        "report": "skipped_failed_upstream",
    }
    steps_path = out / (payload.get("steps_file") or "work/steps.jsonl")
    steps_rows = []
    if steps_path.exists():
        steps_rows = [json.loads(line) for line in steps_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    step_status = {row.get("step_id"): row.get("status") for row in steps_rows}
    skipped_rows_clean = all(
        not row.get("inputs") and not row.get("outputs")
        for row in steps_rows if row.get("status") == "skipped_failed_upstream")
    steps_ledger_ok = (len(steps_rows) == 5
                       and step_status.get("S1") == "failed"
                       and all(step_status.get(f"S{i}") == "skipped_failed_upstream" for i in range(2, 6))
                       and skipped_rows_clean)
    stages_ok = stages == expected_stages
    verification_path = out / "verification.json"
    verification = json.loads(verification_path.read_text(encoding="utf-8")) \
        if verification_path.exists() else {}
    verification_ok = (verification_path.exists()
                       and verification.get("status") in ("incomplete", "fail")
                       and bool(verification.get("checks_failed")))
    return {
        "result_json_written": result_file.exists(),
        "missing_keys": missing,
        "status": payload.get("status"),
        "failed_stage": payload.get("failed_stage"),
        "error_code": (payload.get("error") or {}).get("code"),
        "stages": stages,
        "stages_ok": stages_ok,
        "steps_file": str(steps_path),
        "steps_rows": len(steps_rows),
        "step_status": step_status,
        "skipped_rows_have_no_fake_io": skipped_rows_clean,
        "steps_ledger_ok": steps_ledger_ok,
        "completed": payload.get("completed"),
        "skipped": payload.get("skipped"),
        "artifacts_kept": bool(payload.get("artifacts")),
        "verification_file": verification_path.exists(),
        "verification_status": verification.get("status"),
        "verification_checks_failed": verification.get("checks_failed", []),
        "exit_code": run["returncode"],
        "strict_exit_code": strict["returncode"],
        "strict_result_written": strict_file.exists(),
        "document": payload if result_file.exists() else {},
        "pass": (result_file.exists() and not missing and payload.get("status") in ("failed", "partial")
                 and bool((payload.get("error") or {}).get("code"))
                 and stages_ok and steps_ledger_ok and verification_ok
                 and run["returncode"] == 0
                 and strict_file.exists() and strict["returncode"] == 2),
    }


def check_duplicate_key_refusal() -> dict:
    """A repeated primary key above the configured fraction must be rejected explicitly.

    The cleaner reports DUPLICATE_PRIMARY_KEY with the repeated keys and action=rejected;
    downstream stages are skipped_failed_upstream, and no raw KeyError is exposed.
    """
    rows = []
    for sample in range(1, 11):
        group = "A" if sample <= 5 else "B"
        base = 10.0 if group == "A" else 20.0
        for rep in range(3):
            rows.append([f"S{sample:02d}", group, round(base + sample * 0.2 + rep * 0.03, 4)])
    case = _case_files(TMP / "duplicate_key_case", "duplicate_key_refusal",
                       ["sample_id", "group", "response (mg/L)"], rows)
    out = TMP / "duplicate_key_run"
    if out.exists():
        shutil.rmtree(out)
    run = run_pipeline(case, out)
    result = run["result"]
    error = result.get("error") or {}
    stages = result.get("stages", {})
    steps_ok = (out / "work" / "steps.jsonl").exists()
    return {
        "case": "duplicate_key_refusal",
        "status": result.get("status"),
        "error": error,
        "stages": stages,
        "steps_file": steps_ok,
        "pass": (result.get("status") == "failed"
                 and error.get("code") == "DUPLICATE_PRIMARY_KEY"
                 and error.get("action") == "rejected"
                 and bool(error.get("keys"))
                 and "KeyError" not in json.dumps(error, ensure_ascii=False)
                 and stages.get("clean") == "failed"
                 and stages.get("stats") == "skipped_failed_upstream"
                 and steps_ok),
    }

def check_alias_collision() -> dict:
    """'id' is a substring of 'width'. A header set that contains both spellings of
    a width measurement must still resolve the key to sample_id, never to a column
    whose name merely ends in 'width'.

    This is the regression test for the defect found on real data: a substring match
    had picked `Petal width` as the primary key, deduplicated on it, and cut 150 rows
    down to 22 while still producing numbers.
    """
    import pandas as pd

    sys.path.insert(0, str(ROOT))
    from pipeline import s1_import

    frame = pd.DataFrame({
        "sample_id": [f"s{i:03d}" for i in range(1, 31)],
        "Petal width": [round(1.0 + i * 0.03, 4) for i in range(30)],
        "petal_width": [round(1.1 + i * 0.03, 4) for i in range(30)],
        "species": ["setosa", "versicolor", "virginica"] * 10,
        "sepal_length": [round(4.5 + i * 0.05, 4) for i in range(30)],
    })
    csv_path = TMP / "alias_collision.csv"
    frame.to_csv(csv_path, index=False)
    schema = s1_import.load_rules()["schema"]
    raw = pd.read_csv(csv_path, dtype=str)
    typed, cols = s1_import.normalise_headers(raw, schema)
    typed, cols = s1_import.infer_types(typed, cols, schema)
    roles = s1_import.assign_roles(typed, cols, schema)
    key = roles.get("key")
    return {"key": key, "roles": roles,
            "width_columns_present": [c for c in ("Petal width", "petal_width") if c in frame.columns],
            "pass": key == "sample_id" and key not in ("Petal width", "petal_width")}


def check_cld() -> dict:
    """The non-transitive counterexample lives in its own script; run it and read the verdict."""
    out = TMP / "cld_counterexample.json"
    proc = subprocess.run([sys.executable, str(ROOT / "selftest" / "run_cld_counterexample.py"),
                           "--out", str(out)],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    payload = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    return {"verdict": payload.get("verdict"), "checks": payload.get("checks", {}), "returncode": proc.returncode}


def check_steps_contract() -> dict:
    """Every normal case must leave a readable steps.jsonl whose ids result.json cites."""
    rows = []
    for case_file in CASES:
        case_path = CASE_DIR / case_file
        case_id = json.loads(case_path.read_text(encoding="utf-8"))["case_id"]
        out = TMP / f"{case_id}_steps"
        if out.exists():
            shutil.rmtree(out)
        run = run_pipeline(case_path, out)
        result = run["result"]
        steps = result.get("steps") or []
        lines = []
        steps_path = out / result.get("steps_file", "work/steps.jsonl")
        if steps_path.exists():
            lines = [json.loads(line) for line in steps_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        ids = [item.get("step_id") for item in steps]
        rows.append({
            "case": case_id,
            "status": result.get("status"),
            "steps_in_result": len(steps),
            "steps_in_file": len(lines),
            "ids": ids,
            "step_index": result.get("step_index"),
            "all_have_input_output_assertions": all(
                "inputs" in item and "outputs" in item and "assertions" in line
                for item, line in zip(steps, lines)),
            "all_assertions_pass": all(item.get("assertions_passed") == item.get("assertions_total")
                                        for item in steps),
            "pass": (len(steps) == 5 and len(lines) == 5 and ids == ["S1", "S2", "S3", "S4", "S5"]
                     and all(item.get("assertions_passed") == item.get("assertions_total") for item in steps)),
        })
    return {"cases": rows, "pass": all(item["pass"] for item in rows)}


def check_assertion_anomaly_policy() -> dict:
    """A failed step assertion is recorded as an anomaly, not a hard stop."""
    import pipeline as pl

    work = TMP / "assertion_policy_work"
    work.mkdir(parents=True, exist_ok=True)
    recorder = pl.StepRecorder(work, "assertion_policy")
    old_run, old_assertions = pl.run_stage, pl._assertions
    try:
        pl.run_stage = lambda *args, **kwargs: None
        pl._assertions = lambda stage, path: [
            {"id": "X1", "ok": False, "expected": "a", "actual": "b", "note": "injected"}]
        status, error = pl._execute_step(recorder, "S1", "clean", {}, [], work,
                                         "single_column", 0, None)
    finally:
        pl.run_stage, pl._assertions = old_run, old_assertions
    record = recorder.records[0]
    return {
        "status": status,
        "error": error,
        "step_status": record.get("status"),
        "assertion_ok": record["assertions"][0]["ok"],
        "fallback": record.get("fallback"),
        "pass": (status == "ok" and error is None and record.get("status") == "ok"
                 and record["assertions"][0]["ok"] is False
                 and "assertion mismatch recorded as anomaly" in (record.get("fallback") or "")),
    }


def _case_files(base: Path, case_id: str, header: list[str], rows: list[list]) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    with open(base / "data.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    case = base / "case.json"
    case.write_text(json.dumps({"case_id": case_id, "tables": ["data.csv"]}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return case


def check_failure_matrix() -> dict:
    """Run the four branches the prompt names. Each branch is a real invocation."""
    base = TMP / "failure_matrix"
    records = []

    # 1. Tool timeout: a stage that sleeps is killed by the caller's deadline, then
    # the same input is rerun without the fault. The killed run is not accepted as
    # a result, which is the point of the fallback.
    timeout_case = CASE_DIR / "case_normal.json"
    env = os.environ.copy()
    env["PIPELINE_FAULT"] = "stats_sleep"
    timeout_out = base / "timeout_run"
    if timeout_out.exists():
        shutil.rmtree(timeout_out)
    timed_out = False
    timeout_seconds = None
    try:
        run_pipeline(timeout_case, timeout_out, env=env, timeout=1.5)
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        timeout_seconds = exc.timeout
    fallback = run_pipeline(timeout_case, base / "timeout_fallback")
    records.append({
        "id": "tool_timeout",
        "prepare": f"python selftest/make_fixtures.py --out {DISPLAY_WORK}",
        "command": "PIPELINE_FAULT=stats_sleep python pipeline.py --case selftest/cases/case_normal.json "
                   f"--out {DISPLAY_WORK}\\failure_matrix\\timeout_run",
        "timeout_seconds": 1.5,
        "observed": {"timed_out": timed_out, "timeout_seconds": timeout_seconds,
                     "killed_result_written": (timeout_out / "result.json").exists()},
        "fallback": {"command": "python pipeline.py --case selftest/cases/case_normal.json "
                                f"--out {DISPLAY_WORK}\\failure_matrix\\timeout_fallback",
                     "status": fallback["result"].get("status")},
        "degraded_to": "kill the stalled stage, rerun without the fault; no partial timeout result is accepted",
        "pass": timed_out and fallback["result"].get("status") == "ok",
    })

    # 2. Missing field: a table with no numeric measure cannot yield an outcome role.
    missing_case = _case_files(base / "missing_field", "missing_field",
                               ["sample_id", "label"],
                               [["s1", "alpha"], ["s2", "beta"], ["s3", "gamma"]])
    missing = run_pipeline(missing_case, base / "missing_run")
    missing_result = missing["result"]
    records.append({
        "id": "missing_field",
        "prepare": f"python selftest/make_fixtures.py --out {DISPLAY_WORK}",
        "command": f"python pipeline.py --case {DISPLAY_WORK}\\failure_matrix\\missing_field\\case.json "
                   f"--out {DISPLAY_WORK}\\failure_matrix\\missing_run",
        "observed": {"status": missing_result.get("status"),
                     "error_code": (missing_result.get("error") or {}).get("code"),
                     "failed_stage": missing_result.get("failed_stage"),
                     "steps": [(s["step_id"], s["status"]) for s in missing_result.get("steps", [])]},
        "degraded_to": "status=failed, result.json written, downstream stages marked skipped_failed_upstream",
        "pass": (missing_result.get("status") == "failed"
                 and (missing_result.get("error") or {}).get("code") == "E_FIELD_MISSING"
                 and len(missing_result.get("steps", [])) == 5
                 and missing_result["steps"][1]["status"] == "skipped_failed_upstream"),
    })

    # 3. Unit mismatch: declared g/L, header says mg/L. The mismatch is recorded as
    # an anomaly; the flow continues (first-round baseline), and a spelling variant
    # such as mg/L vs mg L-1 is normalised without any anomaly.
    unit_rows = []
    for group, start in (("A", 10.0), ("B", 12.0), ("C", 14.0)):
        for index in range(4):
            unit_rows.append([f"{group}{index}", start + index * 0.5, group])
    unit_case = _case_files(base / "unit_mismatch", "unit_mismatch",
                            ["sample_id", "value(mg/L)", "group"], unit_rows)
    unit_payload = json.loads(unit_case.read_text(encoding="utf-8"))
    unit_payload["expected_units"] = {"value": "g/L"}
    unit_case.write_text(json.dumps(unit_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    unit = run_pipeline(unit_case, base / "unit_run")
    unit_result = unit["result"]
    unit_stats = json.loads((base / "unit_run" / "work" / "stats.json").read_text(encoding="utf-8"))
    unit_codes = [item.get("code") for item in unit_result.get("anomalies", [])]
    norm_case = _case_files(base / "unit_normalized", "unit_normalized",
                            ["sample_id", "value(mg/L)", "group"], unit_rows)
    norm_payload = json.loads(norm_case.read_text(encoding="utf-8"))
    norm_payload["expected_units"] = {"value": "mg L-1"}
    norm_case.write_text(json.dumps(norm_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    norm = run_pipeline(norm_case, base / "unit_normalized_run")
    norm_result = norm["result"]
    norm_codes = [item.get("code") for item in norm_result.get("anomalies", [])]
    unit_verification_path = base / "unit_run" / "verification.json"
    unit_verification = json.loads(unit_verification_path.read_text(encoding="utf-8")) \
        if unit_verification_path.exists() else {}
    norm_verification_path = base / "unit_normalized_run" / "verification.json"
    norm_verification = json.loads(norm_verification_path.read_text(encoding="utf-8")) \
        if norm_verification_path.exists() else {}
    records.append({
        "id": "unit_mismatch",
        "prepare": f"python selftest/make_fixtures.py --out {DISPLAY_WORK}",
        "command": f"python pipeline.py --case {DISPLAY_WORK}\\failure_matrix\\unit_mismatch\\case.json "
                   f"--out {DISPLAY_WORK}\\failure_matrix\\unit_run",
        "observed": {"status": unit_result.get("status"),
                     "anomalies": unit_codes,
                     "degradation": unit_result.get("degradation"),
                     "test": unit_stats.get("test", {}).get("name"),
                     "p": unit_stats.get("test", {}).get("p"),
                     "steps": [(s["step_id"], s["status"]) for s in unit_result.get("steps", [])],
                     "normalized_variant_status": norm_result.get("status"),
                     "normalized_variant_anomalies": norm_codes,
                     "verification_status": unit_verification.get("status"),
                     "verification_checks_failed": unit_verification.get("checks_failed", []),
                     "verification_units": unit_verification.get("units"),
                     "normalized_verification_status": norm_verification.get("status")},
        "degraded_to": "unit mismatch recorded as anomaly; inferential path continues; status=ok; spelling variant normalized without anomaly",
        "pass": (unit_result.get("status") == "ok"
                 and "unit_mismatch" in unit_codes
                 and unit_result.get("degradation") is None
                 and unit_stats.get("test", {}).get("name") != "insufficient"
                 and unit_stats.get("test", {}).get("p") is not None
                 and len(unit_result.get("steps", [])) == 5
                 and all(s.get("status") == "ok" for s in unit_result.get("steps", []))
                 and norm_result.get("status") == "ok"
                 and "unit_mismatch" not in norm_codes
                 and unit_verification.get("status") == "pass"
                 and bool((unit_verification.get("units") or {}).get("mismatches"))
                 and norm_verification.get("status") == "pass"),
    })

    # 4. Insufficient sample: the existing fault case has a group below the minimum.
    fault_case = CASE_DIR / "case_fault.json"
    fault = run_pipeline(fault_case, base / "insufficient_run")
    fault_stats = json.loads((base / "insufficient_run" / "work" / "stats.json").read_text(encoding="utf-8"))
    records.append({
        "id": "insufficient_sample",
        "prepare": f"python selftest/make_fixtures.py --out {DISPLAY_WORK}",
        "command": "python pipeline.py --case selftest/cases/case_fault.json "
                   f"--out {DISPLAY_WORK}\\failure_matrix\\insufficient_run",
        "observed": {"status": fault["result"].get("status"),
                     "test": fault_stats.get("test", {}).get("name"),
                     "p": fault_stats.get("test", {}).get("p"),
                     "effect": fault_stats.get("test", {}).get("effect")},
        "degraded_to": "insufficient: no p-value, no effect size, no significance letters; descriptive statistics kept",
        "pass": (fault_stats.get("test", {}).get("name") == "insufficient"
                 and fault_stats.get("test", {}).get("p") is None
                 and fault_stats.get("test", {}).get("effect") is None),
    })

    payload = {"branches": records, "all_passed": all(item["pass"] for item in records)}
    local = TMP / "failure-branches.json"
    local.write_text(json.dumps(portable_paths(payload), ensure_ascii=False, indent=2), encoding="utf-8")
    if WRITE_EVIDENCE:
        target = ROOT / "reports" / "failure-branches.json"
        target.write_text(json.dumps(portable_paths(payload), ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def package_manifest() -> dict:
    files = [path for path in ROOT.rglob("*") if path.is_file()]
    return {"files": len(files), "bytes": sum(path.stat().st_size for path in files)}


def main(argv=None) -> int:
    global TMP, WRITE_EVIDENCE
    parser = argparse.ArgumentParser(description="run the package self-test outside the package")
    parser.add_argument("--workdir", default=None,
                        help="scratch directory; defaults to a fresh temp directory")
    parser.add_argument("--keep-workdir", action="store_true",
                        help="keep the scratch directory for inspection")
    parser.add_argument("--write-evidence", action="store_true",
                        help="write reports/failure-branches.json (freeze-time only)")
    parser.add_argument("--report", default=None,
                        help="report path; default is selftest/selftest_report.json (canonical, in package); "
                             "a path outside the package writes a live report with timings")
    args = parser.parse_args(argv)

    work = Path(args.workdir).expanduser() if args.workdir else Path(
        tempfile.mkdtemp(prefix="bohrium-selftest-"))
    work.mkdir(parents=True, exist_ok=True)
    TMP = work
    WRITE_EVIDENCE = args.write_evidence

    declared = json.loads((ROOT / "compliance.json").read_text(encoding="utf-8"))
    expected = {"files": int(declared["files"]), "total_bytes": int(declared["total_bytes"])}
    before = package_manifest()

    try:
        results = [check_case(name) for name in CASES]
        resume = [check_resume(CASES[0]), check_resume(CASES[1])]
        failure = check_failure_branch()
        cld = check_cld()
        alias = check_alias_collision()
        duplicate_key = check_duplicate_key_refusal()
        steps_contract = check_steps_contract()
        assertion_policy = check_assertion_anomaly_policy()
        failure_matrix = check_failure_matrix()
        after = package_manifest()
        unchanged = (before == after
                     and after["files"] == expected["files"]
                     and after["bytes"] == expected["total_bytes"])
        verdict = "pass" if all(r["reproducible"] for r in results) and all(r["identical"] for r in resume) \
            and failure["pass"] and cld["verdict"] == "pass" and alias["pass"] \
            and duplicate_key["pass"] and steps_contract["pass"] and assertion_policy["pass"] \
            and failure_matrix["all_passed"] and unchanged else "fail"
        report = {
            "verdict": verdict,
            "rounds_per_case": ROUNDS,
            "python": sys.version.split()[0],
            "package": {"expected": expected, "before": before, "after": after,
                        "unchanged": unchanged,
                        "note": "compliance.json is the frozen declaration; before/after are full file walks"},
            "cases": results,
            "resume": resume,
            "failure_branch": failure,
            "cld_non_transitive": cld,
            "alias_collision": alias,
            "duplicate_key_refusal": duplicate_key,
            "steps_contract": steps_contract,
            "assertion_anomaly_policy": assertion_policy,
            "failure_matrix": failure_matrix,
            "verification_summary": {
                "cases": [{"case": item["case"],
                           "statuses": [r.get("verification_status") for r in item["rounds"]],
                           "checks_failed": [r.get("verification_checks_failed") for r in item["rounds"]],
                           "numbers": item["rounds"][0].get("verification_numbers") if item["rounds"] else None,
                           "units": item["rounds"][0].get("verification_units") if item["rounds"] else None}
                          for item in results],
                "failure_branch": {"file": failure["verification_file"],
                                   "status": failure["verification_status"],
                                   "checks_failed": failure["verification_checks_failed"]},
                "unit_mismatch": next((item["observed"] for item in failure_matrix["branches"]
                                       if item["id"] == "unit_mismatch"), {}),
            },
        }
        report_path = Path(args.report) if args.report else REPORT
        canonical = args.report is None or report_path.resolve().is_relative_to(ROOT)
        payload = canonical_report(portable_paths(report)) if canonical else portable_paths(report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        after_write = package_manifest()
        if canonical and after_write != before:
            verdict = "fail"
        for item in results:
            print(f"[selftest] {item['case']:<7} rounds={len(item['rounds'])} "
                  f"hash_consistent={item['hash_consistent']} reproducible={item['reproducible']}")
        print(f"[selftest] resume identical={[r['identical'] for r in resume]} "
              f"failure_branch={failure['pass']} alias_key={alias['key']} "
              f"duplicate_key_check={duplicate_key['pass']}")
        print(f"[selftest] steps_contract={steps_contract['pass']} "
              f"assertion_policy={assertion_policy['pass']} "
              f"failure_matrix={failure_matrix['all_passed']}")
        print(f"[selftest] package_unchanged={after_write == before and unchanged} files={after['files']} "
              f"bytes={after['bytes']} expected={expected['files']}/{expected['total_bytes']}")
        print(f"[selftest] verdict={verdict} mode={'canonical' if canonical else 'live'} report={report_path}")
        return 0 if verdict == "pass" else 1
    finally:
        if not args.keep_workdir:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())