"""Typed error tree. Errors never carry credentials or auth headers."""
from __future__ import annotations


class NetsotError(Exception):
    """Base error. `detail` must already be credential-redacted by callers."""

    status: int | None = None

    def __init__(self, message: str, *, status: int | None = None,
                 vendor_code: str | None = None, detail: str | None = None):
        super().__init__(message)
        self.message = message
        if status is not None:
            self.status = status
        self.vendor_code = vendor_code
        self.detail = detail

    def __str__(self) -> str:
        parts = [self.message]
        if self.status:
            parts.append(f"status={self.status}")
        if self.vendor_code:
            parts.append(f"vendor_code={self.vendor_code}")
        if self.detail:
            parts.append(f"detail={self.detail}")
        return " ".join(parts)


class AuthError(NetsotError):
    status = 401


class PermissionDenied(NetsotError):
    status = 403


class NotFound(NetsotError):
    status = 404


class Conflict(NetsotError):
    status = 409


class PreconditionFailed(NetsotError):
    status = 412


class ValidationError(NetsotError):
    status = 400


# Plan wording alias
Validation = ValidationError


class RateLimit(NetsotError):
    status = 429

    def __init__(self, message: str, *, retry_after: float | None = None, **kw):
        super().__init__(message, **kw)
        self.retry_after = retry_after


class ServerError(NetsotError):
    status = 500


class TransportError(NetsotError):
    """Network-level failure (DNS, connect, TLS, timeout)."""


class NotSupported(NetsotError):
    """Operation/entity/version not supported by this adapter. Never fake success."""


class OriginViolation(NetsotError):
    """URL resolved outside the pinned origin set. Request was NOT sent."""
