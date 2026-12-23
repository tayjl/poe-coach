"""One question, one streamed answer; and the saved conversations."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

from poecoach.ai import AiError, Chunk
from poecoach.ai.adapters import agent_cli, http_chat
from poecoach.ai.brief import CoachBrief, build_prompt
from poecoach.ai.profile import AdapterProfile

log = logging.getLogger(__name__)

_MAX_ANSWER = 200_000  # characters
_MAX_TITLE = 60


def ask(
    brief: CoachBrief,
    question: str,
    profile: AdapterProfile,
    cancel: threading.Event | None = None,
) -> Iterator[Chunk]:
    """Text chunks, then exactly one done, error or cancelled chunk. It doesn't raise.

    Blocking: iterate it off the UI thread. Set `cancel` from any thread to stop within about
    0.1 s; closing the iterator early stops the work too. Each question stands alone: earlier
    messages aren't sent.
    """
    size = 0
    end = Chunk("done")
    try:
        prompt = build_prompt(brief, question)
        run = agent_cli.run if profile.kind == "agent_cli" else http_chat.run
        stream = run(profile, prompt, cancel or threading.Event())
        try:
            for chunk in stream:
                if chunk.kind != "text":
                    end = chunk
                    continue
                size += len(chunk.text)
                if size > _MAX_ANSWER:
                    raise AiError("too_long", "The answer was far too long, so it was stopped.")
                # half a surrogate pair can be neither shown nor saved
                yield Chunk("text", chunk.text.encode("utf-8", "replace").decode())
        finally:
            stream.close()
        if not size:
            raise AiError("empty", f"{profile.display_name} sent an empty answer.")
    except AiError as e:
        end = Chunk("cancelled" if e.code == "cancelled" else "error", str(e), e.code)
    except Exception as e:
        # the type only: an unexpected error's text could hold anything
        log.error("ask %s failed: %s", profile.name, type(e).__name__)
        end = Chunk("error", f"Something went wrong ({type(e).__name__}).", "unexpected")
    yield end


# -- saved conversations (tables ai_threads and ai_messages) --------------------------------


@dataclass(frozen=True)
class Thread:
    id: int
    title: str
    created_at: str
    character: str | None = None  # who it was asked about
    whole: bool = False  # it has a whole answer: not stopped, failed or missing


@dataclass(frozen=True)
class Message:
    id: int
    role: str  # user | assistant
    content: str
    ts: str
    backend: str | None = None  # the display name of what answered, and its model if one was chosen
    model: str | None = None
    problem: str | None = None  # why the answer is not a whole one


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_thread(conn: sqlite3.Connection, question: str, character: str | None = None) -> int:
    """A thread named after its first question. The question itself is saved by add_message."""
    title = " ".join(question.split())
    if len(title) > _MAX_TITLE:
        title = title[: _MAX_TITLE - 1] + "…"
    with conn:
        row = conn.execute(
            "INSERT INTO ai_threads (title, created_at, character) VALUES (?, ?, ?)",
            (title, _now(), character),
        )
    return row.lastrowid


def add_message(
    conn: sqlite3.Connection,
    thread_id: int,
    role: str,
    content: str,
    *,
    backend: str | None = None,
    model: str | None = None,
    problem: str | None = None,
) -> int:
    with conn:
        row = conn.execute(
            "INSERT INTO ai_messages (thread_id, role, content, ts, backend, model, problem) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (thread_id, role, content, _now(), backend, model, problem),
        )
    return row.lastrowid


def threads(conn: sqlite3.Connection, limit: int = 50) -> list[Thread]:
    """Newest first."""
    rows = conn.execute(
        "SELECT id, title, created_at, character, EXISTS (SELECT 1 FROM ai_messages m "
        "WHERE m.thread_id = t.id AND m.role = 'assistant' AND m.problem IS NULL) "
        "FROM ai_threads t ORDER BY id DESC LIMIT ?",
        (max(0, limit),),
    )
    return [Thread(id_, title or "", at, who, bool(ok)) for id_, title, at, who, ok in rows]


def messages(conn: sqlite3.Connection, thread_id: int) -> list[Message]:
    """Oldest first."""
    rows = conn.execute(
        "SELECT id, role, content, ts, backend, model, problem FROM ai_messages "
        "WHERE thread_id = ? ORDER BY id",
        (thread_id,),
    )
    return [Message(*row) for row in rows]


def delete_thread(conn: sqlite3.Connection, thread_id: int) -> None:
    with conn:
        conn.execute("DELETE FROM ai_messages WHERE thread_id = ?", (thread_id,))
        conn.execute("DELETE FROM ai_threads WHERE id = ?", (thread_id,))
