"""Builders for content API tests (also used by the RLS suite to seed every table)."""

import base64
from typing import Any

import httpx

from tests.helpers import bearer

CONTENT = "/api/content/v1"

# A valid 1x1 transparent PNG.
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kg"
    "AAAABJRU5ErkJggg=="
)


def doc(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"type": "doc", "content": list(blocks)}


def para(*inline: dict[str, Any]) -> dict[str, Any]:
    return {"type": "paragraph", "content": list(inline)}


def text(value: str, *marks: str) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "text", "text": value}
    if marks:
        node["marks"] = [{"type": m} for m in marks]
    return node


def math(latex: str, block: bool = False) -> dict[str, Any]:
    return {"type": "mathBlock" if block else "mathInline", "attrs": {"latex": latex}}


def image(media_id: str, alt: str = "figure") -> dict[str, Any]:
    return {"type": "image", "attrs": {"mediaId": media_id, "alt": alt}}


def question_payload(
    prompt: str = "What is 2 + 2?",
    *,
    type_: str = "single",
    options: tuple[str, ...] = ("3", "4", "5", "22"),
    correct: tuple[str, ...] = ("B",),
    locale: str = "en",
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    keys = "ABCDEFGH"
    return {
        "type": type_,
        "locale": locale,
        "difficulty": 2,
        "tags": ["Arithmetic"],
        "body": body or doc(para(text(prompt))),
        "options": [{"key": keys[i], "body": doc(para(text(o)))} for i, o in enumerate(options)],
        "correct_keys": list(correct),
    }


async def create_question(
    client: httpx.AsyncClient, token: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    r = await client.post(
        f"{CONTENT}/questions", headers=bearer(token), json=payload or question_payload()
    )
    assert r.status_code == 201, r.text
    result: dict[str, Any] = r.json()
    return result


async def approve(client: httpx.AsyncClient, token: str, question_id: str) -> None:
    r = await client.post(f"{CONTENT}/questions/{question_id}/submit", headers=bearer(token))
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{CONTENT}/questions/{question_id}/review",
        headers=bearer(token),
        json={"decision": "approve"},
    )
    assert r.status_code == 200, r.text


async def approved_question(
    client: httpx.AsyncClient, token: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    q = await create_question(client, token, payload)
    await approve(client, token, q["id"])
    return q


async def published_paper(
    client: httpx.AsyncClient,
    token: str,
    *,
    questions: list[dict[str, Any]] | None = None,
    set_count: int = 1,
    marks_correct: str = "4",
    marks_wrong: str = "1",
    shuffle: bool = False,
) -> dict[str, Any]:
    """An approved two-question paper (or the given question payloads), published."""
    payloads = questions or [
        question_payload("What is 2 + 2?"),
        question_payload(
            "Which are prime?",
            type_="multiple",
            options=("2", "4", "5", "9"),
            correct=("A", "C"),
        ),
    ]
    ids = [(await approved_question(client, token, p))["id"] for p in payloads]
    r = await client.post(f"{CONTENT}/papers", headers=bearer(token), json={"title": "Paper"})
    assert r.status_code == 201, r.text
    paper_id = r.json()["id"]
    r = await client.put(
        f"{CONTENT}/papers/{paper_id}",
        headers=bearer(token),
        json={
            "title": "Mathematics Test",
            "sections": [
                {
                    "title": "Section A",
                    "marks_correct": marks_correct,
                    "marks_wrong": marks_wrong,
                    "shuffle_questions": shuffle,
                    "shuffle_options": shuffle,
                    "question_ids": ids,
                }
            ],
        },
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{CONTENT}/papers/{paper_id}/publish",
        headers=bearer(token),
        json={"set_count": set_count},
    )
    assert r.status_code == 200, r.text
    paper: dict[str, Any] = r.json()
    return paper
