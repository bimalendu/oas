"""Scoring: a pure function from an answer-key snapshot and a candidate's answers to a result.

Marking (per section): marks_correct for a correct answer, minus marks_wrong (a penalty, 0 for
none) for a wrong one, 0 when unanswered. A multiple-choice answer is correct only when the
selected options are exactly the correct ones (all or nothing).
"""

from decimal import Decimal
from typing import Any


def score(key: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """`key` is content's ScoringKey, `data` exam-api's ScoringData; returns results' ResultIn."""
    sections = {
        s["id"]: {
            "section_id": s["id"],
            "title": s["title"],
            "marks_correct": Decimal(s["marks_correct"]),
            "marks_wrong": Decimal(s["marks_wrong"]),
            "score": Decimal(0),
            "max_score": Decimal(0),
            "correct": 0,
            "wrong": 0,
            "unanswered": 0,
        }
        for s in key["sections"]
    }
    answers = {a["question_id"]: set(a["selected"]) for a in data["answers"]}
    items = []
    for item in key["items"]:
        section = sections[item["section_id"]]
        selected = answers.get(item["question_id"], set())
        section["max_score"] += section["marks_correct"]
        if not selected:
            outcome, marks = "unanswered", Decimal(0)
        elif selected == set(item["correct_keys"]):
            outcome, marks = "correct", section["marks_correct"]
        else:
            outcome, marks = "wrong", -section["marks_wrong"]
        section[outcome] += 1
        section["score"] += marks
        items.append(
            {
                "question_id": item["question_id"],
                "selected": sorted(selected),
                "outcome": outcome,
                "marks": str(marks),
            }
        )
    section_scores = [
        {
            "section_id": s["section_id"],
            "title": s["title"],
            "score": str(s["score"]),
            "max_score": str(s["max_score"]),
            "correct": s["correct"],
            "wrong": s["wrong"],
            "unanswered": s["unanswered"],
        }
        for s in sections.values()
    ]
    return {
        "exam_id": data["exam_id"],
        "user_id": data["user_id"],
        "paper_set_id": data["paper_set_id"],
        "score": str(sum((s["score"] for s in sections.values()), Decimal(0))),
        "max_score": str(sum((s["max_score"] for s in sections.values()), Decimal(0))),
        "section_scores": section_scores,
        "status": "review" if data["needs_review"] else "final",
        "visible_to_candidate": data["show_results"],
        "items": items,
    }
