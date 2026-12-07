import { mergeAttributes, Node } from "@tiptap/core";
import { ReactNodeViewRenderer } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Subscript from "@tiptap/extension-subscript";
import Superscript from "@tiptap/extension-superscript";

import { ImageNodeView, MathNodeView } from "./NodeViews";

export interface MathEditRequest {
  pos: number;
  latex: string;
  display: boolean;
}

export interface MathOptions {
  onEdit: (request: MathEditRequest) => void;
}

function mathNode(name: "mathInline" | "mathBlock") {
  const inline = name === "mathInline";
  return Node.create<MathOptions>({
    name,
    group: inline ? "inline" : "block",
    inline,
    atom: true,
    selectable: true,
    draggable: false,
    addOptions() {
      return { onEdit: () => undefined };
    },
    addAttributes() {
      return {
        latex: {
          default: "",
          parseHTML: (el) => el.getAttribute("data-latex") ?? "",
          renderHTML: (attrs: { latex?: string }) => ({ "data-latex": attrs.latex ?? "" }),
        },
      };
    },
    parseHTML() {
      return [{ tag: `${inline ? "span" : "div"}[data-type="${name}"]` }];
    },
    renderHTML({ HTMLAttributes }) {
      return [inline ? "span" : "div", mergeAttributes(HTMLAttributes, { "data-type": name })];
    },
    addNodeView() {
      return ReactNodeViewRenderer(MathNodeView, { as: inline ? "span" : "div" });
    },
  });
}

export const MathInline = mathNode("mathInline");
export const MathBlock = mathNode("mathBlock");

/** An uploaded image, referenced by media id; publishing embeds it in the paper bundle. */
export const MediaImage = Node.create({
  name: "image",
  group: "block",
  atom: true,
  selectable: true,
  draggable: false,
  addAttributes() {
    return {
      mediaId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-media-id"),
        renderHTML: (attrs: { mediaId?: string | null }) => ({ "data-media-id": attrs.mediaId }),
      },
      alt: { default: "" },
    };
  },
  parseHTML() {
    return [{ tag: "img[data-media-id]" }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["img", mergeAttributes(HTMLAttributes)];
  },
  addNodeView() {
    return ReactNodeViewRenderer(ImageNodeView);
  },
});

/** Exactly the nodes and marks the server accepts (content/richtext.py). */
export function questionExtensions(onEditMath: (request: MathEditRequest) => void) {
  return [
    StarterKit.configure({
      heading: false,
      blockquote: false,
      code: false,
      codeBlock: false,
      horizontalRule: false,
      link: false,
      strike: false,
      trailingNode: false,
    }),
    Subscript,
    Superscript,
    MathInline.configure({ onEdit: onEditMath }),
    MathBlock.configure({ onEdit: onEditMath }),
    MediaImage,
  ];
}
