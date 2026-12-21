"""Error taxonomy.

Every failure the agent can hit has a stable ``code``, a ``retryable`` flag and a
``hint`` written for a model to act on. That is the whole point: an agent that
gets ``Conflict`` should stop and tell the user, not loop.
"""

from __future__ import annotations

OK_EXIT_CODE = 0
GUARDRAIL_EXIT_CODE = 2
FAILURE_EXIT_CODE = 1


def exit_code_for(exc: ShipwrightError | None) -> int:
    """Map a failure to the CLI exit code a CI job can branch on.

    ``2`` means a guardrail stopped the write and an operator has to unlock it;
    that is not a crash. Every other failure is ``1``.
    """
    if exc is None:
        return OK_EXIT_CODE
    if isinstance(exc, (ConfirmationRequired, PolicyDenied)):
        return GUARDRAIL_EXIT_CODE
    return FAILURE_EXIT_CODE


class ShipwrightError(Exception):
    code = "shipwright_error"
    retryable = False
    http_status: int | None = None

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        retryable: bool | None = None,
        code: str | None = None,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details = details or {}
        if retryable is not None:
            self.retryable = retryable
        if code is not None:
            self.code = code

    def to_dict(self) -> dict:
        out = {
            "ok": False,
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.hint:
            out["hint"] = self.hint
        if self.details:
            out["details"] = self.details
        return out

    def __str__(self) -> str:  # pragma: no cover - formatting only
        return f"[{self.code}] {self.message}"


class ConfirmationRequired(ShipwrightError):
    """A write was attempted without explicit user confirmation."""

    code = "confirmation_required"

    def __init__(self, action: str, *, hint: str | None = None) -> None:
        super().__init__(
            f'Write action "{action}" was blocked: it needs explicit user confirmation.',
            hint=hint
            or (
                "Show the user what would change, then call again with confirm=true. "
                "Never set confirm=true on your own."
            ),
            details={"action": action},
        )


class PolicyDenied(ShipwrightError):
    """Write access is disabled in config (read-only mode)."""

    code = "policy_denied"

    def __init__(self, action: str) -> None:
        super().__init__(
            f'Write action "{action}" is disabled because SHIPWRIGHT_ALLOW_WRITE is not enabled.',
            hint="Ask the user to set SHIPWRIGHT_ALLOW_WRITE=1 in the server env and restart.",
            details={"action": action},
        )


class ValidationFailed(ShipwrightError):
    code = "validation_failed"


class NotFound(ShipwrightError):
    code = "not_found"

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message, hint=hint or "List the available resources and pick a real id.")


class Conflict(ShipwrightError):
    """State machine says no: e.g. version already in review."""

    code = "conflict"


class RateLimited(ShipwrightError):
    code = "rate_limited"
    retryable = True

    def __init__(self, message: str = "App Store Connect rate limit hit.", *, retry_after: float | None = None):
        super().__init__(
            message,
            hint="Back off and retry. App Store Connect allows roughly 5 requests/second per key.",
            details={"retry_after": retry_after} if retry_after else None,
        )
        self.retry_after = retry_after


class AuthError(ShipwrightError):
    code = "auth_failed"

    def __init__(self, message: str = "App Store Connect rejected the API key.") -> None:
        super().__init__(
            message,
            hint=(
                "Check ASC_KEY_ID, ASC_ISSUER_ID and that the .p8 key still exists "
                "(Users and Access > Integrations > App Store Connect API)."
            ),
        )


class NetworkError(ShipwrightError):
    code = "network_error"
    retryable = True

    def __init__(self, message: str = "Network error talking to App Store Connect.") -> None:
        super().__init__(message, hint="Retry if the call was read-only.")


class Timeout(ShipwrightError):
    code = "timeout"
    retryable = True

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message, hint=hint)