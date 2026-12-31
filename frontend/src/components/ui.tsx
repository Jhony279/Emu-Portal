import { useEffect, useRef, useState, type ReactNode } from "react";
import { coverUrl, messageOf, type Game } from "../api";
import Icon from "./Icon";
import Pill from "./Pill";

/** Box art, or the title on a cartridge-like tile when there is none. */
export function Cover({ id, name, has, className = "" }: { id: number | null; name: string; has: boolean; className?: string }) {
  const [failed, setFailed] = useState(false);
  const src = id === null ? "" : coverUrl(id);
  useEffect(() => setFailed(false), [src]);
  if (id === null || !has || failed) {
    return (
      <div className={`grid place-content-center overflow-hidden bg-cover p-3 text-center text-sm font-medium text-dim ${className}`} aria-hidden>
        <span className="line-clamp-4">{name}</span>
      </div>
    );
  }
  return (
    <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className={`bg-cover object-cover ${className}`} />
  );
}

export const hasCover = (games: Game[] | undefined, id: number | null) => Boolean(games?.find((g) => g.id === id)?.has_cover);

/** A row of buttons of which one is chosen. */
export function Choices<T extends string>(props: {
  label: string;
  value: T;
  options: { id: T; label: string; hint?: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={props.label} className="relative isolate flex w-fit gap-0.5 rounded-full border border-line bg-raised p-[3px]">
      <Pill active={props.value} />
      {props.options.map((o) => (
        <button
          key={o.id}
          type="button"
          aria-pressed={props.value === o.id}
          title={o.hint}
          className={`min-h-8 rounded-full px-3 text-[13px] font-medium whitespace-nowrap transition duration-200 ${props.value === o.id ? "text-[#111117]" : "text-dim hover:text-ink active:scale-94"}`}
          onClick={() => props.onChange(o.id)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** A count next to a label. Nothing when it is zero. */
export function Unread({ count }: { count: number }) {
  if (count === 0) return null;
  return (
    <span className="ml-1 rounded-full bg-live px-1.5 text-xs font-semibold text-white">
      {count > 99 ? "99+" : count}
      <span className="sr-only"> unread</span>
    </span>
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "bad"; children: ReactNode }) {
  return (
    <div
      role={tone === "bad" ? "alert" : "status"}
      className={`rounded-xl border bg-panel/90 px-4 py-3 text-sm ${tone === "bad" ? "border-bad text-bad" : "border-line text-dim"}`}
    >
      {children}
    </div>
  );
}

export function Modal({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => e.target === ref.current && onClose()}
      className={`m-auto max-h-[90dvh] w-[calc(100%-2rem)] overflow-hidden rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/65 backdrop:backdrop-blur-sm ${wide ? "max-w-4xl" : "max-w-md"}`}
    >
      <div className="flex max-h-[90dvh] flex-col">
        <header className="flex items-center justify-between gap-4 border-b border-line px-5 py-3">
          <h2 className="text-[17px] font-semibold">{title}</h2>
          <button className="grid size-10 place-content-center rounded-full text-dim hover:bg-raised hover:text-ink" aria-label="Close" onClick={onClose}>
            <Icon name="close" />
          </button>
        </header>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </dialog>
  );
}

/** Runs an action once at a time and keeps its error for display. */
export function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (key: string, action: () => Promise<unknown>): Promise<boolean> => {
    if (busy !== null) return false;
    setBusy(key);
    setError(null);
    try {
      await action();
      return true;
    } catch (e) {
      setError(messageOf(e));
      return false;
    } finally {
      setBusy(null);
    }
  };
  return { busy, error, run, clearError: () => setError(null) };
}
