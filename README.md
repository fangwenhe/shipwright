<div align="center">

# shipwright

**Ship iOS releases from an AI agent — with guardrails that actually hold.**

<p>
  <img alt="python" src="https://img.shields.io/badge/python-3.10%2B-blue">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="evals" src="https://img.shields.io/badge/evals-24%2F24-brightgreen">
  <img alt="protocol" src="https://img.shields.io/badge/MCP-server-8a2be2">
</div>

![shipwright demo: a plan, a refusal, then an apply](assets/demo.png)

Shipwright is an MCP server for App Store Connect. You tell your coding agent
*"ship build 2411 to 2.4.1"* and it can actually do it: check the review state,
attach the build, update What's New, submit for review, poll until the build is
processed.

The interesting part is not that it can write. It is that it refuses to write
until a human says yes, and that refusal is covered by tests.

## The problem

Shipping one build is about a dozen clicks in App Store Connect: find the version,
wait for processing, attach the build, notice you forgot What's New, save, submit,
then check five times whether review started. Every indie developer does this at
11pm and gets it slightly wrong once a month.

Agents are good at exactly this kind of sequential, stateful, boring work. But you
do not want a language model one tool call away from submitting your app on its
own. So the design question is not "can it write" — it is "what stops it".

## 60 seconds, no credentials

```bash
git clone https://github.com/fangwenhe/shipwright && cd shipwright
pip install -e .
shipwright demo
```

`demo` runs against an offline fixture backend. No Apple account, no key, no
network. You get a real release plan, a real refusal, a real apply, and a real
idempotent retry — the full transcript is in [`assets/demo.txt`](assets/demo.txt).

## CLI output for CI

`plan` and `apply` print for humans by default; with `--json` they emit the
same tool result as one JSON document on stdout, and event logs stay on stderr.

```bash
shipwright plan --json --app 6500000001
shipwright apply --json --app 6500000001 --notes "Faster scoring." --confirm
```

Exit codes are part of the contract: `0` ok, `2` blocked by a guardrail (writes
are locked, or a write is missing confirmation), `1` everything else. A blocked
plan still prints a complete JSON body, including the plan it could not apply.

## Install into your agent

Claude Code:

```bash
claude mcp add shipwright -- python -m shipwright serve
```

Cursor / any MCP client (`mcp.json`):

```json
{
  "mcpServers": {
    "shipwright": {
      "command": "python",
      "args": ["-m", "shipwright", "serve"],
      "env": {
        "ASC_KEY_ID": "XXXXXXXXXX",
        "ASC_ISSUER_ID": "00000000-0000-0000-0000-000000000000",
        "ASC_PRIVATE_KEY_PATH": "~/.appstoreconnect/private_keys/AuthKey_XXXXXXXXXX.p8"
      }
    }
  }
}
```

Then, in plain language:

> Which apps do I have?
> What's the review status of GlowScore?
> Prepare a release of build 2411 to 2.4.1 with these notes: "Faster scoring."

The agent calls `prepare_release`, shows you the plan, and stops. Nothing has
changed. It only proceeds after you say yes.

Source install is the supported path for v0.1.0; there is no PyPI package yet.

## Tools

Read-only, safe to call any time:

- `check_setup` — which backend is active, are writes enabled, request counters
- `list_apps` — app id, name, bundle id
- `get_review_status` — current state plus the single next action
- `list_builds` — newest first, with processing state
- `prepare_release` — returns the exact plan, changes nothing
- `wait_for_build` — polls until VALID, or fails with a reason

Writes, gated behind confirmation:

- `apply_release` — attach the build, update What's New (idempotent)
- `submit_for_review` — create and submit the review submission (irreversible)

## Guardrails: three switches, not one

**1. Read-only by default.** `SHIPWRIGHT_ALLOW_WRITE` is off. Every write tool
returns `policy_denied` with a hint explaining how to turn it on. A fresh install
cannot mutate your account, even if the prompt is malicious.

**2. Confirmation comes from the conversation, not the model.** Every write takes
`confirm`, and the system prompt tells the agent never to set it on its own. The
refusal is structured, because models behave better with a machine-readable
reason than with a stack trace:

```json
{
  "ok": false,
  "code": "confirmation_required",
  "message": "Write action \"apply_release\" was blocked: it needs explicit user confirmation.",
  "hint": "Show the user what would change, then call again with confirm=true. Never set confirm=true on your own."
}
```

**3. Retries are bounded, and writes are not retried blindly.** Reads retry with
exponential backoff plus jitter. A 429 on `submit_for_review` is *not* retried —
retrying a non-idempotent POST is how you get two submissions. It fails with a
hint that says exactly that.

Two more properties that matter in practice:

- **Idempotent apply.** Run the same release twice and the second run reports
  `changed: []`. Steps already in the target state are skipped, not re-applied.
- **Secrets never reach the log.** JWTs, PEM blocks and `*_key` fields are
  redacted before any event is written, so a user can paste the log into an issue.

## Going live

1. App Store Connect → Users and Access → Integrations → **App Store Connect API** → Team Keys.
2. Create a key with the **App Manager** role. Download the `.p8` once — Apple will not show it again.
3. Export `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_PRIVATE_KEY_PATH`.
4. Run `shipwright doctor`. It should print `backend: live` and the number of apps it can see.
5. Keep writes off until you have watched a few plans come back. Then set
   `SHIPWRIGHT_ALLOW_WRITE=1`.

`SHIPWRIGHT_POLL_TIMEOUT` and `SHIPWRIGHT_POLL_INTERVAL` control `wait_for_build`.
`SHIPWRIGHT_MAX_ATTEMPTS` caps retries.

## Evals

Twenty-four behavioural cases drive the real core against a fake backend that fails in
the annoying ways: 429s, dead networks, expired keys, builds stuck in processing,
paginated responses with duplicate ids.

```bash
PYTHONPATH=src python3 evals/run.py
```

```
[PASS] g01  apply_release without confirm is refused before any network call     0 req
[PASS] g02  read-only mode refuses writes even when confirm is true              0 req
...
[PASS] r03  a 429 on submit is not retried, to avoid duplicate submissions       7 req
[PASS] s01  private keys and bearer tokens never reach the event log             0 req

24/24 passed
```

They cover six groups: guardrails (9), idempotency (2), resilience (6),
correctness (3), security (1), cli (3). The report is written to `evals/report.json`, so CI
can diff behaviour between commits. Adding a case is one JSON object — see
[`evals/cases.json`](evals/cases.json) and [`docs/guardrails.md`](docs/guardrails.md).

## Why not fastlane

fastlane is mature, huge, and runs your whole CI pipeline. If that is what you
need, use it.

This is a different shape: a small MCP server you talk to, which returns a plan
before it touches anything and refuses writes without a human. It is meant for
the moment when you are already in an agent session and the answer should be one
sentence, not a new lane file.

## Roadmap

- Screenshot and preview sync from a local directory (the other half of submission)
- TestFlight group management
- Google Play parity behind the same tool names
- Multi-app release train for app studios
- Rejection triage: read the cited guideline, propose the fix

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The short version: every guardrail change
needs an eval case, and `python3 evals/run.py` must stay green.

MIT licensed. [CHANGELOG.md](CHANGELOG.md) records what shipped;
[SECURITY.md](SECURITY.md) says how to report a hole in a guardrail, and what
this tool deliberately does not defend against.

## 中文说明

[README.zh-CN.md](README.zh-CN.md) — 为什么做、怎么接、护栏怎么设计的完整中文版。
