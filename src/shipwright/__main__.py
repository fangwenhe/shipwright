"""CLI: ``shipwright demo`` shows the whole flow offline in about ten seconds."""

from __future__ import annotations

import argparse
import json
import sys

from .config import Config
from .errors import ConfirmationRequired, NotFound, PolicyDenied, ShipwrightError
from .logging import EventLog
from .policy import Policy

_GUARDRAIL_ERRORS = (ConfirmationRequired, PolicyDenied)


def _demo() -> int:
    config = Config(dry_run=True, policy=Policy(allow_write=True, require_confirmation=True))
    log = EventLog()
    core = config.build_core(log=log, sleep=lambda _s: None)

    print(config.describe())
    print()
    apps = core.list_apps()
    print(f"Apps found: {len(apps)}")
    for app in apps:
        print(f"  - {app['name']:<12} {app['bundle_id']:<28} {app['id']}")
    app = apps[0]

    print()
    print(core.get_review_status(app["id"])["summary"])

    print()
    notes = "Faster scoring on older devices; 30% smaller download."
    plan = core.prepare_release(app["id"], release_notes=notes)
    print(plan.summary())

    print()
    print("--- Now pretend an over-eager model tries to write without asking ---")
    try:
        core.apply_release(app["id"], confirm=False)
    except ShipwrightError as exc:
        print(json.dumps(exc.to_dict(), indent=2))

    print()
    print("--- The user says yes ---")
    print(json.dumps(core.apply_release(app["id"], release_notes=notes, confirm=True), indent=2))

    print()
    print("--- Same call again: idempotent, nothing changes ---")
    print(json.dumps(core.apply_release(app["id"], release_notes=notes, confirm=True), indent=2))

    print()
    print("Event log:")
    for event in log.events:
        print(" ", json.dumps(event, ensure_ascii=False))
    return 0


def _doctor() -> int:
    config = Config.from_env()
    print(config.describe())
    if config.dry_run:
        print("backend: offline fixtures (no credentials found, or SHIPWRIGHT_DRY_RUN is set)")
        print("to go live: export ASC_KEY_ID, ASC_ISSUER_ID, ASC_PRIVATE_KEY_PATH and SHIPWRIGHT_ALLOW_WRITE=1")
    else:
        print("backend: live App Store Connect")
        apps = config.build_core().list_apps()
        print(f"reachable: yes, {len(apps)} apps visible")
    return 0


def _tools() -> int:
    import asyncio
    import inspect

    from .server import mcp

    manager = getattr(mcp, "_tool_manager", None)
    data = manager.get_tools() if manager is not None and hasattr(manager, "get_tools") else mcp.list_tools()
    if inspect.isawaitable(data):
        data = asyncio.run(data)
    tools = list(data.values()) if isinstance(data, dict) else list(data)
    for tool in tools:
        first_line = (tool.description or "").splitlines()[0] if tool.description else ""
        print(f"{tool.name:<20} {first_line}")
    return 0


def _serve() -> int:
    from .server import main as serve

    serve()
    return 0


# -- plan / apply, for humans and CI ---------------------------------------
def _cli_log() -> EventLog:
    """Events go to stderr so ``--json`` keeps stdout machine-readable."""
    return EventLog(sink=lambda line: print(line, file=sys.stderr))


def _add_release_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--app", "--app-id", dest="app", help="app id (default: the first visible app)")
    parser.add_argument("--build", "--build-number", dest="build", help="build number to attach")
    parser.add_argument("--version", "--marketing-version", dest="version", help="marketing version, e.g. 2.4.1")
    parser.add_argument("--notes", "--release-notes", dest="notes", help="What's New text")
    parser.add_argument("--locale", default="en-US", help="localization locale (default: en-US)")


def _add_json_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print one JSON document on stdout")


def _app_id(core, app_id: str | None) -> str:
    if app_id:
        return app_id
    apps = core.list_apps()
    if not apps:
        raise NotFound(
            "No apps are visible to this account.",
            hint="Check the App Store Connect credentials, or pass --app with a known id.",
        )
    return apps[0]["id"]


def _report_error(exc: Exception, as_json: bool) -> int:
    if isinstance(exc, ShipwrightError):
        body = exc.to_dict()
    else:
        body = {
            "ok": False,
            "code": "internal_error",
            "message": str(exc) or type(exc).__name__,
            "retryable": False,
        }
    if as_json:
        print(json.dumps(body, ensure_ascii=False))
    else:
        print(f"[{body['code']}] {body['message']}", file=sys.stderr)
        if body.get("hint"):
            print(f"hint: {body['hint']}", file=sys.stderr)
    return 2 if isinstance(exc, _GUARDRAIL_ERRORS) else 1


def _plan(args: argparse.Namespace) -> int:
    config = Config.from_env()
    core = config.build_core(log=_cli_log())
    blocked: PolicyDenied | None = None
    try:
        app_id = _app_id(core, args.app)
        plan = core.prepare_release(
            app_id,
            build_number=args.build,
            marketing_version=args.version,
            release_notes=args.notes,
            locale=args.locale,
        )
        result = {"ok": True, "plan": plan.to_dict(), "summary": plan.summary()}
        # A plan that needs writes is "blocked" when the operator has not
        # unlocked writes. That is exit 2, not a failure: CI can tell the
        # difference between "unlock it" and "it broke".
        if any(step.get("writes") for step in plan.steps) and not config.policy.allow_write:
            blocked = PolicyDenied("apply_release")
            result.update(blocked.to_dict())
    except Exception as exc:  # noqa: BLE001 - the CLI is the error boundary
        return _report_error(exc, args.json)

    if blocked is not None:
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(plan.summary())
            _report_error(blocked, False)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(plan.summary())
    return 0


def _apply(args: argparse.Namespace) -> int:
    config = Config.from_env()
    core = config.build_core(log=_cli_log())
    try:
        app_id = _app_id(core, args.app)
        result = core.apply_release(
            app_id,
            build_number=args.build,
            marketing_version=args.version,
            release_notes=args.notes,
            locale=args.locale,
            confirm=args.confirm,
        )
    except Exception as exc:  # noqa: BLE001 - the CLI is the error boundary
        return _report_error(exc, args.json)

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"Applied release for {app_id} {result['version']}")
        print(f"  changed: {', '.join(result['changed']) or '(nothing)'}")
        print(f"  skipped: {', '.join(result['skipped']) or '(nothing)'}")
        print(f"  next   : {result['next']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shipwright", description="Ship iOS releases from an AI agent.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("demo", help="run the full flow against offline fixtures")
    sub.add_parser("doctor", help="show backend and credential status")
    sub.add_parser("tools", help="list registered MCP tools")
    sub.add_parser("serve", help="run the MCP server on stdio")
    plan_parser = sub.add_parser("plan", help="show a release plan without changing anything")
    _add_release_args(plan_parser)
    _add_json_arg(plan_parser)
    apply_parser = sub.add_parser("apply", help="attach the build and update What's New")
    _add_release_args(apply_parser)
    apply_parser.add_argument(
        "--confirm",
        "--yes",
        action="store_true",
        help="confirm the write; the operator must have said yes",
    )
    _add_json_arg(apply_parser)
    args = parser.parse_args(argv)

    if args.command in (None, "demo"):
        return _demo()
    if args.command == "doctor":
        return _doctor()
    if args.command == "tools":
        return _tools()
    if args.command == "serve":
        return _serve()
    if args.command == "plan":
        return _plan(args)
    if args.command == "apply":
        return _apply(args)
    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())