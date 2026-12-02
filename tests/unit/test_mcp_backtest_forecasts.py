"""MCP reads of per-origin backtest forecasts: encoding, bounds and pass-through."""

import asyncio

import httpx
import pytest
from mcp_tool_fixtures import connected, payload


def page(**changes):
    value = {
        "backtest_id": "a/b",
        "partition": "final",
        "origin_count": 2,
        "origins": [],
        "offset": 1,
        "limit": 2,
        "next_offset": None,
    }
    return {**value, **changes}


def test_forecast_page_encodes_the_identifier_and_passes_filters(monkeypatch):
    calls = []
    response = page()

    def respond(request):
        calls.append(request)
        assert request.method == "GET"
        return httpx.Response(200, json=response)

    async def check():
        async with connected(monkeypatch, respond) as client:
            result = await client.call_tool(
                "get_backtest_forecasts",
                {"backtest_id": "a/b", "partition": "final", "offset": 1, "limit": 2},
            )
            assert payload(result)["data"] == response

    asyncio.run(check())
    assert len(calls) == 1
    assert calls[0].url.raw_path == (
        b"/v1/backtests/a%2Fb/forecasts?offset=1&limit=2&partition=final"
    )


def test_forecast_page_without_partition_reads_every_partition(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=page(partition=None))

    async def check():
        async with connected(monkeypatch, respond) as client:
            result = await client.call_tool(
                "get_backtest_forecasts", {"backtest_id": "b"}
            )
            assert payload(result)["ok"] is True

    asyncio.run(check())
    assert calls[0].url.raw_path == b"/v1/backtests/b/forecasts?offset=0&limit=10"


@pytest.mark.parametrize(
    "arguments",
    [
        {"backtest_id": "b", "limit": 11},
        {"backtest_id": "b", "limit": 0},
        {"backtest_id": "b", "offset": -1},
        {"backtest_id": "b", "partition": "holdout"},
    ],
)
def test_invalid_forecast_arguments_never_reach_the_core(monkeypatch, arguments):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=page())

    async def check():
        async with connected(monkeypatch, respond) as client:
            assert (
                payload(await client.call_tool("get_backtest_forecasts", arguments))[
                    "ok"
                ]
                is False
            )

    asyncio.run(check())
    assert calls == []
