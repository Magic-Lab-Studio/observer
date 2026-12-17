"""The build identifier: the short commit the backend runs from, in GET / and /health.

It is null when unknown.

It is additive: every field those routes had before is still there, unchanged. The MCP compares
it with its own and warns when both are known and differ.
"""

import json

import pytest
from httpx import ASGITransport
from mcp.shared.memory import create_connected_server_and_client_session

from app import build_info
from app.main import app
from app.ops import mcp_server
from app.ops.mcp_server import ObserverReader, build_server


def test_the_build_is_none_outside_a_checkout(tmp_path):
    assert build_info.read_commit(tmp_path) is None


def test_the_build_is_a_short_hash_when_it_is_known():
    commit = build_info.BUILD_COMMIT
    assert commit is None or (4 <= len(commit) <= 40 and set(commit) <= set("0123456789abcdef"))


@pytest.mark.anyio
async def test_root_says_its_build_and_keeps_its_fields(client, monkeypatch):
    monkeypatch.setattr(build_info, "BUILD_COMMIT", "abc1234")
    body = (await client.get("/")).json()
    assert body == {
        "name": "LLM Observatory",
        "version": "0.3.0",
        "docs": "/docs",
        "build": "abc1234",
    }


@pytest.mark.anyio
async def test_health_says_its_build_and_keeps_its_fields(client, monkeypatch):
    monkeypatch.setattr(build_info, "BUILD_COMMIT", "abc1234")
    body = (await client.get("/health")).json()
    assert body["status"] == "healthy" and body["version"] == "0.3.0" and "db" in body
    assert body["build"] == "abc1234"


@pytest.mark.anyio
async def test_a_mcp_from_another_build_says_to_reconnect(client, monkeypatch):
    monkeypatch.setattr(build_info, "BUILD_COMMIT", "bbbbbbb")
    monkeypatch.setattr(mcp_server, "_OWN_COMMIT", "aaaaaaa")
    server = build_server(ObserverReader("http://test", transport=ASGITransport(app=app)))
    async with create_connected_server_and_client_session(server._mcp_server) as session:
        result = await session.call_tool("observer_overview", {"hours": 6})
    (part,) = [json.loads(c.text) for c in result.content if hasattr(c, "text")]
    assert any("aaaaaaa" in w and "bbbbbbb" in w and "/mcp" in w for w in part["warnings"])


@pytest.mark.anyio
async def test_no_build_warning_when_the_backend_does_not_say_its_build(client, monkeypatch):
    monkeypatch.setattr(build_info, "BUILD_COMMIT", None)
    monkeypatch.setattr(mcp_server, "_OWN_COMMIT", "aaaaaaa")
    server = build_server(ObserverReader("http://test", transport=ASGITransport(app=app)))
    async with create_connected_server_and_client_session(server._mcp_server) as session:
        result = await session.call_tool("observer_overview", {"hours": 6})
    (part,) = [json.loads(c.text) for c in result.content if hasattr(c, "text")]
    assert not any("aaaaaaa" in w for w in part["warnings"])
