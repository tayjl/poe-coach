"""Streaming chat over HTTP: Anthropic Messages, and the OpenAI chat format many servers speak."""

from __future__ import annotations

import http.client
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

from poecoach import __version__
from poecoach.ai import AiError, Chunk
from poecoach.ai.adapters import Feed
from poecoach.ai.brief import Prompt
from poecoach.ai.keys import Secret, check_base_url, is_local, key_for, origin, redact
from poecoach.ai.profile import AdapterProfile

log = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2026-10-21"
# The model's thinking counts towards this too, so it is far more than an answer needs.
_MAX_TOKENS = 8000
_MAX_LINE = 1_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry the key and the brief to another address, so none is followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _opener(url: str) -> urllib.request.OpenerDirector:
    handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
    if is_local(url):
        handlers.append(urllib.request.ProxyHandler({}))  # this PC is never behind a proxy
    return urllib.request.build_opener(*handlers)


def run(profile: AdapterProfile, prompt: Prompt, cancel: threading.Event) -> Iterator[Chunk]:
    """Text chunks, then a done chunk. AiError for anything else, a cancel included."""
    url = check_base_url(profile.base_url)
    key = key_for(url, profile.env_vars)
    if key is None and not is_local(url):
        text = f"{profile.display_name} needs an API key. Add one in Settings."
        raise AiError("no_key", text)
    if not profile.default_model:
        raise AiError("no_model", f"Choose a model for {profile.display_name} in Settings.")
    anthropic = profile.api_mode == "anthropic_messages"
    request = (_anthropic_request if anthropic else _chat_request)(profile, prompt, url, key)
    feed = Feed(cancel, profile.timeout_s)
    worker = _Worker(profile, request, url, key, feed)
    threading.Thread(target=worker.run, daemon=True, name="ai-http").start()
    started = time.monotonic()
    try:
        events = _events(feed)
        yield from (_read_anthropic if anthropic else _read_chat)(events, profile, key)
    finally:
        feed.stop()
        worker.hang_up()
        took = time.monotonic() - started
        log.info("ask %s: status %s after %.1f s", profile.name, worker.status, took)


def _request(url: str, body: dict[str, Any], secrets: dict[str, str]) -> urllib.request.Request:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": f"poe-coach/{__version__}",
        },
        method="POST",
    )
    for name, value in secrets.items():
        request.add_unredirected_header(name, value)
    return request


def _anthropic_request(
    profile: AdapterProfile, prompt: Prompt, url: str, key: Secret | None
) -> urllib.request.Request:
    body = {
        "model": profile.default_model,
        "max_tokens": _MAX_TOKENS,
        "system": prompt.system,
        "messages": [{"role": "user", "content": prompt.user}],
        "stream": True,
    }
    request = _request(f"{url}/v1/messages", body, {"X-Api-Key": key.reveal()} if key else {})
    request.add_header("Anthropic-Version", ANTHROPIC_VERSION)
    return request


def _chat_request(
    profile: AdapterProfile, prompt: Prompt, url: str, key: Secret | None
) -> urllib.request.Request:
    # No length limit: the field's name differs between servers and models.
    body = {
        "model": profile.default_model,
        "messages": [
            {"role": "system", "content": prompt.system},
            {"role": "user", "content": prompt.user},
        ],
        "stream": True,
    }
    secrets = {"Authorization": f"Bearer {key.reveal()}"} if key else {}
    return _request(f"{url}/chat/completions", body, secrets)


class _Worker:
    """Sends the request and reads the stream on its own thread, where it may block."""

    def __init__(
        self,
        profile: AdapterProfile,
        request: urllib.request.Request,
        url: str,
        key: Secret | None,
        feed: Feed,
    ) -> None:
        self._profile = profile
        self._request = request
        self._url = url
        self._key = key
        self._feed = feed
        self._response: Any = None
        self.status: int | None = None  # None: no answer from the server

    def run(self) -> None:
        name = self._profile.display_name
        try:
            opener = _opener(self._url)
            with opener.open(self._request, timeout=self._profile.timeout_s) as response:
                self._response = response
                self.status = response.status
                if self._feed.stopped:  # cancelled while it connected
                    return
                for data in _sse(response):
                    if not self._feed.put(data):
                        return
            result = None
        except AiError as e:
            result = e
        except urllib.error.HTTPError as e:
            self.status = e.code
            result = _http_error(e, name, self._key)
        except (OSError, http.client.HTTPException) as e:
            # The type only: the text of some of these errors holds a header, so the key.
            log.info("ask %s: %s", self._profile.name, type(e).__name__)
            result = _unreachable(self._url, name, started=self.status is not None)
        except Exception as e:
            result = AiError("unexpected", f"{name} failed ({type(e).__name__}).")
        self._feed.put(result)

    def hang_up(self) -> None:
        """Wake a read that is still waiting. close() would wait for it instead."""
        try:
            self._response.fp.raw._sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass  # finished, or never connected; the socket's own timeout ends the thread


def _sse(response: Any) -> Iterator[str]:
    """The data of each server-sent event; comments and other fields are skipped."""
    data: list[str] = []
    while line := response.readline(_MAX_LINE):
        if len(line) >= _MAX_LINE:
            raise AiError("too_long", "The answer was far too long, so it was stopped.")
        text = line.decode("utf-8", "replace").rstrip("\r\n")
        if text.startswith("data:"):
            data.append(text[5:].removeprefix(" "))
        elif not text and data:
            yield "\n".join(data)
            data = []
    if data:
        yield "\n".join(data)


def _events(feed: Feed) -> Iterator[dict[str, Any]]:
    """The decoded events; an empty one stands for the [DONE] line."""
    for data in feed.items():
        if data.strip() == "[DONE]":
            yield {}
            return
        try:
            event = json.loads(data)
        except ValueError:
            continue
        if isinstance(event, dict) and event:
            yield event


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _read_anthropic(
    events: Iterator[dict[str, Any]], profile: AdapterProfile, key: Secret | None
) -> Iterator[Chunk]:
    reason = None
    for event in events:
        kind, delta = event.get("type"), _dict(event.get("delta"))
        if kind == "content_block_delta" and delta.get("type") == "text_delta":
            if isinstance(text := delta.get("text"), str) and text:
                yield Chunk("text", text)
        elif kind == "message_delta":
            reason = delta.get("stop_reason") or reason
        elif kind == "error":
            raise _stream_error(_dict(event.get("error")), profile.display_name, key)
        elif kind == "message_stop":
            if reason == "refusal":
                raise AiError("refused", "The model declined to answer that.")
            yield Chunk("done", code="cut_short" if reason == "max_tokens" else "")
            return
    raise _broken_off(profile.display_name)


def _read_chat(
    events: Iterator[dict[str, Any]], profile: AdapterProfile, key: Secret | None
) -> Iterator[Chunk]:
    reason = None
    for event in events:
        if not event:
            break
        if event.get("error"):
            raise _stream_error(_dict(event["error"]), profile.display_name, key)
        choices = event.get("choices")
        choice = _dict(choices[0]) if isinstance(choices, list) and choices else {}
        if isinstance(text := _dict(choice.get("delta")).get("content"), str) and text:
            yield Chunk("text", text)
        reason = choice.get("finish_reason") or reason
    else:
        if reason is None:  # neither a [DONE] nor a finish reason
            raise _broken_off(profile.display_name)
    if reason == "content_filter":
        raise AiError("refused", "The model declined to answer that.")
    yield Chunk("done", code="cut_short" if reason == "length" else "")


# -- messages -----------------------------------------------------------------------------


def _broken_off(name: str) -> AiError:
    return AiError("connection", f"{name} broke off before the answer was finished.")


def _busy(name: str) -> AiError:
    return AiError("overloaded", f"{name} is busy right now. Try again in a moment.")


def _unreachable(url: str, name: str, started: bool) -> AiError:
    if started:
        return _broken_off(name)
    hint = "Is it running?" if is_local(url) else "Check your connection."
    return AiError("connection", f"Couldn't reach {origin(url)}. {hint}")


def _detail(error: dict[str, Any], key: Secret | None) -> str:
    message = error.get("message")
    text = redact(" ".join(message.split()), key) if isinstance(message, str) else ""
    return text if len(text) <= 200 else text[:199] + "…"


def _stream_error(error: dict[str, Any], name: str, key: Secret | None) -> AiError:
    """An error in the middle of a stream that began with status 200."""
    if error.get("type") == "overloaded_error" or error.get("code") in (429, 502, 503, 529):
        return _busy(name)
    detail = _detail(error, key)
    return AiError("server", f"{name} stopped with an error: {detail or 'no reason given'}")


def _http_error(e: urllib.error.HTTPError, name: str, key: Secret | None) -> AiError:
    status = e.code
    try:
        body = json.loads(e.read(65536))
    except Exception:
        body = {}
    finally:
        e.close()
    error = _dict(_dict(body).get("error"))
    if 300 <= status < 400:
        text = f"{name} tried to send the request to another address, so it was stopped."
        return AiError("redirect", f"{text} Check the address in Settings.")
    if status == 401:
        return AiError("key", f"{name} didn't accept the API key. Check it in Settings.")
    if status == 402:
        return AiError("billing", f"There is no credit left on your {name} account.")
    if status == 403:
        return AiError("permission", f"Your {name} key isn't allowed to use this model.")
    if status == 429:
        if _dict(error.get("details")).get("error_code") == "enforced_spend_limit_reached":
            return AiError("billing", f"Your {name} spending limit has been reached.")
        wait = (e.headers.get("Retry-After") or "") if e.headers else ""
        when = f"in {wait} seconds" if wait.isdecimal() and len(wait) < 6 else "in a while"
        return AiError("rate_limit", f"{name} has had too many requests. Try again {when}.")
    if status in (500, 502, 503, 504, 529):
        return _busy(name)
    detail = _detail(error, key)
    if status == 404:
        text = f"{name} doesn't know this model or address. Check both in Settings."
        return AiError("not_found", f"{text} ({detail})" if detail else text)
    return AiError("server", f"{name} refused the request ({status}). {detail}".strip())
