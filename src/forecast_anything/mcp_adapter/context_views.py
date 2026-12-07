"""Browser links and MCP presentation rendering."""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote, urlsplit

from mcp import types

from ..contracts import Contract
from ..presentations import (
    BacktestPresentation,
    ForecastPresentation,
    QuestionPresentation,
)
from .arguments import BrowserLinkArguments, ContextViewArguments
from .client import CoreClient, CoreRequestError, encode_identifier
from .config import McpConfigError
from .dispatch import ToolContext
from .protocol import Tool, tool_result

PRESENTATION_PATHS = {"run": "runs", "question": "questions", "report": "reports"}
PRESENTATION_MODELS = {
    "run": ForecastPresentation,
    "question": QuestionPresentation,
    "report": BacktestPresentation,
}


class BrowserLink(Contract):
    kind: Literal["run", "question", "report"]
    resource_id: str
    workspace_id: str
    url: str


class ContextViewResult(Contract):
    kind: Literal["run", "question", "report"]
    # Present only when the caller passed browser_url.
    browser_link: BrowserLink | None = None
    presentation: (
        ForecastPresentation | QuestionPresentation | BacktestPresentation | None
    )
    unavailable_reason: Literal["result_too_large", "response_too_large"] | None = None


def _checked_origin(browser_url: str) -> str:
    try:
        base = urlsplit(browser_url)
        if (
            base.scheme not in {"http", "https"}
            or base.hostname not in {"localhost", "127.0.0.1", "::1"}
            or base.username is not None
            or base.password is not None
            or base.query
            or base.fragment
            or base.path not in {"", "/"}
            or (base.port is not None and not 1 <= base.port <= 65535)
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise McpConfigError("invalid_browser_url") from None
    return browser_url.rstrip("/")


def _checked_resource_id(resource_id: str) -> str:
    if resource_id in {".", ".."} or "/" in resource_id or "\\" in resource_id:
        raise McpConfigError("invalid_request")
    return resource_id


async def _get_browser_link(
    client: CoreClient, kind: str, resource_id: str, browser_url: str
) -> BrowserLink:
    root = _checked_origin(browser_url)
    _checked_resource_id(resource_id)
    workspace = await client.request("GET", "/v1/workspace")
    workspace_id = workspace.get("workspace_id")
    if (
        not isinstance(workspace_id, str)
        or len(workspace_id) != 32
        or any(c not in "0123456789abcdef" for c in workspace_id)
    ):
        raise CoreRequestError("invalid_response")
    item = await client.request(
        "GET",
        f"/v1/resource-identities/{kind}/{encode_identifier(resource_id)}",
    )
    if item.get("kind") != kind or item.get("resource_id") != resource_id:
        raise CoreRequestError("invalid_response")
    return BrowserLink(
        kind=kind,
        resource_id=resource_id,
        workspace_id=workspace_id,
        url=f"{root}/#/w/{workspace_id}/{kind}/{quote(resource_id, safe='')}",
    )


async def _context_view(
    client: CoreClient, arguments: ContextViewArguments
) -> ContextViewResult:
    if len(arguments.resource_id) > 128 or (
        arguments.browser_url is not None and len(arguments.browser_url) > 512
    ):
        raise McpConfigError("invalid_request")
    link = None
    if arguments.browser_url is not None:
        link = await _get_browser_link(
            client, arguments.kind, arguments.resource_id, arguments.browser_url
        )
    else:
        _checked_resource_id(arguments.resource_id)
    try:
        value = await client.request(
            "GET",
            f"/v1/{PRESENTATION_PATHS[arguments.kind]}/"
            f"{encode_identifier(arguments.resource_id)}/presentation",
        )
    except CoreRequestError as error:
        if error.code != "response_too_large":
            raise
        return ContextViewResult(
            kind=arguments.kind,
            browser_link=link,
            presentation=None,
            unavailable_reason="response_too_large",
        )
    presentation = PRESENTATION_MODELS[arguments.kind].model_validate(value)
    if _record_id(arguments.kind, presentation) != arguments.resource_id:
        raise CoreRequestError("invalid_response")
    return ContextViewResult(
        kind=arguments.kind, browser_link=link, presentation=presentation
    )


def _record_id(kind: str, presentation) -> str:
    if kind == "run":
        return presentation.run_id
    if kind == "question":
        return presentation.question.question_id
    return presentation.summary.report_id


def _describe_run(presentation: ForecastPresentation) -> str:
    primary = next(
        (p for p in presentation.points if p.node_id == presentation.primary_node_id),
        None,
    )
    answer = (
        f"First forecast point: {primary.point} {primary.unit} for "
        f"{primary.timestamp.isoformat()}"
        if primary and primary.point is not None
        else "No point forecast is available"
    )
    baseline = next(
        (
            p
            for p in presentation.points
            if primary
            and p.node_id == presentation.baseline_node_id
            and p.series_id == primary.series_id
            and p.timestamp == primary.timestamp
            and p.unit == primary.unit
        ),
        None,
    )
    comparator = (
        baseline.point
        if baseline and baseline.point is not None
        else "not available or not comparable"
    )
    coverage = (
        "results truncated"
        if presentation.truncated
        else "all available points included"
    )
    return (
        f"{answer}; baseline {comparator}; state {presentation.state}; "
        f"issued {presentation.as_of.isoformat()}; {coverage}."
    )


def _describe_question(presentation: QuestionPresentation) -> str:
    question = presentation.question
    refs = (
        ", ".join(
            f"{item.reference.target_type} {item.reference.target_id}"
            for item in presentation.references
        )
        or "no references"
    )
    return (
        f"Question {question.title}: {question.revision.meaning}; horizon "
        f"{question.revision.selection.horizon}; status {question.status}; "
        f"references: {refs}."
    )


def _describe_report(presentation: BacktestPresentation) -> str:
    summary = presentation.summary
    partitions = "; ".join(
        f"{p.partition}: evaluated {p.evaluated}, excluded {p.excluded}, "
        f"model MAE {p.model_mae}, baseline MAE {p.baseline_mae}"
        for p in summary.partitions
    )
    coverage = "; ".join(
        f"{c.partition} interval coverage {c.covered_cells} of {c.interval_cells}"
        for c in summary.partition_interval_coverage
    )
    ratio = (
        summary.relative_mae
        if summary.relative_mae is not None
        else f"unavailable ({summary.relative_mae_reason})"
    )
    return (
        f"Historical comparison: {summary.status}; horizon "
        f"{summary.selection.horizon}; final relative MAE {ratio} "
        f"({summary.final_comparison}). {partitions}. {coverage}. "
        f"{summary.interpretation_limit}"
    )


def _describe(kind: str, presentation) -> tuple[str, str]:
    if kind == "run" and isinstance(presentation, ForecastPresentation):
        return _describe_run(presentation), presentation.run_id
    if kind == "question" and isinstance(presentation, QuestionPresentation):
        return _describe_question(presentation), presentation.question.question_id
    if kind == "report" and isinstance(presentation, BacktestPresentation):
        return _describe_report(presentation), presentation.summary.report_id
    raise CoreRequestError("invalid_response")


def render_context_view(data: ContextViewResult, payload: dict) -> types.CallToolResult:
    link = data.browser_link
    if data.presentation is None:
        # Without a link, say why there is none and do not invite a console origin.
        text = (
            f"The presentation is too large to return through MCP. Open the record in the browser: {link.url}"
            if link
            else "The presentation is too large to return through MCP, so the view cannot show it. This result has no browser link: a link needs the optional local console."
        )
        return tool_result(payload, text)
    summary, record_id = _describe(data.kind, data.presentation)
    text = f"{summary[:4000]} ID {record_id}." + (
        f" Open in browser: {link.url}" if link else ""
    )
    rendered = tool_result(payload, text)
    if rendered.is_error:
        fallback = ContextViewResult(
            kind=data.kind,
            browser_link=link,
            presentation=None,
            unavailable_reason="result_too_large",
        )
        return tool_result(
            {"ok": True, "data": fallback.model_dump(mode="json")},
            f"{text} The full presentation exceeds the MCP result limit.",
        )
    return rendered


TOOLS = (
    Tool(
        "open_context_view",
        ContextViewArguments,
        ContextViewResult,
        "Show a saved run, question or backtest report by its exact ID: a text summary, and an embedded view in hosts that support MCP Apps. For kind report, resource_id is the report_id that summarize_backtest returns; for kind run it is the run_id. Pass browser_url only if the user names a local console origin: a browser link needs the optional local console, and without one the result has no link.",
    ),
    Tool(
        "get_browser_link",
        BrowserLinkArguments,
        BrowserLink,
        "Create a credential-free browser link, which needs the optional local console, to an existing question, run or backtest report in this workspace. The console runs only when the user starts it; pass browser_url only if the user names its loopback origin.",
    ),
)


async def delegate(context: ToolContext, name: str, arguments: Contract):
    client = context.client
    if name == "open_context_view":
        if not isinstance(arguments, ContextViewArguments):
            raise CoreRequestError("invalid_request")
        return await _context_view(client, arguments)
    if name == "get_browser_link":
        if not isinstance(arguments, BrowserLinkArguments):
            raise CoreRequestError("invalid_request")
        return await _get_browser_link(
            client, arguments.kind, arguments.resource_id, arguments.browser_url
        )
    raise CoreRequestError("unknown_tool")
