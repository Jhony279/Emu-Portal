import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

type On = { currentTarget: Element };

/** A label above an element. It is drawn outside the rows of covers, which cut off what sticks out. */
export function useTip(text: ReactNode) {
  const [at, setAt] = useState<{ box: DOMRect; root: Element } | null>(null);
  const show = ({ currentTarget: el }: On) => setAt({ box: el.getBoundingClientRect(), root: el.closest("dialog") ?? document.body });
  const hide = () => setAt(null);
  return {
    hide,
    on: { onPointerEnter: show, onPointerLeave: hide, onFocus: show, onBlur: hide },
    tip:
      at &&
      createPortal(
        <span
          aria-hidden
          className="pointer-events-none fixed z-50 max-w-60 -translate-x-1/2 -translate-y-full truncate rounded-lg border border-line bg-panel px-2.5 py-1.5 text-xs font-medium text-ink shadow-lg"
          style={{ left: Math.min(Math.max(at.box.left + at.box.width / 2, 80), window.innerWidth - 80), top: at.box.top - 6 }}
        >
          {text}
        </span>,
        at.root,
      ),
  };
}
