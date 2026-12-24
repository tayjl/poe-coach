"""Who the game is showing, from stored log events. Pure: no DB, no IO.

Only signals (level, death, own chat) name a character; zone lines don't. So zones count for the
current character at once and move to another one if that one signals next (a switch shows late).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any


@dataclass
class Track:
    class_: str | None = None
    ascendancy: str | None = None
    level: int | None = None
    act: int | None = None
    zone: str | None = None
    confirmed_act: int | None = None  # the act at the last signal: safe to write from
    hideout: bool = False  # the last zone: its act may be another character's
    endgame: bool = False  # the last zone outside a hideout is an endgame one


class Playing:
    """Feed it the user's own characters' events only."""

    def __init__(self) -> None:
        self.current: str | None = None
        self._tracks: dict[str, Track] = {}
        self._zones: list[dict[str, Any]] = []  # since the current one's last signal, else held
        # act, zone, hideout, endgame at that signal
        self._mark: tuple[int | None, str | None, bool, bool] = (None, None, False, False)
        # the last zone entered since the game started, whoever is playing: a character is only
        # known after its first signal, a place at once
        self.place: dict[str, Any] | None = None

    @property
    def in_town(self) -> bool:
        """Is the player in a town or hideout, where a question can't get in the way?"""
        if self.place is None:
            return False
        area = self.place.get("area_id") or ""
        return self.place["kind"] == "hideout" or area.lower().endswith("_town")

    def track(self, name: str) -> Track:
        """A copy; empty for a character never seen."""
        return replace(self._tracks.get(name) or Track())

    def feed(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "zone":
            self.place = payload
            self._zones.append(payload)
            if self.current is not None:
                _enter(self._tracks[self.current], payload)
        elif kind == "log_opened":
            self._restore()
            self.current = None
            self._zones = []
            self.place = None
        elif kind in ("level", "death", "own_chat"):
            t = self._switch(payload["character"])
            if kind == "level":
                t.class_ = payload["class"]
                t.ascendancy = payload.get("ascendancy")
                t.level = payload["level"]
            if not t.hideout:
                t.confirmed_act = t.act
            self._remember(t)

    def assume(self, name: str) -> None:
        """The user says they are on `name`. Not a log signal: `confirmed_act` stays."""
        if name != self.current:
            self._remember(self._switch(name))

    def _switch(self, name: str) -> Track:
        t = self._tracks.setdefault(name, Track())
        if name != self.current:
            self._restore()
            for zone in self._zones:
                _enter(t, zone)
            self.current = name
        return t

    def _restore(self) -> None:
        """The zones since the current character's last signal were not theirs."""
        if self.current is not None:
            t = self._tracks[self.current]
            t.act, t.zone, t.hideout, t.endgame = self._mark

    def _remember(self, t: Track) -> None:
        self._mark = (t.act, t.zone, t.hideout, t.endgame)
        self._zones = []


def _enter(t: Track, zone: dict[str, Any]) -> None:
    t.zone = zone["zone_name"]
    t.hideout = zone["kind"] == "hideout"
    if not t.hideout:
        t.endgame = zone["kind"] == "endgame"
    if zone["act"] is not None:
        t.act = zone["act"]
    elif zone["kind"] != "hideout":  # a hideout trip keeps the act you were in
        t.act = None
