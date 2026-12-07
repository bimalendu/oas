from decimal import Decimal
from typing import Any

from app.scoring import score

S1, S2 = "s1", "s2"


def key() -> dict[str, Any]:
    return {
        "paper_set_id": "set",
        "paper_id": "paper",
        "sections": [
            {"id": S1, "title": "Physics", "marks_correct": "4.00", "marks_wrong": "1.00"},
            {"id": S2, "title": "Chemistry", "marks_correct": "2.50", "marks_wrong": "0.00"},
        ],
        "items": [
            {"question_id": "q1", "section_id": S1, "type": "single", "correct_keys": ["B"]},
            {"question_id": "q2", "section_id": S1, "type": "multiple", "correct_keys": ["A", "C"]},
            {"question_id": "q3", "section_id": S1, "type": "single", "correct_keys": ["D"]},
            {"question_id": "q4", "section_id": S2, "type": "single", "correct_keys": ["A"]},
            {"question_id": "q5", "section_id": S2, "type": "multiple", "correct_keys": ["B", "C"]},
        ],
    }


def data(answers: dict[str, list[str]], **overrides: Any) -> dict[str, Any]:
    return {
        "session_id": "sess",
        "exam_id": "exam",
        "user_id": "user",
        "paper_set_id": "set",
        "status": "submitted",
        "needs_review": False,
        "show_results": True,
        "answers": [{"question_id": q, "selected": s} for q, s in answers.items()],
        **overrides,
    }


def test_marking_with_negative_marks_and_all_or_nothing_multiple_choice() -> None:
    result = score(
        key(),
        data(
            {
                "q1": ["B"],  # correct +4
                "q2": ["A"],  # partial on multiple choice = wrong, -1
                "q3": [],  # cleared = unanswered, 0
                "q4": ["C"],  # wrong, no penalty in this section
                "q5": ["C", "B"],  # correct regardless of order, +2.5
                "not-in-paper": ["A"],  # ignored
            }
        ),
    )
    assert Decimal(result["score"]) == Decimal("5.50")
    assert Decimal(result["max_score"]) == Decimal("17.00")
    physics, chemistry = result["section_scores"]
    assert (physics["correct"], physics["wrong"], physics["unanswered"]) == (1, 1, 1)
    assert Decimal(physics["score"]) == 3 and Decimal(physics["max_score"]) == 12
    assert (chemistry["correct"], chemistry["wrong"], chemistry["unanswered"]) == (1, 1, 0)
    assert Decimal(chemistry["score"]) == Decimal("2.5")
    outcomes = {i["question_id"]: (i["outcome"], Decimal(i["marks"])) for i in result["items"]}
    assert outcomes == {
        "q1": ("correct", 4),
        "q2": ("wrong", -1),
        "q3": ("unanswered", 0),
        "q4": ("wrong", 0),
        "q5": ("correct", Decimal("2.5")),
    }
    assert result["status"] == "final"


def test_nothing_answered_scores_zero() -> None:
    result = score(key(), data({}))
    assert Decimal(result["score"]) == 0
    assert all(i["outcome"] == "unanswered" for i in result["items"])


def test_all_wrong_can_go_negative() -> None:
    result = score(key(), data({"q1": ["A"], "q2": ["B"], "q3": ["A"]}))
    assert Decimal(result["score"]) == -3


def test_flagged_sessions_are_held_for_review_and_visibility_follows_the_exam() -> None:
    result = score(key(), data({}, needs_review=True, show_results=False))
    assert result["status"] == "review"
    assert result["visible_to_candidate"] is False
