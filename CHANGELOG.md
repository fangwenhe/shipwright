# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Eval `r06`: a 429 that lands after the submission was accepted on the server is
  never retried. The assertion proves the fake backend recorded exactly one
  submission, so a retry that double-ships would fail the case.
- `shipwright plan` and `shipwright apply` CLI subcommands, with `--json` output
  on stdout and logs on stderr. Exit codes: `0` ok, `2` blocked by a guardrail
  (writes locked, or missing confirmation), `1` everything else. A blocked plan
  still prints a complete JSON body, including the plan it could not apply.
- CLI contract tests (`tests/test_cli.py`) and a `cli` eval group (3 cases)
  asserting the exit-code mapping: confirmation/policy blocks exit `2`, other
  failures exit `1`, success exits `0`.

### Planned

- Screenshot and preview sync from a local directory
- TestFlight group management
- Rejection triage: read the cited guideline, propose the fix

## [0.1.0] - 2026-12-13

First public release. The whole point of this version is the guardrails: the
server can describe a release without touching anything, and it can only write
after you deliberately unlock it.

### Added

- Eight MCP tools over stdio: `plan_release`, `apply_release`,
  `submit_for_review`, `wait_for_build`, `get_review_status`, `doctor`,
  `list_tools`, `version`.
- Three independent guardrail switches: `allow_write` (default off),
  `require_confirmation`, `max_attempts`.
- Idempotent `apply_release`: rerunning a half-finished plan resumes from the
  last completed step instead of creating a duplicate build.
- App Store Connect client with JWT auth (ES256), pagination handling, and
  unified error objects `{ok: false, code, message, hint}`.
- Secret redaction before anything is logged: PEM blocks, JWTs, long base64
  blobs, and keys whose names suggest credentials.
- Fixture mode: the server starts and answers with no credentials at all, so
  anyone can try it, and CI never needs a key.
- 20 eval cases covering 429 rate limits, network loss, 401 expiry, 409
  conflicts, duplicate pagination, and builds that never finish.
- `shipwright demo` transcript and `assets/demo.png` rendered from a real run.
- GitHub Actions CI (Python 3.10 and 3.12): ruff, evals, demo regeneration.

### Known limitations

- iOS only. Google Play parity is on the roadmap, not in this version.
- Screenshots and previews are not uploaded yet.
- TestFlight groups are read-only.

[Unreleased]: https://github.com/fangwenhe/shipwright/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/fangwenhe/shipwright/releases/tag/v0.1.0
