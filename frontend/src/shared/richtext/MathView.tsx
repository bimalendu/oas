import { useMemo } from "react";

import { renderMath } from "./katex";

export function MathView({ latex, display }: { latex: string; display: boolean }) {
  const html = useMemo(() => renderMath(latex, display), [latex, display]);
  const Tag = display ? "div" : "span";
  // KaTeX output (with trust off) is safe to insert; it is built from the formula's tokens.
  return (
    <Tag
      className={display ? "my-2 overflow-x-auto" : undefined}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
