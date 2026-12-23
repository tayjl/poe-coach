"""`poecoach mcp`: the tools of tools.py over MCP (stdio). The only module that needs `mcp`."""

import argparse
import asyncio
import json
import logging
from typing import Any

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from poecoach import __version__, tools
from poecoach.cli.main import CommandError, open_services

INSTRUCTIONS = (
    "poe-coach knows the player's Path of Exile 2 character, worn gear, build and guide. Use it "
    "for questions about their own character: is this item better, what to look for, what to do "
    "next. Take every number from a tool result and never work out or guess one yourself. When a "
    "result has no Path of Building number, say you can't tell. Never sound surer than the "
    "result: only `certainty` `sure` with `checks_done` true is sure."
)


def _listed(tool: tools.Tool) -> types.Tool:
    return types.Tool(
        name=tool.name,
        description=tool.description,
        input_schema={
            "type": "object",
            "properties": {
                name: {"type": "string", "description": what} for name, what in tool.inputs.items()
            },
            "required": list(tool.inputs),
        },
        annotations=types.ToolAnnotations(
            read_only_hint=tool.read_only, destructive_hint=False, open_world_hint=False
        ),
    )


def _result(text: str, data: dict[str, Any] | None = None) -> types.CallToolResult:
    content = [types.TextContent(text=text)]
    if data is None:
        return types.CallToolResult(content=content, is_error=True)
    return types.CallToolResult(content=content, structured_content=data)


def _call(
    tool: tools.Tool, args: argparse.Namespace, arguments: dict[str, Any]
) -> types.CallToolResult:
    inputs = {name: arguments.get(name) for name in tool.inputs}
    if wrong := [name for name, value in inputs.items() if not isinstance(value, str)]:
        return _result(f"{tool.name} needs {' and '.join(wrong)} as text")
    try:
        # Opened for each call, as the CLI does: only then is a character, build or guide the
        # player has just changed in the app picked up.
        with open_services(args) as svc:
            data = tool.call(svc, **inputs)
    except CommandError as e:
        return _result(str(e))
    return _result(json.dumps(data, sort_keys=True), data)


def build_server(args: argparse.Namespace) -> Server:
    by_name = {tool.name: tool for tool in tools.TOOLS}
    one_at_a_time = asyncio.Lock()  # each call may start its own PoB, beside a running game

    async def list_tools(_ctx: Any, _params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[_listed(tool) for tool in tools.TOOLS])

    async def call_tool(_ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        tool = by_name.get(params.name)
        if tool is None:
            return _result(f"unknown tool: {params.name}")
        async with one_at_a_time:
            return await asyncio.to_thread(_call, tool, args, params.arguments or {})

    return Server(
        "poe-coach",
        version=__version__,
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def _serve(args: argparse.Namespace) -> None:
    server = build_server(args)
    async with stdio_server() as (read, write):  # also sends stray prints to stderr
        await server.run(read, write, server.create_initialization_options())


def serve(args: argparse.Namespace) -> None:
    """Serve until the client closes stdin."""
    logging.basicConfig()  # to stderr: stdout is the protocol's
    asyncio.run(_serve(args))
