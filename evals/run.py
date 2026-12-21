"""Eval harness.

Run:  PYTHONPATH=src python3 evals/run.py
      PYTHONPATH=src python3 evals/run.py --case r03
      PYTHONPATH=src python3 evals/run.py --json

Every case drives the real ``ShipwrightCore``. Nothing is mocked at the business
layer — only the App Store Connect transport is fake, and it is fake in the
annoying ways: 429s, dead networks, expired keys, builds stuck in processing.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from fake_asc import FakeASC

from shipwright.asc.fixtures import default_state
from shipwright.core import ShipwrightCore
from shipwright.errors import ShipwrightError, exit_code_for
from shipwright.logging import EventLog
from shipwright.policy import Policy

CASES = Path(__file__).resolve().parent / "cases.json"
REPORT = Path(__file__).resolve().parent / "report.json"


def _placeholders() -> dict:
    state = default_state()
    app0 = state["apps"][0]["id"]
    return {
        "APP0": app0,
        "APP1": state["apps"][1]["id"],
        "APP_404": "app-does-not-exist",
        "BUILD0": state["builds"][app0][0]["attributes"]["version"],
        "BUILD1": state["builds"][app0][1]["attributes"]["version"],
        "BUILD_INVALID": state["builds"][app0][2]["attributes"]["version"],
    }


def _resolve(value, table: dict):
    if isinstance(value, str):
        return table.get(value, value)
    if isinstance(value, list):
        return [_resolve(v, table) for v in value]
    if isinstance(value, dict):
        return {k: _resolve(v, table) for k, v in value.items()}
    return value


def _probe_secrets(core: ShipwrightCore, args: dict) -> dict:
    core.log.emit(
        "probe",
        api_key="super-secret-key-id",
        note="key follows -----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
        note2="auth eyJhbGciOiJFUzI1NiJ9.eyJpc3MiOiJhYmMiLCJleHAiOjF9.abcdefgh12345678",
    )
    return {"ok": True}


ACTIONS = {
    "list_apps": lambda core, args: core.list_apps(),
    "list_builds": lambda core, args: core.list_builds(args["app_id"], args.get("limit", 5)),
    "prepare_release": lambda core, args: core.prepare_release(**args).to_dict(),
    "apply_release": lambda core, args: core.apply_release(**args),
    "submit_for_review": lambda core, args: core.submit_for_review(**args),
    "get_review_status": lambda core, args: core.get_review_status(**args),
    "wait_for_build": lambda core, args: core.wait_for_build(**args),
    "probe_secrets": _probe_secrets,
}


def run_case(case: dict, table: dict) -> dict:
    setup = case.get("setup", {})
    policy = Policy(poll_interval_s=0.01, **{"allow_write": False, "require_confirmation": True, **setup.get("policy", {})})
    fake = FakeASC(flags=setup.get("flags", {}))
    log = EventLog()
    core = ShipwrightCore(fake, policy=policy, log=log, sleep=lambda _s: None, rng=random.Random(7))

    outcome = "ok"
    result = None
    error: ShipwrightError | None = None
    started = time.perf_counter()

    for step in case["do"]:
        action = step["action"]
        args = _resolve(step.get("args", {}), table)
        try:
            result = ACTIONS[action](core, args)
        except ShipwrightError as exc:
            outcome = f"error:{type(exc).__name__}"
            error = exc
            break
        except Exception as exc:  # noqa: BLE001 - a bug, not a behaviour
            outcome = f"crash:{type(exc).__name__}"
            error = exc  # type: ignore[assignment]
            result = {"traceback": traceback.format_exc(limit=3)}
            break

    duration = time.perf_counter() - started
    failures = _check(case.get("expect", {}), outcome, result, error, fake, core, log)

    return {
        "id": case["id"],
        "name": case["name"],
        "group": case["group"],
        "outcome": outcome,
        "passed": not failures,
        "failures": failures,
        "duration_ms": round(duration * 1000, 2),
        "requests": fake.count(),
        "writes": fake.write_count,
        "retries": core.counters["retries"],
    }


def _check(expect, outcome, result, error, fake: FakeASC, core, log: EventLog) -> list[str]:
    failures: list[str] = []

    if "outcome" in expect and outcome != expect["outcome"]:
        detail = f" ({error.message})" if isinstance(error, ShipwrightError) else ""
        failures.append(f"outcome {outcome!r} != {expect['outcome']!r}{detail}")

    if "writes" in expect and fake.write_count != expect["writes"]:
        failures.append(f"writes {fake.write_count} != {expect['writes']}")
    if "recorded_submissions" in expect:
        recorded = len(fake.state["submissions"])
        if recorded != expect["recorded_submissions"]:
            failures.append(f"recorded submissions {recorded} != {expect['recorded_submissions']}")
    if "requests" in expect and fake.count() != expect["requests"]:
        failures.append(f"requests {fake.count()} != {expect['requests']}")
    if "retries" in expect and core.counters["retries"] != expect["retries"]:
        failures.append(f"retries {core.counters['retries']} != {expect['retries']}")

    if "exit_code" in expect:
        actual = exit_code_for(error)
        if actual != expect["exit_code"]:
            failures.append(f"exit_code {actual} != {expect['exit_code']}")

    if "http" in expect:
        spec = expect["http"]
        actual = fake.count(spec["method"])
        if actual != spec["count"]:
            failures.append(f"{spec['method']} count {actual} != {spec['count']}")

    if "result_len" in expect:
        size = len(result) if isinstance(result, list) else len((result or {}).get("apps", []))
        if size != expect["result_len"]:
            failures.append(f"result_len {size} != {expect['result_len']}")

    if "value" in expect:
        for path, wanted in expect["value"].items():
            actual = _dig(result, path)
            if actual != wanted:
                failures.append(f"{path} == {actual!r} != {wanted!r}")

    if "error_hint_contains" in expect:
        hint = getattr(error, "hint", "") or ""
        for needle in expect["error_hint_contains"]:
            if needle.lower() not in hint.lower():
                failures.append(f"hint missing {needle!r}; got {hint!r}")

    for name in expect.get("log_contains", []):
        if name not in log.names():
            failures.append(f"log missing event {name!r}")

    for name in expect.get("log_lacks", []):
        if name in log.names():
            failures.append(f"log unexpectedly has event {name!r}")

    if "no_secret" in expect:
        dump = log.dump()
        for secret in expect["no_secret"]:
            if secret in dump:
                failures.append(f"secret leaked into log: {secret[:24]}...")

    return failures


def _dig(obj, path: str):
    current = obj
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Shipwright behavioural evals.")
    parser.add_argument("--case", help="run a single case id, e.g. g01")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    spec = json.loads(CASES.read_text(encoding="utf-8"))
    table = _placeholders()
    selected = [c for c in spec["cases"] if not args.case or c["id"] == args.case]
    if not selected:
        print(f"No case matched {args.case!r}", file=sys.stderr)
        return 2

    results = [run_case(case, table) for case in selected]
    passed = sum(1 for r in results if r["passed"])
    summary = {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "cases": results,
    }
    REPORT.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        for row in results:
            status = "PASS" if row["passed"] else "FAIL"
            print(f"[{status}] {row['id']:<4} {row['name'][:66]:<66} {row['requests']:>3} req {row['duration_ms']:>6}ms")
            for failure in row["failures"]:
                print(f"         -> {failure}")
        print()
        print(f"{passed}/{len(results)} passed")

    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
