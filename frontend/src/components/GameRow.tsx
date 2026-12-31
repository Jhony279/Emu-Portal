import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import Icon, { type IconName } from "./Icon";

interface Props {
  title: string;
  icon: IconName;
  note?: string;
  onAll?: () => void;
  children: ReactNode;
}

/** One category that scrolls sideways: by touch, trackpad, or the arrows that a mouse brings up over its ends. */
export default function GameRow({ title, icon, note, onAll, children }: Props) {
  const list = useRef<HTMLUListElement>(null);
  const [more, setMore] = useState({ left: false, right: false });
  const measure = useCallback(() => {
    const el = list.current;
    if (!el) return;
    const left = el.scrollLeft > 8;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 8;
    setMore((old) => (old.left === left && old.right === right ? old : { left, right }));
  }, []);
  useEffect(measure); // the games may have changed
  useEffect(() => {
    const observer = new ResizeObserver(measure);
    observer.observe(list.current!);
    return () => observer.disconnect();
  }, [measure]);

  const page = (direction: 1 | -1) => {
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    list.current?.scrollBy({ left: direction * list.current.clientWidth * 0.8, behavior: smooth ? "smooth" : "auto" });
  };
  const arrow = (side: "left" | "right") => (
    <button
      type="button"
      // Level with the middle of the covers.
      className={`on-art absolute top-[134px] z-10 size-11 -translate-y-1/2 opacity-0 shadow-lg transition disabled:pointer-events-none pointer-coarse:hidden ${more[side] ? "group-focus-within/row:opacity-100 group-hover/row:opacity-100" : ""} ${side === "left" ? "left-2" : "right-2"}`}
      aria-label={`Scroll ${title} ${side}`}
      disabled={!more[side]}
      onClick={() => page(side === "right" ? 1 : -1)}
    >
      <Icon name={side} />
    </button>
  );
  return (
    <section aria-label={title} className="group/row">
      <div className="gutter flex min-h-8 items-center gap-2.5">
        <Icon name={icon} className="size-5 text-dim" />
        <h3 className="text-[15px] font-semibold tracking-wide">{title}</h3>
        {note && <p className="truncate text-xs text-dim">{note}</p>}
        {onAll && (
          <button type="button" className="ml-auto min-h-8 shrink-0 rounded-lg px-2 text-xs font-medium text-dim hover:text-ink" aria-label={`See all in ${title}`} onClick={onAll}>
            See all
          </button>
        )}
      </div>
      <div className="relative">
        {arrow("left")}
        {arrow("right")}
        <ul ref={list} onScroll={measure} className="gutter no-scrollbar flex gap-3 overflow-x-auto pt-4 pb-5">
          {children}
        </ul>
      </div>
    </section>
  );
}
