import { Fragment, type ReactNode } from "react";

import type { PMNode } from "../types";
import { MathView } from "./MathView";

/** Resolves an image's mediaId to a URL: a data: URI from the bundle, or a blob: URL. */
export type ImageResolver = (mediaId: string) => string | undefined;

const MARK_TAGS: Record<string, "strong" | "em" | "u" | "sub" | "sup"> = {
  bold: "strong",
  italic: "em",
  underline: "u",
  subscript: "sub",
  superscript: "sup",
};

const LIST_TYPES = new Set(["1", "a", "A", "i", "I"]);

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function renderText(node: PMNode): ReactNode {
  let out: ReactNode = node.text ?? "";
  for (const mark of node.marks ?? []) {
    const Tag = MARK_TAGS[mark.type];
    if (Tag) out = <Tag>{out}</Tag>;
  }
  return out;
}

function renderNode(node: PMNode, key: number, resolve: ImageResolver): ReactNode {
  const children = () => node.content?.map((c, i) => renderNode(c, i, resolve));
  switch (node.type) {
    case "doc":
      return <Fragment key={key}>{children()}</Fragment>;
    case "paragraph":
      return (
        <p key={key} className="my-1 min-h-[1lh]">
          {children()}
        </p>
      );
    case "bulletList":
      return (
        <ul key={key} className="my-1 list-disc ps-6">
          {children()}
        </ul>
      );
    case "orderedList": {
      const start = typeof node.attrs?.start === "number" ? node.attrs.start : 1;
      const listType = str(node.attrs?.type);
      return (
        <ol
          key={key}
          start={start}
          type={LIST_TYPES.has(listType) ? (listType as "1" | "a" | "A" | "i" | "I") : undefined}
          className="my-1 list-decimal ps-6"
        >
          {children()}
        </ol>
      );
    }
    case "listItem":
      return <li key={key}>{children()}</li>;
    case "text":
      return <Fragment key={key}>{renderText(node)}</Fragment>;
    case "hardBreak":
      return <br key={key} />;
    case "mathInline":
      return <MathView key={key} latex={str(node.attrs?.latex)} display={false} />;
    case "mathBlock":
      return <MathView key={key} latex={str(node.attrs?.latex)} display />;
    case "image": {
      const src = resolve(str(node.attrs?.mediaId));
      const alt = str(node.attrs?.alt);
      return src ? (
        <img key={key} src={src} alt={alt} className="my-2 h-auto max-w-full" draggable={false} />
      ) : (
        <span
          key={key}
          role="img"
          aria-label={alt}
          className="my-2 block h-24 rounded bg-slate-100"
        />
      );
    }
    default:
      return null; // the server rejects unknown nodes; ignore anything else defensively
  }
}

/** Renders question content (ProseMirror JSON) as React elements, never as raw HTML. */
export function RichText({
  doc,
  resolveImage,
  className,
}: {
  doc: PMNode;
  resolveImage: ImageResolver;
  className?: string;
}) {
  return <div className={className}>{renderNode(doc, 0, resolveImage)}</div>;
}
