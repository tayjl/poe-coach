"""What a stand-in engine holding the Jane build lists: its marked skill, with a number."""

from pathlib import Path

from poecoach.ingest.pobxml import read_skill_marks

JANE = (Path(__file__).parents[1] / "fixtures" / "pob" / "jane_lich.xml").read_text("utf-8")


def jane_skills(self=None) -> dict:
    marks = read_skill_marks(JANE)
    group = marks.main_group
    row = {"group": group, "saved": group, "index": marks.active[group - 1]}
    return {"skills": [row | {"id": "Marked", "name": "Marked", "value": 1.0}], "enemy": None}
