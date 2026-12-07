"""Validation of question content: ProseMirror JSON as produced by the author's TipTap editor.

Only a small, known set of nodes and marks is accepted, so the candidate's renderer never sees
anything it can't display safely. Odia is ordinary Unicode text. Maths and chemistry are LaTeX
strings (KaTeX with mhchem's \\ce{} renders them in the browser). Images point at uploaded media
by id; they never carry URLs.
"""

import json
from collections.abc import Iterator
from typing import Annotated, Any
from uuid import UUID

from pydantic import AfterValidator

MAX_DOC_BYTES = 64 * 1024
MAX_DEPTH = 12
MAX_LATEX = 2000
MAX_ALT = 300

BLOCK_CHILDREN = {"paragraph", "bulletList", "orderedList", "mathBlock", "image"}
NODES: dict[str, dict[str, Any]] = {
    "doc": {"children": BLOCK_CHILDREN, "attrs": set()},
    "paragraph": {"children": {"text", "hardBreak", "mathInline"}, "attrs": set()},
    "bulletList": {"children": {"listItem"}, "attrs": set()},
    "orderedList": {"children": {"listItem"}, "attrs": {"start", "type"}},
    "listItem": {"children": BLOCK_CHILDREN, "attrs": set()},
    "text": {"children": None, "attrs": set()},
    "hardBreak": {"children": None, "attrs": set()},
    "mathInline": {"children": None, "attrs": {"latex"}},
    "mathBlock": {"children": None, "attrs": {"latex"}},
    "image": {"children": None, "attrs": {"mediaId", "alt"}},
}
MARKS = {"bold", "italic", "underline", "subscript", "superscript"}


class _Invalid(ValueError):
    pass


def _check_attrs(node: dict[str, Any], node_type: str, path: str) -> None:
    attrs = node.get("attrs") or {}
    if not isinstance(attrs, dict):
        raise _Invalid(f"{path}: attrs must be an object")
    unknown = set(attrs) - NODES[node_type]["attrs"]
    if unknown:
        raise _Invalid(f"{path}: unsupported attributes {sorted(unknown)}")
    if node_type in ("mathInline", "mathBlock"):
        latex = attrs.get("latex")
        if not isinstance(latex, str) or not latex.strip() or len(latex) > MAX_LATEX:
            raise _Invalid(f"{path}: latex must be 1-{MAX_LATEX} characters")
    if node_type == "image":
        try:
            UUID(str(attrs.get("mediaId")))
        except ValueError as exc:
            raise _Invalid(f"{path}: image needs a mediaId") from exc
        alt = attrs.get("alt")
        if alt is not None and (not isinstance(alt, str) or len(alt) > MAX_ALT):
            raise _Invalid(f"{path}: alt must be text up to {MAX_ALT} characters")
    if node_type == "orderedList":
        start = attrs.get("start", 1)
        if not isinstance(start, int) or isinstance(start, bool) or not 0 <= start <= 1000:
            raise _Invalid(f"{path}: start must be 0-1000")
        if attrs.get("type") not in (None, "1", "a", "A", "i", "I"):
            raise _Invalid(f"{path}: unsupported list type")


def _check(node: Any, path: str, depth: int, allowed: set[str]) -> None:
    if depth > MAX_DEPTH:
        raise _Invalid(f"{path}: nested too deeply")
    if not isinstance(node, dict):
        raise _Invalid(f"{path}: node must be an object")
    node_type = node.get("type")
    if node_type not in allowed:
        raise _Invalid(f"{path}: node type {node_type!r} not allowed here")
    assert isinstance(node_type, str)
    unknown_keys = set(node) - {"type", "attrs", "content", "text", "marks"}
    if unknown_keys:
        raise _Invalid(f"{path}: unexpected keys {sorted(unknown_keys)}")
    _check_attrs(node, node_type, path)

    if node_type == "text":
        if not isinstance(node.get("text"), str) or not node["text"]:
            raise _Invalid(f"{path}: text node needs non-empty text")
        marks = node.get("marks") or []
        if not isinstance(marks, list):
            raise _Invalid(f"{path}: marks must be a list")
        for i, mark in enumerate(marks):
            if not isinstance(mark, dict) or mark.get("type") not in MARKS or mark.get("attrs"):
                raise _Invalid(f"{path}.marks[{i}]: unsupported mark")
        return
    if "text" in node or "marks" in node:
        raise _Invalid(f"{path}: only text nodes carry text or marks")

    children_allowed = NODES[node_type]["children"]
    content = node.get("content")
    if children_allowed is None:
        if content:
            raise _Invalid(f"{path}: {node_type} cannot have content")
        return
    if content is None:
        content = []
    if not isinstance(content, list):
        raise _Invalid(f"{path}: content must be a list")
    if node_type in ("bulletList", "orderedList", "listItem") and not content:
        raise _Invalid(f"{path}: {node_type} cannot be empty")
    for i, child in enumerate(content):
        _check(child, f"{path}.content[{i}]", depth + 1, children_allowed)


def validate_doc(doc: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(doc, ensure_ascii=False).encode()) > MAX_DOC_BYTES:
        raise _Invalid(f"content is larger than {MAX_DOC_BYTES // 1024} KB")
    _check(doc, "doc", 0, {"doc"})
    if not has_content(doc):
        raise _Invalid("content is empty")
    return doc


Doc = Annotated[dict[str, Any], AfterValidator(validate_doc)]


def _walk(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield node
    for child in node.get("content") or []:
        yield from _walk(child)


def media_ids(doc: dict[str, Any]) -> set[UUID]:
    return {UUID(n["attrs"]["mediaId"]) for n in _walk(doc) if n.get("type") == "image"}


def has_content(doc: dict[str, Any]) -> bool:
    return any(
        (n.get("type") == "text" and n.get("text", "").strip())
        or n.get("type") in ("mathInline", "mathBlock", "image")
        for n in _walk(doc)
    )


def plain_text(doc: dict[str, Any], limit: int = 160) -> str:
    """A one-line preview for lists: text, with LaTeX shown as source and images as [image]."""
    parts: list[str] = []
    for n in _walk(doc):
        node_type = n.get("type")
        if node_type == "text":
            parts.append(n.get("text", ""))
        elif node_type in ("mathInline", "mathBlock"):
            parts.append(f" {n['attrs']['latex']} ")
        elif node_type == "image":
            parts.append(" [image] ")
        elif node_type in ("paragraph", "hardBreak", "listItem"):
            parts.append(" ")
    text = " ".join("".join(parts).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
