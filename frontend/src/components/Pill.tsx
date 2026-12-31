import { useLayoutEffect, useRef } from "react";

/**
 * The highlight behind the chosen button of a group. It slides over when the choice changes.
 * Goes inside a `relative isolate` parent, whose chosen child has aria-pressed or aria-current.
 */
export default function Pill({ active, className = "rounded-full bg-white" }: { active: string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const pill = ref.current!;
    const group = pill.parentElement!;
    const target = group.querySelector<HTMLElement>(":scope > [aria-pressed=true], :scope > [aria-current=page]");
    const place = (slide: boolean) => {
      const shown = target !== null && target.offsetWidth > 0; // the group itself may be hidden
      // Only from one place to another: not on first sight or when the window is resized.
      pill.style.transitionDuration = slide && shown && pill.style.opacity === "1" ? "" : "0s";
      pill.style.opacity = shown ? "1" : "0";
      if (!shown) return;
      pill.style.transform = `translate(${target.offsetLeft}px, ${target.offsetTop}px)`;
      pill.style.width = `${target.offsetWidth}px`;
      pill.style.height = `${target.offsetHeight}px`;
    };
    place(true);
    let first = true; // observers report once on their own
    const observer = new ResizeObserver(() => {
      // That one counts in a dialog, which only opens after the first place().
      if (!first || pill.style.opacity === "0") place(false);
      first = false;
    });
    observer.observe(group);
    return () => observer.disconnect();
  }, [active]);
  return (
    <span
      ref={ref}
      aria-hidden
      className={`pointer-events-none absolute top-0 left-0 -z-10 opacity-0 transition-[transform,width,height] duration-300 ease-glide ${className}`}
    />
  );
}
