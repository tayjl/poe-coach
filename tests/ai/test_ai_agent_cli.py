import json
import logging
import sys
import threading
import time
from pathlib import Path

import pytest

from poecoach.ai.ask import ask
from poecoach.ai.brief import SYSTEM_PROMPT, CoachBrief, Fact
from poecoach.ai.registry import BUILT_IN

FAKE_AGENT = Path(__file__).with_name("fake_agent.py")
BRIEF = CoachBrief((Fact("gap.fire", {"points_under_cap": 40}),))
QUESTION = "What should I fix first?"
windows = pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe")


def text_of(chunks):
    return "".join(c.text for c in chunks if c.kind == "text")


def replay(agent, tmp_path, output, events, exit_code=0):
    lines = [e if isinstance(e, str) else json.dumps(e) for e in events]
    path = tmp_path / "events.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    profile = agent("replay", str(path), str(exit_code), output=output)
    return list(ask(BRIEF, QUESTION, profile))


def test_streams_the_answer_as_it_comes(agent):
    arrivals = []
    chunks = []
    for chunk in ask(BRIEF, QUESTION, agent("stream")):
        arrivals.append(time.monotonic())
        chunks.append(chunk)
    assert text_of(chunks) == "Fire is 40% short é"
    assert chunks[-1].kind == "done"
    assert arrivals[-1] - arrivals[0] > 0.4  # the first piece didn't wait for the last


def test_stdin_holds_instructions_then_data_then_question(agent):
    seen = json.loads(text_of(ask(BRIEF, QUESTION, agent("report"))))
    text = seen["stdin"]
    assert text.startswith(SYSTEM_PROMPT)
    assert SYSTEM_PROMPT.count("<facts>\n") == 0
    assert text.index("\n<facts>\n") < text.index("gap.fire", len(SYSTEM_PROMPT))
    assert text.index("</facts>") < text.index("<question>") < text.index(QUESTION)


def test_runs_in_an_empty_folder_that_is_gone_afterwards(agent):
    seen = json.loads(text_of(ask(BRIEF, QUESTION, agent("report", env=(("EXTRA", "1"),)))))
    assert seen["files"] == []
    assert seen["extra"] == "1"
    assert not Path(seen["cwd"]).exists()
    assert Path.cwd() != Path(seen["cwd"])


def test_system_file_and_model_and_prompt_placeholders(agent):
    profile = agent(
        "report",
        "--system",
        "{system_file}",
        "{prompt}",
        default_model="vendor/model-1",
        model_args=("--model", "{model}"),
    )
    question = 'a "quoted" {model} & {system_file} %PATH% question'
    seen = json.loads(text_of(ask(BRIEF, question, profile)))
    assert seen["system"] == SYSTEM_PROMPT
    assert question in seen["args"][2]  # one argument, exactly as typed, nothing filled in
    assert "You answer questions" not in seen["args"][2]
    assert seen["args"][3:] == ["--model", "vendor/model-1"]
    assert seen["stdin"] == ""


@windows
def test_a_cmd_shim_gets_the_prompt_on_stdin_but_never_as_an_argument(agent, bin_dir, tmp_path):
    shim = bin_dir / "shimmed.cmd"
    shim.write_text(f'@"{sys.executable}" -I "{FAKE_AGENT}" %*\r\n')
    planted = tmp_path / "planted.txt"
    question = f'" & echo x > "{planted}" & "'
    seen = json.loads(text_of(ask(BRIEF, question, agent("x", command=("shimmed", "report")))))
    assert question in seen["stdin"]

    end = list(ask(BRIEF, question, agent("x", command=("shimmed", "report", "{prompt}"))))[-1]
    assert (end.kind, end.code) == ("error", "command")
    assert "Remove {prompt}" in end.text
    assert not planted.exists()


def test_timeout(agent):
    started = time.monotonic()
    chunks = list(ask(BRIEF, QUESTION, agent("hang", timeout_s=5.0)))
    assert text_of(chunks) == "thinking"
    assert (chunks[-1].kind, chunks[-1].code) == ("error", "timeout")
    assert time.monotonic() - started < 15


def alive(beats):
    before = beats.stat().st_size
    time.sleep(0.5)
    return beats.stat().st_size > before


def test_cancel_ends_the_whole_process_tree(agent, tmp_path):
    beats, cancel = tmp_path / "beats", threading.Event()
    chunks = []
    for chunk in ask(BRIEF, QUESTION, agent("tree", str(beats)), cancel):
        chunks.append(chunk)
        if chunk.kind == "text":
            assert alive(beats)
            cancel.set()
    assert chunks[-1].kind == "cancelled"
    assert not alive(beats)


def test_closing_the_iterator_ends_the_whole_process_tree(agent, tmp_path):
    beats = tmp_path / "beats"
    answer = ask(BRIEF, QUESTION, agent("tree", str(beats)))
    assert next(answer).text == "started"
    answer.close()
    assert not alive(beats)


def test_a_helper_left_behind_does_not_hold_up_the_answer(agent, tmp_path):
    beats, started = tmp_path / "beats", time.monotonic()
    chunks = list(ask(BRIEF, QUESTION, agent("orphan", str(beats))))
    assert text_of(chunks) == "started"
    assert chunks[-1].kind == "done"
    assert time.monotonic() - started < 15
    assert not alive(beats)


def test_failure_shows_the_agents_own_words_without_a_key(agent):
    (end,) = ask(BRIEF, QUESTION, agent("fail"))
    assert (end.kind, end.code) == ("error", "agent")
    assert "Not signed in." in end.text
    assert "sk-test" not in end.text and "\x1b" not in end.text


def test_huge_output_is_stopped(agent):
    chunks = list(ask(BRIEF, QUESTION, agent("huge")))
    assert (chunks[-1].kind, chunks[-1].code) == ("error", "too_long")
    assert len(text_of(chunks)) <= 200_000


def test_an_agent_that_reads_nothing(agent):
    brief = CoachBrief(tuple(Fact(f"x.{i}", {"v": "y" * 100}) for i in range(2000)))
    chunks = list(ask(brief, QUESTION, agent("deaf")))
    assert text_of(chunks) == "ok" and chunks[-1].kind == "done"


def test_no_answer_and_not_installed(agent):
    (end,) = ask(BRIEF, QUESTION, agent("silent"))
    assert (end.kind, end.code) == ("error", "empty")
    (end,) = ask(BRIEF, QUESTION, agent("x", command=("no-such-agent",)))
    assert (end.kind, end.code) == ("error", "not_found")
    (end,) = ask(BRIEF, "  ", agent("stream"))
    assert (end.kind, end.code) == ("error", "question")


def test_nothing_private_is_logged(agent, caplog):
    caplog.set_level(logging.DEBUG)
    list(ask(BRIEF, "my private question", agent("report")))
    list(ask(BRIEF, "my private question", agent("fail")))
    assert "ask fake: exit 3" in caplog.text
    for private in ("private question", "gap.fire", "sk-test", "Not signed in"):
        assert private not in caplog.text


def delta(text):
    inner = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}
    return {"type": "stream_event", "event": inner}


def test_claude_events(agent, tmp_path):
    thinking = {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "h"}}
    ok = {"type": "result", "subtype": "success", "is_error": False, "result": "Fix fire."}
    events = [
        {"type": "system", "subtype": "init"},
        {"type": "stream_event", "event": thinking},
        "a stray notice",
        delta("Fix "),
        delta("fire."),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fix fire."}]}},
        ok,
    ]
    chunks = replay(agent, tmp_path, "claude_stream", events)
    assert [c.text for c in chunks if c.kind == "text"] == ["Fix ", "fire."]
    assert chunks[-1].kind == "done"
    # without partial messages, the result line is the answer
    assert text_of(replay(agent, tmp_path, "claude_stream", [ok])) == "Fix fire."


def test_claude_error_in_a_successful_result(agent, tmp_path):
    result = {"type": "result", "subtype": "success", "is_error": True, "result": "Please log in"}
    (end,) = replay(agent, tmp_path, "claude_stream", [result])
    assert (end.kind, end.code) == ("error", "agent")
    assert "Please log in" in end.text


def test_codex_events(agent, tmp_path):
    def message(text):
        return {"type": "item.completed", "item": {"type": "agent_message", "text": text}}

    events = [
        {"type": "thread.started", "thread_id": "1"},
        {"type": "turn.started"},
        {"type": "error", "message": "Reconnecting... 1/5"},
        {"type": "item.completed", "item": {"type": "reasoning", "text": "hm"}},
        message("One."),
        message("Two."),
        {"type": "turn.completed", "usage": {}},
    ]
    chunks = replay(agent, tmp_path, "codex_jsonl", events)
    assert text_of(chunks) == "One.\n\nTwo." and chunks[-1].kind == "done"

    failed = [{"type": "turn.failed", "error": {"message": "usage limit reached"}}]
    (end,) = replay(agent, tmp_path, "codex_jsonl", failed, exit_code=1)
    assert end.kind == "error" and "usage limit reached" in end.text


def test_opencode_events(agent, tmp_path):
    def part(id_, text):
        return {"type": "text", "part": {"id": id_, "messageID": "m", "type": "text", "text": text}}

    events = [{"type": "step_start"}, part("a", "One"), part("a", " more."), part("b", "Two.")]
    chunks = replay(agent, tmp_path, "opencode_json", events)
    assert text_of(chunks) == "One more.\n\nTwo." and chunks[-1].kind == "done"

    error = [{"type": "error", "error": {"type": "unknown", "message": "No model"}}]
    (end,) = replay(agent, tmp_path, "opencode_json", error, exit_code=1)
    assert end.kind == "error" and "No model" in end.text


@pytest.mark.parametrize(
    ("output", "event"),
    [
        (
            "claude_stream",
            {
                "type": "stream_event",
                "event": {"type": "content_block_start", "content_block": {"type": "tool_use"}},
            },
        ),
        ("codex_jsonl", {"type": "item.started", "item": {"type": "command_execution"}}),
        ("opencode_json", {"type": "tool_use", "part": {"tool": "bash"}}),
    ],
)
def test_a_tool_call_stops_the_agent(agent, tmp_path, output, event):
    (end,) = replay(agent, tmp_path, output, [event])
    assert (end.kind, end.code) == ("error", "tool")


def test_built_in_commands_never_put_the_question_on_the_command_line():
    for profile in BUILT_IN:
        assert not any("{prompt}" in part for part in profile.command)
