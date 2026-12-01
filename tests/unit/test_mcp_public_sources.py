"""MCP tools for named public series delegate to the core and grant the source."""

import asyncio
import json

import httpx
from mcp_tool_fixtures import PROFILE, REGISTRATION, connected, payload

ARGUMENTS = {"source_id": "sales", "provider": "npm_downloads", "target": "react"}


def test_preview_and_register_forward_the_request_and_grant_refresh(monkeypatch):
    requests = []

    def respond(request):
        requests.append((request.method, request.url.path, request.content))
        if request.url.path.endswith("/public-preview"):
            return httpx.Response(200, json=PROFILE)
        return httpx.Response(201, json={**REGISTRATION, "kind": "public"})

    async def check():
        async with connected(monkeypatch, respond) as client:
            refused = await client.call_tool(
                "refresh_source", {"source_id": "sales", "key": "k"}
            )
            assert payload(refused)["code"] == "source_forbidden"
            preview = await client.call_tool("preview_public_source", ARGUMENTS)
            assert payload(preview)["data"]["source_id"] == "sales"
            registered = await client.call_tool("register_public_source", ARGUMENTS)
            assert payload(registered)["data"]["kind"] == "public"
            refreshed = await client.call_tool(
                "refresh_source", {"source_id": "sales", "key": "k"}
            )
            assert payload(refreshed)["ok"] is True

    asyncio.run(check())
    assert [(method, path) for method, path, _ in requests] == [
        ("POST", "/v1/sources/public-preview"),
        ("POST", "/v1/sources/public"),
        ("POST", "/v1/sources/sales/refresh"),
    ]
    body = json.loads(requests[1][2])
    assert body == {**ARGUMENTS, "start": None, "refresh_seconds": 86400}


def test_mismatched_registration_does_not_grant_the_source(monkeypatch):
    def respond(request):
        return httpx.Response(201, json={**REGISTRATION, "source_id": "other"})

    async def check():
        async with connected(monkeypatch, respond) as client:
            result = await client.call_tool("register_public_source", ARGUMENTS)
            assert payload(result)["ok"] is False
            refused = await client.call_tool(
                "refresh_source", {"source_id": "other", "key": "k"}
            )
            assert payload(refused)["code"] == "source_forbidden"

    asyncio.run(check())


def test_unknown_provider_is_refused_before_any_request(monkeypatch):
    async def check():
        async with connected(
            monkeypatch, lambda request: (_ for _ in ()).throw(AssertionError())
        ) as client:
            result = await client.call_tool(
                "register_public_source", {**ARGUMENTS, "provider": "github_stars"}
            )
            assert payload(result)["ok"] is False

    asyncio.run(check())
