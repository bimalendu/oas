import base64
import json
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from oas_common import bundle_crypto
from oas_common.bundle_crypto import KeyWrapper
from oas_common.internal import internal_headers
from tests.content_helpers import (
    CONTENT,
    PNG_1PX,
    approve,
    create_question,
    doc,
    image,
    math,
    para,
    published_paper,
    question_payload,
    text,
)
from tests.helpers import API, TenantFactory, TenantInfo, bearer, fetch_rows, login, login_admin


async def make_user(
    client: httpx.AsyncClient, admin_token: str, tenant: TenantInfo, role: str
) -> str:
    email = f"{role}@{tenant.slug}.test"
    r = await client.post(
        f"{API}/users",
        headers=bearer(admin_token),
        json={
            "email": email,
            "full_name": role.title(),
            "password": "a-long-password-1",
            "roles": [role],
        },
    )
    assert r.status_code == 201, r.text
    return await login(client, tenant.slug, email, "a-long-password-1")


# --- questions -----------------------------------------------------------------------------


async def test_author_creates_question_with_odia_maths_and_chemistry(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    author = await make_user(client, admin, t, "author")
    body = doc(
        para(text("ଜଳର ରାସାୟନିକ ସଂକେତ କ'ଣ? "), math(r"\ce{H2O}")),
        math(r"\frac{a}{b} = \sqrt{x^2}", block=True),
    )
    q = await create_question(
        client, author, question_payload(body=body, locale="or", options=("H₂O", "CO₂"))
    )
    assert q["status"] == "draft"
    assert q["locale"] == "or"
    assert q["correct_keys"] == ["B"]
    assert q["tags"] == ["arithmetic"]
    assert "ଜଳର" in q["preview"] and r"\ce{H2O}" in q["preview"]

    r = await client.get(f"{CONTENT}/questions/{q['id']}", headers=bearer(author))
    assert r.json()["body"] == body


@pytest.mark.parametrize(
    "change",
    [
        {"correct_keys": ["A", "B"]},  # two keys on a single-choice question
        {"correct_keys": ["Z"]},
        {"options": [{"key": "A", "body": doc(para(text("only one")))}]},
        {"body": {"type": "doc", "content": [{"type": "script", "text": "x"}]}},
        {"body": doc(para(text("x", "link")))},
        {"body": doc(para())},  # empty
        {"body": doc(para({"type": "mathInline", "attrs": {"latex": ""}}))},
        {"body": doc(para(text("x")), {"type": "image", "attrs": {"src": "https://evil"}})},
    ],
)
async def test_invalid_questions_are_rejected(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, change: dict[str, Any]
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    r = await client.post(
        f"{CONTENT}/questions", headers=bearer(admin), json={**question_payload(), **change}
    )
    assert r.status_code == 422, r.text


async def test_candidates_cannot_reach_the_content_api(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    q = await create_question(client, admin)
    candidate = await make_user(client, admin, t, "candidate")
    for method, path in (
        ("GET", f"{CONTENT}/questions"),
        ("GET", f"{CONTENT}/questions/{q['id']}"),
        ("POST", f"{CONTENT}/questions"),
        ("GET", f"{CONTENT}/papers"),
    ):
        r = await client.request(method, path, headers=bearer(candidate), json={})
        assert r.status_code == 403, (method, path)


async def test_review_workflow(client: httpx.AsyncClient, tenant_factory: TenantFactory) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    author = await make_user(client, admin, t, "author")
    reviewer = await make_user(client, admin, t, "reviewer")
    q = await create_question(client, author)
    qid = q["id"]

    # Authors can't review; reviewers can't edit.
    r = await client.post(
        f"{CONTENT}/questions/{qid}/review", headers=bearer(author), json={"decision": "approve"}
    )
    assert r.status_code == 403
    r = await client.put(
        f"{CONTENT}/questions/{qid}", headers=bearer(reviewer), json=question_payload()
    )
    assert r.status_code == 403
    # Only questions in review can be reviewed.
    r = await client.post(
        f"{CONTENT}/questions/{qid}/review", headers=bearer(reviewer), json={"decision": "approve"}
    )
    assert r.status_code == 409

    await client.post(f"{CONTENT}/questions/{qid}/submit", headers=bearer(author))
    r = await client.post(
        f"{CONTENT}/questions/{qid}/review", headers=bearer(reviewer), json={"decision": "return"}
    )
    assert r.status_code == 422  # a return needs a note
    r = await client.post(
        f"{CONTENT}/questions/{qid}/review",
        headers=bearer(reviewer),
        json={"decision": "return", "note": "Option C is also arguably right"},
    )
    assert r.json()["status"] == "draft"
    assert r.json()["review_note"] == "Option C is also arguably right"

    # The author resubmits; this time it is approved.
    await approve(client, admin, qid)
    r = await client.get(
        f"{CONTENT}/questions", headers=bearer(reviewer), params={"status": "approved"}
    )
    assert [i["id"] for i in r.json()["items"]] == [qid]

    # Editing an approved question sends it back to draft.
    r = await client.put(
        f"{CONTENT}/questions/{qid}",
        headers=bearer(author),
        json=question_payload("What is 3 + 1?"),
    )
    assert r.json()["status"] == "draft"
    assert r.json()["version"] == 2


async def test_content_changes_are_audited(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, superuser_engine: AsyncEngine
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    q = await create_question(client, admin)
    await client.put(
        f"{CONTENT}/questions/{q['id']}",
        headers=bearer(admin),
        json=question_payload(correct=("C",)),
    )
    rows = await fetch_rows(
        superuser_engine,
        "SELECT action, details FROM content.audit_log WHERE tenant_id = :t ORDER BY occurred_at",
        t=t.id,
    )
    assert [r["action"] for r in rows] == ["question.created", "question.updated"]
    assert rows[1]["details"] == {"version": 2, "answer_key_changed": True}


# --- media ---------------------------------------------------------------------------------


async def test_image_upload_and_use(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    r = await client.post(
        f"{CONTENT}/media",
        headers={**bearer(admin), "Content-Type": "image/jpeg"},  # sniffed, not trusted
        content=PNG_1PX,
    )
    assert r.status_code == 201, r.text
    media = r.json()
    assert media["content_type"] == "image/png"

    r = await client.get(f"{CONTENT}/media/{media['id']}", headers=bearer(admin))
    assert r.content == PNG_1PX
    assert r.headers["content-type"] == "image/png"
    assert "sandbox" in r.headers["content-security-policy"]

    body = doc(para(text("Look at the figure")), image(media["id"]))
    q = await create_question(client, admin, question_payload(body=body))
    assert q["body"]["content"][1]["attrs"]["mediaId"] == media["id"]

    # An image id from nowhere is refused.
    bad = doc(para(text("x")), image("00000000-0000-4000-8000-000000000000"))
    r = await client.post(
        f"{CONTENT}/questions", headers=bearer(admin), json=question_payload(body=bad)
    )
    assert r.status_code == 400


async def test_non_images_and_oversized_uploads_are_refused(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    for content in (b"<svg onload=alert(1)>", b"", b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024)):
        r = await client.post(f"{CONTENT}/media", headers=bearer(admin), content=content)
        assert r.status_code == 400


async def test_media_is_tenant_scoped(
    client: httpx.AsyncClient, make_client, tenant_factory: TenantFactory
) -> None:
    a, b = await tenant_factory(), await tenant_factory()
    token_a = await login_admin(client, a)
    media = (await client.post(f"{CONTENT}/media", headers=bearer(token_a), content=PNG_1PX)).json()
    token_b = await login_admin(make_client(), b)
    r = await client.get(f"{CONTENT}/media/{media['id']}", headers=bearer(token_b))
    assert r.status_code == 404
    body = doc(para(text("x")), image(media["id"]))
    r = await client.post(
        f"{CONTENT}/questions", headers=bearer(token_b), json=question_payload(body=body)
    )
    assert r.status_code == 400


# --- papers and publishing -----------------------------------------------------------------


async def test_publish_requires_approved_questions(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    q = await create_question(client, admin)
    paper = (
        await client.post(f"{CONTENT}/papers", headers=bearer(admin), json={"title": "P"})
    ).json()
    r = await client.post(f"{CONTENT}/papers/{paper['id']}/publish", headers=bearer(admin), json={})
    assert r.status_code == 409  # no sections
    await client.put(
        f"{CONTENT}/papers/{paper['id']}",
        headers=bearer(admin),
        json={
            "title": "P",
            "sections": [{"title": "A", "marks_correct": "1", "question_ids": [q["id"]]}],
        },
    )
    r = await client.post(f"{CONTENT}/papers/{paper['id']}/publish", headers=bearer(admin), json={})
    assert r.status_code == 409
    assert "approved" in r.json()["detail"]


async def test_paper_structure_validation(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    q = await create_question(client, admin)
    paper = (
        await client.post(f"{CONTENT}/papers", headers=bearer(admin), json={"title": "P"})
    ).json()
    for sections, expected in (
        ([{"title": "A", "marks_correct": "1", "question_ids": [q["id"], q["id"]]}], 422),
        ([{"title": "A", "marks_correct": "0", "question_ids": []}], 422),
        ([{"title": "A", "marks_correct": "1", "marks_wrong": "-1", "question_ids": []}], 422),
        ([{"title": "A", "marks_correct": "1", "question_ids": [str(t.id)]}], 400),
    ):
        r = await client.put(
            f"{CONTENT}/papers/{paper['id']}",
            headers=bearer(admin),
            json={"title": "P", "sections": sections},
        )
        assert r.status_code == expected, sections


async def test_published_bundles_are_encrypted_and_hold_no_answer_keys(
    app: FastAPI,
    client: httpx.AsyncClient,
    tenant_factory: TenantFactory,
    bundle_kek: SecretStr,
    internal_token: SecretStr,
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    paper = await published_paper(client, admin, set_count=3, shuffle=True)
    assert paper["status"] == "published"
    assert paper["question_count"] == 2
    assert paper["total_marks"] == "8.00"
    assert [s["label"] for s in paper["sets"]] == ["A", "B", "C"]

    store = app.state.object_store
    wrapper = KeyWrapper(bundle_kek)
    for paper_set in paper["sets"]:
        path = paper_set["bundle_url"].removeprefix("/bundles/")
        blob = (await store.get(store.settings.bundle_bucket, path)).body
        assert b"Which are prime" not in blob  # encrypted at rest
        delivery = await internal_delivery(client, t, paper["id"], internal_token)
        dset = next(s for s in delivery["sets"] if s["id"] == paper_set["id"])
        key = wrapper.unwrap(base64.b64decode(dset["wrapped_key"]), UUID(paper_set["id"]))
        bundle = json.loads(bundle_crypto.decrypt(key, blob, UUID(paper_set["id"])))
        assert bundle["label"] == paper_set["label"]
        assert bundle["title"] == "Mathematics Test"
        flat = json.dumps(bundle)
        assert "correct_keys" not in flat and "answer" not in flat  # no answer keys inside
        questions = bundle["sections"][0]["questions"]
        assert [q["number"] for q in questions] == [1, 2]
        assert {o["key"] for o in questions[0]["options"]} == {"A", "B", "C", "D"}

    # A published paper is frozen.
    r = await client.put(
        f"{CONTENT}/papers/{paper['id']}",
        headers=bearer(admin),
        json={"title": "Changed", "sections": []},
    )
    assert r.status_code == 409
    r = await client.post(f"{CONTENT}/papers/{paper['id']}/publish", headers=bearer(admin), json={})
    assert r.status_code == 409
    # Its questions can't be deleted.
    qid = paper["sections"][0]["questions"][0]["id"]
    r = await client.delete(f"{CONTENT}/questions/{qid}", headers=bearer(admin))
    assert r.status_code == 409


async def test_bundle_includes_images_for_offline_use(
    app: FastAPI,
    client: httpx.AsyncClient,
    tenant_factory: TenantFactory,
    bundle_kek: SecretStr,
    internal_token: SecretStr,
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    media = (await client.post(f"{CONTENT}/media", headers=bearer(admin), content=PNG_1PX)).json()
    payload = question_payload(body=doc(para(text("Figure:")), image(media["id"])))
    paper = await published_paper(client, admin, questions=[payload])
    delivery = await internal_delivery(client, t, paper["id"], internal_token)
    dset = delivery["sets"][0]
    store = app.state.object_store
    blob = (
        await store.get(store.settings.bundle_bucket, dset["bundle_url"].removeprefix("/bundles/"))
    ).body
    key = KeyWrapper(bundle_kek).unwrap(base64.b64decode(dset["wrapped_key"]), UUID(dset["id"]))
    bundle = json.loads(bundle_crypto.decrypt(key, blob, UUID(dset["id"])))
    assert bundle["media"][media["id"]] == (
        "data:image/png;base64," + base64.b64encode(PNG_1PX).decode()
    )


async def test_answer_key_snapshot_survives_later_edits(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, internal_token: SecretStr
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    paper = await published_paper(client, admin)
    set_id = paper["sets"][0]["id"]
    first_q = paper["sections"][0]["questions"][0]["id"]
    # Change the live key after publishing.
    await client.put(
        f"{CONTENT}/questions/{first_q}",
        headers=bearer(admin),
        json=question_payload(correct=("D",)),
    )
    r = await client.get(
        f"/internal/v1/content/paper-sets/{set_id}/scoring",
        headers=internal_headers(internal_token, t.id),
    )
    assert r.status_code == 200, r.text
    keys = {i["question_id"]: i["correct_keys"] for i in r.json()["items"]}
    assert keys[first_q] == ["B"]
    assert r.json()["sections"][0]["marks_correct"] == "4.00"
    assert r.json()["sections"][0]["marks_wrong"] == "1.00"


async def test_internal_routes_are_tenant_scoped_and_need_the_token(
    client: httpx.AsyncClient, tenant_factory: TenantFactory, internal_token: SecretStr
) -> None:
    a, b = await tenant_factory(), await tenant_factory()
    admin = await login_admin(client, a)
    paper = await published_paper(client, admin)
    path = f"/internal/v1/content/papers/{paper['id']}/delivery"
    assert (await client.get(path, headers=internal_headers("wrong", a.id))).status_code == 403
    r = await client.get(path, headers=internal_headers(internal_token, b.id))
    assert r.status_code == 404
    r = await client.get(path, headers=internal_headers(internal_token, a.id))
    assert r.status_code == 200
    delivery = r.json()
    assert "correct_keys" not in json.dumps(delivery)
    assert delivery["sets"][0]["items"][1]["type"] == "multiple"
    assert delivery["sets"][0]["items"][1]["option_keys"] == ["A", "B", "C", "D"]


async def internal_delivery(
    client: httpx.AsyncClient, tenant: TenantInfo, paper_id: str, token: SecretStr
) -> dict[str, Any]:
    r = await client.get(
        f"/internal/v1/content/papers/{paper_id}/delivery",
        headers=internal_headers(token, tenant.id),
    )
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


async def test_subjects(client: httpx.AsyncClient, tenant_factory: TenantFactory) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    author = await make_user(client, admin, t, "author")
    reviewer = await make_user(client, admin, t, "reviewer")
    r = await client.post(f"{CONTENT}/subjects", headers=bearer(author), json={"name": "Physics"})
    assert r.status_code == 201
    subject = r.json()
    r = await client.post(f"{CONTENT}/subjects", headers=bearer(author), json={"name": "Physics"})
    assert r.status_code == 409
    r = await client.post(f"{CONTENT}/subjects", headers=bearer(reviewer), json={"name": "Bio"})
    assert r.status_code == 403
    r = await client.get(f"{CONTENT}/subjects", headers=bearer(reviewer))
    assert r.json() == [subject]

    q = await create_question(client, author, {**question_payload(), "subject_id": subject["id"]})
    r = await client.get(
        f"{CONTENT}/questions", headers=bearer(author), params={"subject_id": subject["id"]}
    )
    assert [i["id"] for i in r.json()["items"]] == [q["id"]]
    r = await client.get(f"{CONTENT}/questions", headers=bearer(author), params={"tag": "nope"})
    assert r.json()["items"] == []
    r = await client.post(
        f"{CONTENT}/questions",
        headers=bearer(author),
        json={**question_payload(), "subject_id": str(t.id)},
    )
    assert r.status_code == 400


async def test_draft_questions_can_be_deleted(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    q = await create_question(client, admin)
    r = await client.delete(f"{CONTENT}/questions/{q['id']}", headers=bearer(admin))
    assert r.status_code == 204
    r = await client.get(f"{CONTENT}/questions/{q['id']}", headers=bearer(admin))
    assert r.status_code == 404


async def test_paper_listing_and_detail(
    client: httpx.AsyncClient, tenant_factory: TenantFactory
) -> None:
    t = await tenant_factory()
    admin = await login_admin(client, t)
    published = await published_paper(client, admin)
    draft = (
        await client.post(f"{CONTENT}/papers", headers=bearer(admin), json={"title": "Draft"})
    ).json()
    r = await client.get(f"{CONTENT}/papers", headers=bearer(admin))
    listed = {p["id"]: p for p in r.json()}
    assert listed[published["id"]]["status"] == "published"
    assert listed[draft["id"]]["status"] == "draft"
    assert "sections" not in listed[draft["id"]]
    r = await client.get(f"{CONTENT}/papers/{published['id']}", headers=bearer(admin))
    detail = r.json()
    assert detail["sections"][0]["marks_wrong"] == "1.00"
    assert [q["type"] for q in detail["sections"][0]["questions"]] == ["single", "multiple"]
    assert detail["sets"][0]["bundle_url"].startswith("/bundles/")
