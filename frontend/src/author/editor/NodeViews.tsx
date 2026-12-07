import { NodeViewWrapper, type NodeViewProps } from "@tiptap/react";
import { useTranslation } from "react-i18next";

import { MathView } from "../../shared/richtext/MathView";
import { useMediaUrl } from "../../shared/richtext/media";
import type { MathOptions } from "./extensions";

export function MathNodeView({ node, extension, getPos, selected }: NodeViewProps) {
  const { t } = useTranslation();
  const attrs = node.attrs as { latex?: unknown };
  const latex = typeof attrs.latex === "string" ? attrs.latex : "";
  const display = node.type.name === "mathBlock";
  const options = extension.options as MathOptions;
  return (
    <NodeViewWrapper as={display ? "div" : "span"} className="inline">
      <button
        type="button"
        contentEditable={false}
        title={t("editor.editFormula")}
        aria-label={t("editor.formulaLabel", { latex })}
        className={`rounded px-0.5 align-baseline hover:bg-blue-50 ${selected ? "ring-2 ring-blue-500" : ""} ${display ? "block w-full" : ""}`}
        onClick={() => {
          const pos = getPos();
          if (typeof pos === "number") options.onEdit({ pos, latex, display });
        }}
      >
        {latex ? <MathView latex={latex} display={display} /> : t("editor.emptyFormula")}
      </button>
    </NodeViewWrapper>
  );
}

export function ImageNodeView({ node, selected }: NodeViewProps) {
  const attrs = node.attrs as { mediaId?: unknown; alt?: unknown };
  const mediaId = typeof attrs.mediaId === "string" ? attrs.mediaId : "";
  const alt = typeof attrs.alt === "string" ? attrs.alt : "";
  const src = useMediaUrl(mediaId);
  return (
    <NodeViewWrapper className="my-2">
      {src ? (
        <img
          src={src}
          alt={alt}
          className={`h-auto max-w-full ${selected ? "ring-2 ring-blue-500" : ""}`}
        />
      ) : (
        <span role="img" aria-label={alt} className="block h-24 w-48 rounded bg-slate-100" />
      )}
    </NodeViewWrapper>
  );
}
