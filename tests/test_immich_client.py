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


def test_forbidden_names_immichs_reason() -> None:
    body = {"message": "Missing required permission: queue.read"}
    client = client_for(httpx.MockTransport(lambda _r: httpx.Response(403, json=body)))
    with pytest.raises(ImmichError, match=r"HTTP 403\): Missing required permission: queue.read") as caught:
        client.queues()
    assert caught.value.status == 403


@pytest.mark.parametrize(
    ("response", "suffix"),
    [
        (httpx.Response(400, json={"message": ["a", "b"]}), "HTTP 400 for /api/admin/config: a; b"),
        (httpx.Response(400, json={"message": ""}), "HTTP 400 for /api/admin/config"),
        (httpx.Response(400, json=["x"]), "HTTP 400 for /api/admin/config"),
        (httpx.Response(400, text="plain"), "HTTP 400 for /api/admin/config"),
    ],
)
def test_error_reason_forms(response: httpx.Response, suffix: str) -> None:
    client = client_for(httpx.MockTransport(lambda _r: response))
    with pytest.raises(ImmichError) as caught:
        client.update_admin_config({"a": 1})
    assert str(caught.value).endswith(suffix)


def test_fields_route_absent_on_3x() -> None:
    client = client_for(httpx.MockTransport(lambda _r: httpx.Response(404, json={"message": "Cannot GET"})))
    assert client.admin_config_fields() is None
    failing = client_for(httpx.MockTransport(lambda _r: httpx.Response(500)))
    with pytest.raises(ImmichError, match="HTTP 500"):
        failing.admin_config_fields()


@pytest.mark.parametrize("call", ["admin_config_fields", "queues"])
def test_list_routes_refuse_an_object(call: str) -> None:
    client = client_for(httpx.MockTransport(lambda _r: httpx.Response(200, json={"a": 1})))
    with pytest.raises(ImmichError, match="unexpected body"):
        getattr(client, call)()


def test_list_routes_skip_non_objects() -> None:
    client = client_for(httpx.MockTransport(lambda _r: httpx.Response(200, json=[{"name": "q"}, 3])))
    assert client.queues() == [{"name": "q"}]


def test_writes_get_a_long_read_timeout_and_reads_keep_the_short_one() -> None:
    timeouts: dict[tuple[str, str], float | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts[(request.method, request.url.path)] = request.extensions["timeout"]["read"]
        if request.url.path == "/api/people/merge":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"major": 3, "minor": 4, "patch": 2})

    client = client_for(httpx.MockTransport(handler))
    person, face = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"
    client.server_version()
    client.merge_people([person])
    client.reassign_face(person, face)
    assert timeouts == {
        ("GET", "/api/server/version"): 10.0,
        ("POST", "/api/people/merge"): 300.0,
        ("PUT", f"/api/faces/{person}"): 300.0,
    }
