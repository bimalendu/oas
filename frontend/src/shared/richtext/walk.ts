import type { PMNode } from "../types";

export function mediaIds(...docs: PMNode[]): string[] {
  const ids: string[] = [];
  const visit = (node: PMNode) => {
    if (node.type === "image" && typeof node.attrs?.mediaId === "string") {
      ids.push(node.attrs.mediaId);
    }
    node.content?.forEach(visit);
  };
  docs.forEach(visit);
  return ids;
}

export function emptyDoc(): PMNode {
  return { type: "doc", content: [{ type: "paragraph" }] };
}

/** True when a document has text, a formula or an image (matches the server's check). */
export function hasContent(doc: PMNode): boolean {
  if (doc.type === "text") return (doc.text ?? "").trim() !== "";
  if (["mathInline", "mathBlock", "image"].includes(doc.type)) return true;
  return (doc.content ?? []).some(hasContent);
}
