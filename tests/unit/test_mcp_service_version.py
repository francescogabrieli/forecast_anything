"""An adapter refuses a service still running an earlier version, then recovers."""

import asyncio

import httpx
from mcp_tool_fixtures import connected, module, payload


def test_outdated_service_is_named_until_it_is_restarted(monkeypatch):
    versions = {"service": "0.3.1"}
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=[])

    async def check():
        async with connected(monkeypatch, respond) as client:
            server = module()
            monkeypatch.setattr(
                server, "service_versions", lambda cfg: (versions["service"], "0.3.2")
            )
            outdated = payload(await client.call_tool("list_sources", {}))
            assert outdated["code"] == "service_outdated"
            assert outdated["details"]["service_version"] == "0.3.1"
            assert outdated["details"]["adapter_version"] == "0.3.2"
            assert "service restart" in outdated["details"]["recovery"]
            assert calls == []
            # A restart is picked up without restarting the client.
            versions["service"] = "0.3.2"
            assert payload(await client.call_tool("list_sources", {}))["ok"] is True

    asyncio.run(check())
    assert len(calls) == 1


def test_an_unreachable_service_is_left_to_the_request_itself(monkeypatch):
    def respond(request):
        return httpx.Response(200, json=[])

    async def check():
        async with connected(monkeypatch, respond) as client:
            monkeypatch.setattr(
                module(), "service_versions", lambda cfg: (None, "0.3.2")
            )
            assert payload(await client.call_tool("list_sources", {}))["ok"] is True

    asyncio.run(check())
