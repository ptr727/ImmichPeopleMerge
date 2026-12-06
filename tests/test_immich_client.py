import httpx
import pytest

from immich_people_merge.immich_client import ImmichClient, ImmichError


def client_for(handler: httpx.MockTransport) -> ImmichClient:
    return ImmichClient("http://immich-server.example.invalid:2283", "key-value", transport=handler)


def test_success_and_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/server/version":
            return httpx.Response(200, json={"major": 3, "minor": 4, "patch": 2})
        if request.url.path == "/api/users/me":
            return httpx.Response(200, json={"id": "u1"})
        return httpx.Response(200, json={"permissions": ["person.merge", "person.read"]})

    client = client_for(httpx.MockTransport(handler))
    assert client.server_version() == "3.4.2"
    assert client.my_user() == {"id": "u1"}
    assert client.api_key_info().permissions == ["person.merge", "person.read"]
    client.close()
    assert seen[0].headers["x-api-key"] == "key-value"
    assert seen[0].headers["accept"] == "application/json"


def test_missing_permissions_field_is_reported() -> None:
    client = client_for(httpx.MockTransport(lambda _r: httpx.Response(200, json={"name": "k"})))
    assert client.api_key_info().permissions is None


def test_unauthorized() -> None:
    client = client_for(httpx.MockTransport(lambda _r: httpx.Response(401, json={})))
    with pytest.raises(ImmichError, match="rejected"):
        client.server_version()


def test_server_error_and_bad_body() -> None:
    with pytest.raises(ImmichError, match="HTTP 500"):
        client_for(httpx.MockTransport(lambda _r: httpx.Response(500))).server_version()
    with pytest.raises(ImmichError, match="invalid JSON"):
        client_for(httpx.MockTransport(lambda _r: httpx.Response(200, text="nope"))).server_version()
    with pytest.raises(ImmichError, match="unexpected body"):
        client_for(httpx.MockTransport(lambda _r: httpx.Response(200, json=[1]))).server_version()


def test_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ImmichError, match="unreachable"):
        client_for(httpx.MockTransport(handler)).server_version()
