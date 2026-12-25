"""Versioned synthetic practice cards. Keep v1 immutable when adding new material."""

from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class Case:
    evidence: str
    choices: tuple[str, str]
    answer: int
    feedback: str


@dataclass(frozen=True)
class Skill:
    title: str
    objective: str
    cases: tuple[Case, Case]


_LESSONS_PATH = Path(__file__).resolve().parents[1] / "data" / "lessons" / "coach_lessons.json"


def _load_course(path: Path = _LESSONS_PATH) -> dict[str, Skill]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        key: Skill(
            title=skill["title"],
            objective=skill["objective"],
            cases=tuple(
                Case(
                    evidence=case["evidence"],
                    choices=(case["choices"][0], case["choices"][1]),
                    answer=case["answer"],
                    feedback=case["feedback"],
                )
                for case in skill["cases"]
            ),
        )
        for key, skill in raw.items()
    }


COURSE: dict[str, Skill] = _load_course()
