"""Card wording (verdict-engine.md §3): the strings shared by the card, the CLI and Hermes."""

from __future__ import annotations

from poecoach.calc.compare import SlotDelta


def signed(x: float) -> str:
    """'+4', '−1' (a real minus sign), '±0' when it rounds to nothing."""
    n = round(x)
    return "±0" if n == 0 else f"{'+' if n > 0 else '−'}{abs(n)}"


def pct(x: float) -> str:
    return f"{signed(x)}%"


def numbers_line(d: SlotDelta) -> str:
    return (
        f"DPS {pct(d.dps_pct)} · EHP {pct(d.ehp_pct)} · Life {signed(d.life)} · ES {signed(d.es)}"
    )


def resist_moves(d: SlotDelta) -> tuple[list[tuple[str, int]], list[tuple[str, int, int]]]:
    """(opened, closed): opened = [(element, gap after)] for gaps that grew, biggest first;
    closed = [(element, gap before, gap after)] for gaps that shrank, biggest change first."""
    opened: list[tuple[str, int]] = []
    closed: list[tuple[str, int, int]] = []
    for element, after in d.resist_gap.items():
        before = d.resist_gap_before.get(element, after)
        if after > before:
            opened.append((element.lower(), after))
        elif after < before:
            closed.append((element.lower(), before, after))
    opened.sort(key=lambda t: -t[1])
    closed.sort(key=lambda t: t[2] - t[1])
    return opened, closed


def closes_phrase(element: str, before: int, after: int) -> str:
    if after == 0:
        return f"Closes your {before}% {element} gap"
    return f"Narrows your {before}% {element} gap to {after}%"


def resist_line(d: SlotDelta) -> str:
    opened, closed = resist_moves(d)
    if opened:
        element, gap = opened[0]
        return f"Opens a {gap}% {element} gap"
    if closed:
        return closes_phrase(*closed[0])
    return "Resists unchanged"


def worn_line(slot: str | None, updated: bool) -> str:
    if updated:
        return f"Updated your {slot} from this copy."
    return f"You're wearing this in {slot}."
