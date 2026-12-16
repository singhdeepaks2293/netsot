import pytest

from conftest import MockNetBox, TOKEN, make_adapter
from netsot.errors import (AuthError, NotFound, OriginViolation,
                           PermissionDenied, PreconditionFailed, RateLimit,
                           ServerError, ValidationError)
from netsot.models import Site


async def test_cross_origin_next_refused_and_auth_not_leaked():
    mock = MockNetBox(cross_origin_next=True)
    adapter = make_adapter(mock)
    with pytest.raises(OriginViolation):
        await adapter.list("site")
    # only the first (same-origin) request was sent; nothing went to evil origin
    assert len(mock.requests) == 1
    assert all("evil.example.com" not in url for _, url, _, _ in mock.requests)
    await adapter.aclose()


async def test_allowlisted_additional_origin_pagination():
    mock = MockNetBox(additional_origin_next=True)
    # second page would loop forever in this mock if followed repeatedly:
    # allowlist case = request is sent to allowlisted origin (not refused)
    mock.store["/api/dcim/sites/"] = mock.store["/api/dcim/sites/"] * 2
    adapter = make_adapter(
        mock, additional_origins=("https://netbox-internal.example.com",),
        page_size=1)
    result = await adapter.list("site")
    assert len(result.items) == 2
    assert any("netbox-internal.example.com" in url for _, url, _, _ in mock.requests)
    await adapter.aclose()


async def test_post_create_not_retried_on_502():
    mock = MockNetBox(fail_post_status=502)
    adapter = make_adapter(mock)
    with pytest.raises(ServerError):
        await adapter.create("site", Site(name="X", slug="x"))
    posts = [r for r in mock.requests if r[0] == "POST"]
    assert len(posts) == 1, "non-idempotent POST must never auto-retry"
    await adapter.aclose()


async def test_idempotent_get_retried():
    mock = MockNetBox(get_fail_times=2, get_fail_status=502)
    adapter = make_adapter(mock)
    site = await adapter.get("site", "1")
    assert site.name == "Pune DC"
    assert len([r for r in mock.requests if r[0] == "GET"]) == 3
    await adapter.aclose()


@pytest.mark.parametrize("status,exc", [
    (401, AuthError), (403, PermissionDenied), (404, NotFound),
    (412, PreconditionFailed), (400, ValidationError), (429, RateLimit),
])
async def test_error_mapping(status, exc):
    mock = MockNetBox(error_status=status)
    adapter = make_adapter(mock, max_retries=0)
    with pytest.raises(exc) as ei:
        await adapter.get("site", "1")
    assert TOKEN not in str(ei.value), "credentials must never appear in errors"
    await adapter.aclose()


async def test_429_retry_after_honoured_for_get():
    mock = MockNetBox(get_fail_times=1, get_fail_status=429)
    adapter = make_adapter(mock)
    site = await adapter.get("site", "1")   # Retry-After: 0, then succeeds
    assert site.slug == "pune-dc"
    await adapter.aclose()
