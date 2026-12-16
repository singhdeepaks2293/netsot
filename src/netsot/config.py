"""Adapter configuration. No hardcoded values; credentials injected, never stored/logged."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse

from .errors import ValidationError

TokenProvider = str | Callable[[], str] | None


def origin_of(url: str) -> tuple[str, str, int]:
    """Normalized (scheme, host, port) origin. Default ports made explicit."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValidationError(f"invalid URL origin: {url!r}")
    port = p.port or (443 if p.scheme == "https" else 80)
    return (p.scheme, p.hostname.lower(), port)


@dataclass(frozen=True)
class Timeouts:
    """Explicit timeouts; read default is large-page friendly (not httpx 5s)."""
    connect: float = 5.0
    read: float = 60.0
    write: float = 30.0
    pool: float = 10.0


@dataclass
class AdapterConfig:
    instance_id: str                      # stable logical name, e.g. "netbox-prod"
    base_url: str                         # e.g. "https://netbox.example.com"
    token: TokenProvider = field(default=None, repr=False)
    auth_scheme: str = "Token"            # "Token" (NetBox) | "Bearer" | "" for none
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    timeouts: Timeouts = field(default_factory=Timeouts)
    verify: bool | str = True             # True | CA bundle path | False (loud opt-in only)
    proxy: str | None = None
    # Origin-pinning is DEFAULT. additional_origins widens the pin set for
    # reverse-proxy/internal hostnames; it never enables cross-origin auth
    # beyond origins the operator explicitly listed here.
    additional_origins: tuple[str, ...] = ()
    concurrency: int = 4
    max_retries: int = 2                  # idempotent operations only
    retry_backoff: float = 0.5            # seconds, exponential
    page_size: int = 100
    experimental: bool = False            # allow untested product majors (loud)
    user_agent: str = "netsot/0.1.0"
    # Plan v2.2: docs_synthetic adapters are READ-ONLY by default. Writes
    # require this explicit opt-in; sync push/mirror is barred regardless.
    allow_unverified_writes: bool = False
    # Trusted startup path to YAML normalization mapping (never per-request,
    # never fetched, never contains credentials). Loaded+validated atomically.
    mapping_yaml: str | None = None
    # Vendor-specific non-secret options (e.g. api_version, view, tenant).
    options: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.instance_id:
            raise ValidationError("instance_id is required")
        origin_of(self.base_url)  # validate
        for o in self.additional_origins:
            origin_of(o)
        if not (1 <= self.concurrency <= 64):
            raise ValidationError("concurrency must be 1..64")
        if self.verify is False:
            import warnings
            warnings.warn(
                "netsot: TLS verification DISABLED for instance "
                f"{self.instance_id!r} — explicit opt-in, unsafe in production",
                UserWarning, stacklevel=2)

    @property
    def allowed_origins(self) -> frozenset[tuple[str, str, int]]:
        return frozenset([origin_of(self.base_url)] +
                         [origin_of(o) for o in self.additional_origins])

    def resolve_token(self) -> str | None:
        if callable(self.token):
            return self.token()
        return self.token
