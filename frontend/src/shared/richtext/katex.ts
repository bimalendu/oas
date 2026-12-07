import "katex/dist/katex.min.css";
import "katex/contrib/mhchem"; // \ce{} and \pu{} for chemistry

import katex from "katex";

/** KaTeX HTML for a formula. `trust` stays off, so formulas can't add links, ids or styles. */
export function renderMath(latex: string, displayMode: boolean): string {
  return katex.renderToString(latex, {
    displayMode,
    throwOnError: false,
    output: "htmlAndMathml",
    strict: "ignore",
    maxSize: 20,
    maxExpand: 200,
  });
}
