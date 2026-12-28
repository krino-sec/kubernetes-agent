import json
from datetime import UTC, datetime

import pytest

from krino_kubernetes_agent.krino import Krino
from krino_kubernetes_agent.web import AgentError, Web

AT = datetime(2099, 1, 1, 12, tzinfo=UTC)


@pytest.fixture
def push(serve, tmp_path):
    token = tmp_path / "token"
    token.write_text("krino-token\n")

    def start(answer):
        server = serve(lambda _request: answer)
        krino = Krino(Web(proxies=False), f"{server.address}/v1/connections/9:pushInventory", token)
        return server, lambda: krino.push(AT, [{"name": "api"}])

    return start


def test_an_inventory_is_sent_whole_with_the_token(push):
    server, send = push((200, {"images": 1}))

    assert send() == {"images": 1}
    (request,) = server.asked
    assert request.path == "/v1/connections/9:pushInventory"
    assert request.headers["Authorization"] == "Bearer krino-token"
    assert json.loads(request.body) == {
        "version": 1,
        "listed_at": "2099-01-01T12:00:00+00:00",
        "pods": [{"name": "api"}],
    }


@pytest.mark.parametrize(
    ("status", "says"),
    [
        (401, "refused the agent's token"),
        (404, "nothing at Krino's address"),
        (409, "only one agent"),
        (413, "too large"),
        (429, "too many"),
        (503, "answered 503"),
    ],
)
def test_a_refusal_says_what_to_check(push, status, says):
    _, send = push((status, {}))

    with pytest.raises(AgentError, match=says):
        send()


def test_what_krino_said_is_quoted_on_one_line(push):
    _, send = push((422, {"detail": "The inventory\nis from the future."}))

    with pytest.raises(AgentError) as refused:
        send()
    assert str(refused.value) == 'Krino answered 422. "The inventory\\nis from the future."'


def test_a_redirect_is_not_followed_so_the_token_goes_nowhere_else(push, serve):
    elsewhere = serve(lambda _request: (200, {}))
    _, send = push((307, {}, {"Location": elsewhere.address}))

    with pytest.raises(AgentError, match="redirects"):
        send()
    assert elsewhere.asked == []


def test_an_answer_that_is_not_json_is_an_error(push):
    _, send = push((200, b"<html>"))

    with pytest.raises(AgentError, match="answered 200"):
        send()


def test_a_missing_token_is_an_error_not_a_crash(tmp_path):
    with pytest.raises(AgentError, match="Couldn't reach Krino"):
        Krino(Web(proxies=False), "http://127.0.0.1:1", tmp_path / "absent").push(AT, [])
