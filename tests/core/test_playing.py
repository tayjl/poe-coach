from poecoach.core.playing import Playing, Track


def _level(p: Playing, name: str, level: int = 10, cls: str = "Witch", asc: str | None = None):
    p.feed("level", {"character": name, "class": cls, "level": level, "ascendancy": asc})


def _zone(p: Playing, zone: str, act: int | None, kind: str = "campaign"):
    p.feed("zone", {"zone_name": zone, "act": act, "kind": kind})


def _where(p: Playing, name: str) -> tuple:
    t = p.track(name)
    return t.zone, t.act


def test_nothing_known_at_first():
    p = Playing()
    assert p.current is None and p.track("A") == Track()


def test_level_names_the_current_character_and_zones_follow_it():
    p = Playing()
    _level(p, "A", 21, "Witch", "Lich")
    _zone(p, "Keth", 2)
    t = p.track("A")
    assert p.current == "A"
    assert (t.class_, t.ascendancy, t.level, t.zone, t.act) == ("Witch", "Lich", 21, "Keth", 2)


def test_zones_roll_back_when_another_character_signals():
    p = Playing()
    _level(p, "A")
    _zone(p, "Keth", 2)
    p.feed("own_chat", {"character": "A"})
    _zone(p, "Riverbank", 1)  # really B's
    _zone(p, "Town", 1)
    assert _where(p, "A") == ("Town", 1)
    p.feed("death", {"character": "B"})
    assert p.current == "B"
    assert _where(p, "A") == ("Keth", 2)
    assert _where(p, "B") == ("Town", 1)


def test_zones_are_held_after_log_opened():
    p = Playing()
    _level(p, "A")
    _zone(p, "Keth", 2)
    p.feed("own_chat", {"character": "A"})
    p.feed("log_opened", {})
    _zone(p, "Riverbank", 1)
    assert p.current is None and _where(p, "A") == ("Keth", 2)
    p.feed("own_chat", {"character": "B"})
    assert _where(p, "B") == ("Riverbank", 1)
    assert _where(p, "A") == ("Keth", 2)


def test_zones_before_any_signal_go_to_the_first_one():
    p = Playing()
    _zone(p, "Riverbank", 1)
    _level(p, "A")
    assert _where(p, "A") == ("Riverbank", 1)


def test_hideouts_keep_the_act_and_other_places_drop_it():
    p = Playing()
    _level(p, "A")
    _zone(p, "Keth", 2)
    _zone(p, "Hideout", None, "hideout")
    assert _where(p, "A") == ("Hideout", 2)
    _zone(p, "Map", None, "endgame")
    assert _where(p, "A") == ("Map", None)


def test_handed_over_hideout_keeps_the_new_characters_act():
    p = Playing()
    _level(p, "B")
    _zone(p, "Riverbank", 1)
    _level(p, "A")  # takes the zone; B's last signal had none
    _zone(p, "Keth", 2)
    p.feed("own_chat", {"character": "A"})
    _level(p, "B")
    _zone(p, "Ogham", 1)
    p.feed("own_chat", {"character": "B"})
    _zone(p, "Hideout", None, "hideout")
    p.feed("own_chat", {"character": "A"})
    assert _where(p, "A") == ("Hideout", 2)
    assert _where(p, "B") == ("Ogham", 1)


def test_confirmed_act_moves_only_on_a_signal():
    p = Playing()
    _level(p, "A")
    _zone(p, "Riverbank", 1)
    assert p.track("A").confirmed_act is None
    p.feed("own_chat", {"character": "A"})
    _zone(p, "Keth", 2)
    assert (p.track("A").act, p.track("A").confirmed_act) == (2, 1)
    p.feed("passive_alloc", {"id": "x", "name": "y"})
    assert p.track("A").confirmed_act == 1


def test_assume_switches_without_confirming_the_act():
    p = Playing()
    _level(p, "A")
    _zone(p, "Keth", 2)
    p.feed("own_chat", {"character": "A"})
    _level(p, "B")
    _zone(p, "Riverbank", 1)
    p.assume("A")
    assert p.current == "A"
    assert _where(p, "A") == ("Riverbank", 1) and p.track("A").confirmed_act == 2
    assert _where(p, "B") == (None, None)


def test_assume_of_the_current_character_changes_nothing():
    p = Playing()
    _level(p, "A")
    _zone(p, "Keth", 2)
    p.assume("A")
    _level(p, "B")  # the zone since A's own last signal still moves to B
    assert _where(p, "A") == (None, None) and _where(p, "B") == ("Keth", 2)


def test_track_is_a_copy():
    p = Playing()
    _level(p, "A")
    p.track("A").level = 99
    assert p.track("A").level == 10


def test_log_opened_takes_back_the_zones_since_the_last_signal():
    p = Playing()
    _level(p, "A")
    _zone(p, "Keth", 2)
    p.feed("own_chat", {"character": "A"})
    _zone(p, "Ogham", 4)  # maybe another character's: nothing says it was A's
    p.feed("log_opened", {})
    assert _where(p, "A") == ("Keth", 2)


def test_a_signal_in_a_hideout_does_not_confirm_an_act():
    p = Playing()
    _level(p, "A")
    _zone(p, "Riverbank", 1)
    p.feed("own_chat", {"character": "A"})
    _level(p, "B")
    _zone(p, "Ogham", 4)  # B, without another signal
    _zone(p, "Hideout", None, "hideout")
    p.feed("own_chat", {"character": "A"})
    assert p.track("A").confirmed_act == 1
