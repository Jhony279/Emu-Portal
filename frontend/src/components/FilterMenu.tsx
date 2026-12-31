import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import Icon from "./Icon";
import Pill from "./Pill";

export interface FilterOption {
  id: string;
  name: string;
  /** Shown in the button once chosen, instead of the name. */
  short?: string;
  /** How many games it has. */
  count: number;
}

interface Props {
  title: string;
  label: string;
  /** The first option is the one that shows everything. */
  options: FilterOption[];
  value: string;
  onChange: (id: string) => void;
}

/** A button that opens a list to filter the games by one of its options. */
export default function FilterMenu({ title, label, options, value, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [toLeft, setToLeft] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    // A long list opens at the chosen option. Only the list itself may scroll for that.
    const chosen = list.current?.querySelector<HTMLElement>("[aria-pressed=true]");
    if (chosen) list.current!.scrollTop = chosen.offsetTop - (list.current!.clientHeight - chosen.offsetHeight) / 2;
    const outside = (e: Event) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [open]);

  const toggle = () => {
    // The list is 15rem wide. Without that much room to the right it lines up with the button's right side.
    const edge = root.current!.closest("dialog")?.getBoundingClientRect().right ?? document.documentElement.clientWidth;
    setToLeft(root.current!.getBoundingClientRect().left + 240 > edge - 12);
    setOpen(!open);
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") {
      e.preventDefault(); // a dialog around this stays open
      setOpen(false);
      button.current?.focus();
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const items = [...list.current!.querySelectorAll("button")];
      const at = items.indexOf(document.activeElement as HTMLButtonElement);
      const step = e.key === "ArrowDown" ? 1 : -1;
      const from = at < 0 ? options.findIndex((o) => o.id === value) - step : at;
      items[Math.min(items.length - 1, Math.max(0, from + step))]?.focus();
    }
  };

  const chosen = options.slice(1).find((o) => o.id === value);
  return (
    <div ref={root} className="relative" onKeyDown={onKeyDown}>
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        className={`flex min-h-10 items-center gap-2 rounded-full border bg-raised pr-3.5 pl-4 text-[13px] font-medium whitespace-nowrap transition duration-200 hover:border-white/25 active:scale-97 ${open ? "border-white/25" : "border-line"}`}
        onClick={toggle}
      >
        <span className={chosen ? "max-sm:sr-only" : ""}>{title}</span>
        {chosen && (
          <span className="max-w-32 truncate rounded-full bg-white px-2 py-0.5 text-xs text-[#111117]" title={chosen.name}>
            {chosen.short ?? chosen.name}
          </span>
        )}
        <Icon name="down" className={`size-4 text-dim transition-transform duration-300 ease-glide ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div
          id={id}
          className={`menu-in absolute top-full z-15 mt-2 w-60 overflow-hidden rounded-3xl border border-line bg-panel shadow-2xl ${toLeft ? "right-0 origin-top-right" : "left-0"}`}
        >
          <div
            ref={list}
            role="group"
            aria-label={label}
            className="relative isolate flex max-h-[min(23rem,50dvh)] flex-col gap-0.5 overflow-y-auto overscroll-contain p-1 [scrollbar-color:var(--color-hover)_transparent] [scrollbar-width:thin]"
          >
            <Pill active={value} />
            {options.map((o) => {
              const on = o.id === value;
              return (
                <button
                  key={o.id}
                  type="button"
                  aria-pressed={on}
                  className={`flex min-h-10 shrink-0 items-center justify-between gap-3 rounded-full px-4 text-left text-[13px] font-medium transition duration-200 focus-visible:-outline-offset-2 ${on ? "text-[#111117]" : "text-white/80 hover:bg-raised hover:text-ink active:scale-97"}`}
                  onClick={() => {
                    onChange(o.id);
                    setOpen(false);
                    button.current?.focus();
                  }}
                >
                  {o.name}
                  <span className={`text-xs tabular-nums ${on ? "text-[#111117]/65" : "text-dim"}`}>{o.count}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
