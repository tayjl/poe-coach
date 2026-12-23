"""`poecoach mcp` as a real subprocess, spoken to with the SDK's own client."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from poecoach import tools
from poecoach.cli.main import main
from poecoach.core.models import SCHEMA

FIX = Path(__file__).parents[1] / "fixtures"
RUN = "import sys; from poecoach.cli.main import main; sys.exit(main())"
ITEM = next((FIX / "items").glob("20_*.txt"))


def _session(opts, talk, mode="auto"):
    """Start the server, run `talk(client)` and return its result."""
    pytest.importorskip("mcp", reason="needs the mcp extra: uv sync --extra mcp")
    from mcp import Client, StdioServerParameters

    server = StdioServerParameters(
        command=sys.executable,
        args=["-c", RUN, "mcp", *opts],
        env={"LOCALAPPDATA": os.environ["LOCALAPPDATA"]},  # the test's own, set by `opts`
    )

    async def run():
        async with Client(server, mode=mode) as client:
            return await talk(client)

    return asyncio.run(asyncio.wait_for(run(), 60))


def _without_time(data):
    if data.get("verdict"):
        data["verdict"]["created_at"] = None
    return data


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # 2026-07-28, and the older handshake
def test_lists_every_tool_of_the_table(opts, caplog, mode):
    async def talk(client):
        return (await client.list_tools()).tools, client.instructions

    listed, instructions = _session(opts, talk, mode)
    assert [t.name for t in listed] == [t.name for t in tools.TOOLS]
    assert {t.name for t in listed if not t.annotations.read_only_hint} == {"evaluate_item"}
    assert not any(t.annotations.destructive_hint for t in listed)
    schemas = {t.name: t.input_schema for t in listed}
    assert schemas["evaluate_item"]["required"] == ["text"]
    assert schemas["status"]["properties"] == {}
    assert "never work out or guess" in instructions
    assert not caplog.records  # the client logs any stdout line that isn't the protocol


def test_each_tool_gives_the_same_json_as_the_cli(capsys, opts, with_build):
    inputs = {"evaluate_item": {"text": ITEM.read_text(encoding="utf-8")}}
    files = {"evaluate_item": [str(ITEM)]}

    async def talk(client):
        return {t.name: await client.call_tool(t.name, inputs.get(t.name, {})) for t in tools.TOOLS}

    results = _session(opts, talk)
    for tool in tools.TOOLS:
        main([*tool.command.split(), "--json", *files.get(tool.name, []), *opts])
        cli = _without_time(json.loads(capsys.readouterr().out))
        result = results[tool.name]
        assert not result.is_error and cli["schema"] == SCHEMA
        assert _without_time(json.loads(result.content[0].text)) == cli
        assert _without_time(result.structured_content) == cli


def test_a_change_made_in_the_app_is_seen_by_the_next_call(opts):
    from poecoach.core.services import Services

    def switch():
        svc = Services(*opts[1::2])
        svc.create_pair("OtherChar", activate=True)
        svc.close()

    async def talk(client):
        before = await client.call_tool("status")
        await asyncio.to_thread(switch)
        return before, await client.call_tool("status")

    before, after = _session(opts, talk)
    assert before.structured_content["character"] == "TestLich"
    assert after.structured_content["character"] == "OtherChar"


def test_a_busy_database_is_a_tool_error_and_the_server_lives_on(opts):
    async def talk(client):
        with closing(sqlite3.connect(opts[1], isolation_level=None)) as rival:
            rival.execute("BEGIN IMMEDIATE")
            rival.execute("UPDATE schema_version SET name = name")
            busy = await client.call_tool("status")  # waits out the 5 s busy timeout
        return busy, await client.call_tool("status")

    busy, after = _session(opts, talk)
    assert busy.is_error
    assert busy.content[0].text == "database is busy, try again (database is locked)"
    assert not after.is_error and after.structured_content["character"] == "TestLich"


def test_a_damaged_database_and_bad_calls_are_tool_errors(opts, tmp_path):
    damaged = tmp_path / "damaged.db"
    damaged.write_bytes(b"garbage " * 1000)

    async def talk(client):
        return [
            await client.call_tool("status"),
            await client.call_tool("evaluate_item", {}),
            await client.call_tool("nope"),
        ]

    results = _session(["--db", str(damaged), *opts[2:]], talk)
    assert all(r.is_error for r in results)
    texts = [r.content[0].text for r in results]
    assert texts[0].startswith("could not open the database: ")
    assert texts[1:] == ["evaluate_item needs text as text", "unknown tool: nope"]


def test_without_the_mcp_package_it_says_how_to_install_it(capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp", None)  # as if it were not installed
    assert main(["mcp"]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and "uv sync --extra mcp" in err


def test_other_commands_never_import_mcp(opts):
    code = (
        "import sys; from poecoach.cli.main import main; main(); "
        "sys.exit(any(m.split('.')[0] in ('mcp', 'pydantic') for m in sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", code, "status", *opts], capture_output=True)
    assert done.returncode == 0, done.stderr
