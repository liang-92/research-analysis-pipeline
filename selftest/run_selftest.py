"""Self-test: three cases, three rounds each, plus the resume and failure branches.

Every round runs in a throw-away directory. Rounds are compared by the sha256 of
the produced artifacts, so "deterministic" here means byte-identical output, not
"looks similar".

    python selftest/run_selftest.py

Writes selftest/test_report.json and prints a one-line verdict.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASE_DIR = ROOT / "selftest" / "cases"
TMP = ROOT / "selftest" / "_tmp"
REPORT = ROOT / "selftest" / "test_report.json"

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


def run_pipeline(case: Path, out: Path, extra: list[str] | None = None) -> dict:
    command = [sys.executable, str(ROOT / "pipeline.py"), "--case", str(case), "--out", str(out)]
    command.extend(extra or [])
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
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
        text = value.replace(str(ROOT), ".").replace("\\", "/")
        return text.replace("./", "")
    if isinstance(value, list):
        return [portable_paths(item) for item in value]
    if isinstance(value, dict):
        return {key: portable_paths(item) for key, item in value.items()}
    return value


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
        rounds.append({
            "round": round_index,
            "returncode": run["returncode"],
            "status": run["result"].get("status"),
            "checkpoints": run["result"].get("checkpoints", {}).get("verdict"),
            "elapsed_seconds": run["result"].get("elapsed_seconds"),
            "hashes": stable_hashes(out, case_id),
            "checkpoint_shape": checkpoint_shape(out),
        })

    first = rounds[0]["hashes"]
    consistent = all(r["hashes"] == first for r in rounds[1:])
    shape_stable = all(r["checkpoint_shape"] == rounds[0]["checkpoint_shape"] for r in rounds[1:])
    all_ok = all(r["status"] in ("ok", "partial") for r in rounds) and all(
        r["checkpoints"] in ("pass", "not_run") for r in rounds)
    return {
        "case": case_id,
        "rounds": rounds,
        "hash_consistent": consistent,
        "checkpoints_stable": shape_stable,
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
    return {
        "case": case_id,
        "first_status": first["result"].get("status"),
        "resume_status": second["result"].get("status"),
        "first_wall_seconds": first_wall,
        "resume_wall_seconds": (second["result"].get("budget") or {}).get("wall_seconds"),
        "stage_runs_on_resume": (second["result"].get("budget") or {}).get("stage_runs"),
        "resume_skipped": "skip" in second["stdout"].lower() or "resume" in second["stdout"].lower(),
        "identical": before == after,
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
    required = ["case_id", "status", "failed_stage", "error", "stages", "completed", "skipped", "failures"]
    missing = [key for key in required if key not in payload]
    return {
        "result_json_written": result_file.exists(),
        "missing_keys": missing,
        "status": payload.get("status"),
        "failed_stage": payload.get("failed_stage"),
        "error_code": (payload.get("error") or {}).get("code"),
        "completed": payload.get("completed"),
        "skipped": payload.get("skipped"),
        "artifacts_kept": bool(payload.get("artifacts")),
        "exit_code": run["returncode"],
        "strict_exit_code": strict["returncode"],
        "strict_result_written": strict_file.exists(),
        "document": payload if result_file.exists() else {},
        "pass": (result_file.exists() and not missing and payload.get("status") in ("failed", "partial")
                 and bool((payload.get("error") or {}).get("code"))
                 and run["returncode"] == 0
                 and strict_file.exists() and strict["returncode"] == 2),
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
    proc = subprocess.run([sys.executable, str(ROOT / "selftest" / "run_cld_counterexample.py")],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    path = ROOT / "selftest" / "cld_counterexample.json"
    payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {"verdict": payload.get("verdict"), "checks": payload.get("checks", {}), "returncode": proc.returncode}


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    results = [check_case(name) for name in CASES]
    resume = [check_resume(CASES[0]), check_resume(CASES[1])]
    failure = check_failure_branch()
    cld = check_cld()
    alias = check_alias_collision()
    verdict = "pass" if all(r["reproducible"] for r in results) and all(r["identical"] for r in resume) \
        and failure["pass"] and cld["verdict"] == "pass" and alias["pass"] else "fail"
    report = {
        "verdict": verdict,
        "rounds_per_case": ROUNDS,
        "python": sys.version.split()[0],
        "cases": results,
        "resume": resume,
        "failure_branch": failure,
        "cld_non_transitive": cld,
        "alias_collision": alias,
    }
    REPORT.write_text(json.dumps(portable_paths(report), ensure_ascii=False, indent=2), encoding="utf-8")
    for item in results:
        print(f"[selftest] {item['case']:<7} rounds={len(item['rounds'])} "
              f"hash_consistent={item['hash_consistent']} reproducible={item['reproducible']}")
    print(f"[selftest] resume identical={[r['identical'] for r in resume]} "
          f"failure_branch={failure['pass']} alias_key={alias['key']}")
    print(f"[selftest] verdict={verdict} -> {REPORT.relative_to(ROOT)}")
    return 0 if verdict == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())