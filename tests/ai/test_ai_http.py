import http.client
import io
import json
import logging
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from poecoach.ai import keys
from poecoach.ai.adapters import http_chat
from poecoach.ai.ask import ask
from poecoach.ai.brief import SYSTEM_PROMPT, CoachBrief, Fact
from poecoach.ai.registry import BUILT_IN

BRIEF = CoachBrief((Fact("gap.fire", {"points_under_cap": 40}),))
QUESTION = "What should I fix first?"
KEY = "sk-test-0123456789abcdef"
ANTHROPIC = next(p for p in BUILT_IN if p.name == "anthropic")
OPENAI = next(p for p in BUILT_IN if p.name == "openai").with_choice(model="some-model")


def sse(*events):
    lines = (e if isinstance(e, str) else f"data: {json.dumps(e)}" for e in events)
    return "".join(f"{line}\n\n" for line in lines).encode()


def chat(text=None, reason=None):
    delta = {} if text is None else {"content": text}
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}


def block(text):
    return {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}


def stop(reason="end_turn"):
    return {"type": "message_delta", "delta": {"stop_reason": reason}}, {"type": "message_stop"}


def text_of(chunks):
    return "".join(c.text for c in chunks if c.kind == "text")


class FakeResponse(io.BytesIO):
    status = 200


@pytest.fixture
def vendor(monkeypatch):
    """Stands in for the internet: gives the queued answer and keeps the requests."""

    class Opener:
        def __init__(self):
            self.requests = []
            self.answer = b""

        def open(self, request, timeout):
            self.requests.append(request)
            if isinstance(self.answer, Exception):
                raise self.answer
            return FakeResponse(self.answer)

        def fail(self, status, body=None, headers=None):
            message = http.client.HTTPMessage()
            for name, value in (headers or {}).items():
                message[name] = value
            raw = io.BytesIO(json.dumps(body or {}).encode())
            self.answer = urllib.error.HTTPError("https://x", status, "x", message, raw)

    fake = Opener()
    monkeypatch.setattr(http_chat, "_opener", lambda url: fake)
    keys.save_key("https://api.anthropic.com", KEY)
    keys.save_key("https://api.openai.com/v1", KEY)
    return fake


@pytest.fixture
def server():
    """A real server on this PC, for what only a real connection shows."""
    started = []

    def start(respond):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                seen.append((self.path, dict(self.headers), body))
                respond(self)

            do_GET = do_POST

            def log_message(self, *args):
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_port}/v1", seen

    yield start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def stream_headers(handler):
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.end_headers()


def test_anthropic_request_and_stream(vendor):
    vendor.answer = sse(
        {"type": "message_start", "message": {}},
        "event: ping\ndata: " + json.dumps({"type": "ping"}),
        {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hm"}},
        block("Fix "),
        block("fire é."),
        {"type": "something_new"},
        *stop(),
    )
    chunks = list(ask(BRIEF, QUESTION, ANTHROPIC))
    assert [c.text for c in chunks if c.kind == "text"] == ["Fix ", "fire é."]
    assert (chunks[-1].kind, chunks[-1].code) == ("done", "")

    (request,) = vendor.requests
    assert request.full_url == "https://api.anthropic.com/v1/messages"
    assert request.get_header("X-api-key") == KEY
    assert request.get_header("Anthropic-version") == "2026-10-21"
    body = json.loads(request.data)
    assert body["model"] == "claude-sonnet-5-6" and body["stream"] is True
    assert body["system"] == SYSTEM_PROMPT
    assert "gap.fire" in body["messages"][0]["content"]


def test_chat_request_and_stream(vendor):
    vendor.answer = sse(
        ": OPENROUTER PROCESSING",
        {"choices": [{"delta": {"role": "assistant", "content": ""}, "finish_reason": None}]},
        chat("Fix "),
        chat("fire."),
        chat(reason="stop"),
        {"choices": [], "usage": {"total_tokens": 3}},
        "data: [DONE]",
    )
    chunks = list(ask(BRIEF, QUESTION, OPENAI))
    assert text_of(chunks) == "Fix fire." and chunks[-1].kind == "done"

    (request,) = vendor.requests
    assert request.full_url == "https://api.openai.com/v1/chat/completions"
    assert request.get_header("Authorization") == f"Bearer {KEY}"
    body = json.loads(request.data)
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert set(body) == {"model", "messages", "stream"}


@pytest.mark.parametrize(
    ("profile", "events", "end"),
    [
        (ANTHROPIC, [block("a"), *stop("max_tokens")], ("done", "cut_short")),
        (ANTHROPIC, [block("a"), *stop("refusal")], ("error", "refused")),
        (ANTHROPIC, [block("a")], ("error", "connection")),
        (
            ANTHROPIC,
            [block("a"), {"type": "error", "error": {"type": "overloaded_error"}}],
            ("error", "overloaded"),
        ),
        (OPENAI, [chat("a"), chat(reason="length"), "data: [DONE]"], ("done", "cut_short")),
        (OPENAI, [chat("a"), chat(reason="content_filter")], ("error", "refused")),
        (OPENAI, [chat("a")], ("error", "connection")),
        (OPENAI, [chat("a"), chat(reason="stop")], ("done", "")),  # a server without [DONE]
        (OPENAI, [chat("a"), {"error": {"code": 502, "message": "x"}}], ("error", "overloaded")),
        (OPENAI, ["data: [DONE]"], ("error", "empty")),
    ],
)
def test_how_a_stream_can_end(vendor, profile, events, end):
    vendor.answer = sse(*events)
    last = list(ask(BRIEF, QUESTION, profile))[-1]
    assert (last.kind, last.code) == end


@pytest.mark.parametrize(
    ("status", "body", "headers", "code", "words"),
    [
        (401, None, None, "key", "didn't accept the API key"),
        (402, None, None, "billing", "no credit"),
        (403, None, None, "permission", "isn't allowed"),
        (404, {"error": {"message": "model: nope"}}, None, "not_found", "model: nope"),
        (429, None, {"Retry-After": "20"}, "rate_limit", "in 20 seconds"),
        (
            429,
            {"error": {"details": {"error_code": "enforced_spend_limit_reached"}}},
            None,
            "billing",
            "spending limit",
        ),
        (529, None, None, "overloaded", "busy"),
        (400, {"error": {"message": f"bad {KEY}"}}, None, "server", "bad [key]"),
    ],
)
def test_error_messages(vendor, status, body, headers, code, words):
    vendor.fail(status, body, headers)
    (end,) = ask(BRIEF, QUESTION, ANTHROPIC)
    assert (end.kind, end.code) == ("error", code)
    assert words in end.text
    assert KEY not in end.text


def test_an_error_that_quotes_the_key_is_not_passed_on(vendor, caplog):
    caplog.set_level(logging.DEBUG)
    for error in (ValueError(f"Invalid header value b'{KEY}'"), OSError(KEY)):
        vendor.answer = error
        (end,) = ask(BRIEF, "my private question", ANTHROPIC)
        assert end.kind == "error"
        assert KEY not in end.text + repr(end)
    assert "ask anthropic" in caplog.text
    for private in (KEY, "private question", "gap.fire"):
        assert private not in caplog.text


def test_no_key_and_no_model(vendor, ring):
    ring.saved.clear()
    assert [c.code for c in ask(BRIEF, QUESTION, ANTHROPIC)] == ["no_key"]
    keys.save_key("https://api.openai.com/v1", KEY)
    no_model = next(p for p in BUILT_IN if p.name == "openai")
    assert [c.code for c in ask(BRIEF, QUESTION, no_model)] == ["no_model"]
    assert vendor.requests == []


def test_a_local_server_needs_no_key(server):
    def respond(handler):
        stream_headers(handler)
        handler.wfile.write(sse(chat("Hello"), chat(reason="stop"), "data: [DONE]"))

    url, seen = server(respond)
    chunks = list(ask(BRIEF, QUESTION, OPENAI.with_choice(base_url=url)))
    assert text_of(chunks) == "Hello" and chunks[-1].kind == "done"
    path, headers, _ = seen[0]
    assert path == "/v1/chat/completions"
    assert "Authorization" not in headers
    assert headers["User-Agent"].startswith("poe-coach/")


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_another_host_is_refused(server, status):
    def answer(handler):
        stream_headers(handler)

    other_url, other_seen = server(answer)

    def respond(handler):
        handler.send_response(status)
        handler.send_header("Location", other_url)
        handler.end_headers()

    url, seen = server(respond)
    keys.save_key(url, KEY)
    (end,) = ask(BRIEF, QUESTION, OPENAI.with_choice(base_url=url))
    assert (end.kind, end.code) == ("error", "redirect")
    assert seen[0][1]["Authorization"] == f"Bearer {KEY}"  # its own address got the key
    assert other_seen == []  # the other one got nothing at all


def test_cancel_while_the_server_is_silent(server):
    gone = threading.Event()

    def respond(handler):
        stream_headers(handler)
        handler.wfile.write(sse(chat("Hel")))
        try:
            handler.connection.settimeout(20)
            if handler.connection.recv(1) == b"":
                gone.set()
        except OSError:
            gone.set()

    url, _ = server(respond)
    cancel, chunks = threading.Event(), []
    for chunk in ask(BRIEF, QUESTION, OPENAI.with_choice(base_url=url), cancel):
        chunks.append(chunk)
        if chunk.kind == "text":
            cancel.set()
            started = time.monotonic()
    assert chunks[-1].kind == "cancelled"
    assert time.monotonic() - started < 2
    assert gone.wait(5)  # the connection was really closed


def test_a_server_that_is_not_running():
    profile = OPENAI.with_choice(base_url="http://127.0.0.1:9/v1")
    (end,) = ask(BRIEF, QUESTION, profile)
    assert end.code == "connection"
    assert "http://127.0.0.1:9" in end.text and "Is it running?" in end.text
