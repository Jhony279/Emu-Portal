import { useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import type { Platform } from "../api";
import { arranged, gameHeight, preset, useTouchSettings, type Control, type Moved, type Orientation, type TouchPad } from "../touch";

interface Size {
  width: number;
  height: number;
}
const LARGEST_UNIT = 5.2; // pixels, so that tablets do not get giant buttons

/** The middle and the size of a control in pixels. */
function place(c: Control, area: Size) {
  const unit = Math.min(area.width / 100, area.height / 62, LARGEST_UNIT);
  const height = c.size * unit;
  const width = c.wide ? height * 1.9 : height;
  const inside = (at: number, half: number, all: number) => Math.min(Math.max(at, half + 2), all - half - 2);
  return {
    x: inside((c.x / 100) * area.width + c.dx * unit, width / 2, area.width),
    y: inside((c.y / 100) * area.height + c.dy * unit, height / 2, area.height),
    width,
    height,
  };
}

interface Held {
  /** A D-pad or stick keeps the finger that started on it. */
  on: Control | null;
  x: number;
  y: number;
}

function Overlay({ controls, area, pad, opacity, vibrate, editing, chosen, onChoose, onMove }: {
  controls: Control[];
  area: Size;
  pad: TouchPad;
  opacity: number;
  vibrate: boolean;
  editing: boolean;
  chosen: string | null;
  onChoose: (id: string) => void;
  onMove: (id: string, x: number, y: number) => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const fingers = useRef(new Map<number, Held>());
  const places = useMemo(() => new Map(controls.map((c) => [c.id, place(c, area)])), [controls, area]);

  const apply = () => {
    const before = pad.buttons;
    const buttons = new Set<number>();
    const axes = [0, 0, 0, 0];
    const lit = new Set<string>();
    const press = (where: string) => {
      if (where[0] === "a") axes[Number(where[1])] = where[2] === "+" ? 1 : -1;
      else buttons.add(Number(where));
    };
    for (const { on, x, y } of fingers.current.values()) {
      if (on) {
        const p = places.get(on.id);
        if (!p) continue;
        const radius = p.width / 2;
        let [h, v] = [(x - p.x) / radius, (y - p.y) / radius];
        const length = Math.hypot(h, v);
        lit.add(on.id);
        if (on.kind === "stick") {
          if (length > 1) [h, v] = [h / length, v / length];
          const first = Number(on.place);
          [axes[first], axes[first + 1]] = [h, v];
          root.current?.querySelector<HTMLElement>(`[data-knob="${on.id}"]`)?.style.setProperty("translate", `${h * 60}% ${v * 60}%`);
        } else if (length > 0.22) {
          // Eight directions of the same width.
          const names = on.place === "12" ? ["12", "13", "14", "15"] : ["a3-", "a3+", "a2-", "a2+"];
          const slope = Math.tan(Math.PI / 8);
          if (Math.abs(v) > Math.abs(h) * slope) press(names[v < 0 ? 0 : 1]);
          if (Math.abs(h) > Math.abs(v) * slope) press(names[h < 0 ? 2 : 3]);
        }
        continue;
      }
      // A finger can slide from one button to the next, and hold two that are side by side.
      for (const c of controls) {
        const p = places.get(c.id);
        if (c.kind !== "button" || !p) continue;
        if (Math.hypot(Math.max(0, Math.abs(x - p.x) - (p.width - p.height) / 2), y - p.y) < p.height * 0.62) {
          press(c.place);
          lit.add(c.id);
        }
      }
    }
    for (const element of root.current?.querySelectorAll<HTMLElement>("[data-control]") ?? []) {
      const on = lit.has(element.dataset.control!);
      element.toggleAttribute("data-on", on);
      if (!on) element.querySelector<HTMLElement>("[data-knob]")?.style.removeProperty("translate");
    }
    pad.buttons = buttons;
    pad.axes = axes;
    pad.changed();
    if (vibrate && [...buttons].some((b) => !before.has(b))) navigator.vibrate?.(8);
  };

  // Nothing stays pressed when the buttons go away or are being moved.
  useEffect(() => {
    fingers.current.clear();
    pad.clear();
    return () => pad.clear();
  }, [pad, editing]);

  const position = (e: PointerEvent) => {
    const box = root.current!.getBoundingClientRect();
    return { x: e.clientX - box.left, y: e.clientY - box.top };
  };
  const down = (e: PointerEvent) => {
    const id = (e.target as Element).closest<HTMLElement>("[data-control]")?.dataset.control;
    const control = controls.find((c) => c.id === id);
    if (!control) return;
    e.preventDefault();
    (e.target as Element).setPointerCapture(e.pointerId);
    if (editing) onChoose(control.id);
    const at = position(e);
    const p = places.get(control.id)!;
    // While moving: how far from the middle the finger is, so that the control does not jump.
    fingers.current.set(e.pointerId, editing ? { on: control, x: at.x - p.x, y: at.y - p.y } : { on: control.kind === "button" ? null : control, ...at });
    if (!editing) apply();
  };
  const move = (e: PointerEvent) => {
    const held = fingers.current.get(e.pointerId);
    if (!held) return;
    const at = position(e);
    if (editing) {
      const percent = (value: number, all: number) => Math.min(100, Math.max(0, (100 * value) / all));
      onMove(held.on!.id, percent(at.x - held.x, area.width), percent(at.y - held.y, area.height));
      return;
    }
    Object.assign(held, at);
    apply();
  };
  const up = (e: PointerEvent) => {
    if (fingers.current.delete(e.pointerId) && !editing) apply();
  };

  return (
    <div
      ref={root}
      aria-label="Touch controls"
      role="group"
      className="pointer-events-none absolute inset-0 touch-none select-none [-webkit-touch-callout:none]"
      style={{ opacity: editing ? 1 : opacity / 100 }}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onContextMenu={(e) => e.preventDefault()}
      // The game keeps the keyboard and its sound.
      onMouseDown={(e) => e.preventDefault()}
    >
      {controls.map((c) => {
        const p = places.get(c.id)!;
        const ring = editing ? (chosen === c.id ? "outline-3 outline-touch" : "outline-1 outline-dashed outline-white/60") : "";
        const style = { left: p.x - p.width / 2, top: p.y - p.height / 2, width: p.width, height: p.height, fontSize: Math.max(11, p.height * (c.label.length > 2 ? 0.3 : 0.4)) };
        const look = "border-2 border-white/60 bg-white/15 text-white [text-shadow:0_1px_3px_#000]";
        return (
          <div key={c.id} data-control={c.id} className={`group pointer-events-auto absolute touch-none rounded-full ${ring}`} style={style}>
            {c.kind === "button" && <span className={`grid size-full place-content-center rounded-full font-semibold group-data-on:bg-white/60 ${look}`}>{c.label}</span>}
            {c.kind === "stick" && (
              <span className={`grid size-full place-content-center rounded-full ${look}`}>
                <span data-knob={c.id} className="block rounded-full bg-white/50" style={{ width: p.width * 0.45, height: p.width * 0.45 }} />
              </span>
            )}
            {c.kind === "dpad" && (
              <svg viewBox="0 0 100 100" className="size-full fill-white/15 stroke-white/60 group-data-on:fill-white/35" strokeWidth="3" strokeLinejoin="round" aria-hidden>
                <path d="M35 4h30v31h31v30H65v31H35V65H4V35h31Z" />
                <path className="fill-white/80 stroke-none" d="M50 11l8 11H42ZM50 89l8-11H42ZM11 50l11-8v16ZM89 50l-11-8v16Z" />
                {c.label !== "D-pad" && (
                  <text x="50" y="60" textAnchor="middle" fontSize="28" className="fill-white stroke-none font-semibold">
                    {c.label}
                  </text>
                )}
              </svg>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Whether to show the buttons now. A controller that is connected takes over. */
function useShown(pad: TouchPad, active: boolean): boolean {
  const [{ mode }] = useTouchSettings();
  const [controller, setController] = useState(false);
  const [coarse, setCoarse] = useState(() => matchMedia("(pointer: coarse)").matches);
  useEffect(() => {
    const query = matchMedia("(pointer: coarse)");
    const change = () => setCoarse(query.matches);
    query.addEventListener("change", change);
    const timer = window.setInterval(() => setController(pad.real()), 700);
    return () => {
      query.removeEventListener("change", change);
      window.clearInterval(timer);
    };
  }, [pad]);
  const shown = active && (mode === "on" || (mode === "auto" && coarse && !controller));
  useEffect(() => {
    pad.on = shown;
    pad.shown();
    return () => {
      pad.on = false;
    };
  }, [pad, shown]);
  return shown;
}

/**
 * The game's place on the page. On phones and tablets, buttons lie over its sides, or below it when the
 * device is held upright.
 */
export default function TouchLayer({ platform, pad, active, editing, onEdited, children }: {
  platform: Platform;
  pad: TouchPad;
  /** The game runs and uses this player's own controls. */
  active: boolean;
  editing: boolean;
  onEdited: () => void;
  children: ReactNode;
}) {
  const [settings, update] = useTouchSettings();
  const [size, setSize] = useState<Size | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const shown = useShown(pad, active) || (active && editing);

  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setSize({ width: entry.contentRect.width, height: entry.contentRect.height }));
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);

  const orientation: Orientation = size && size.height > size.width ? "portrait" : "landscape";
  const top = shown && size && orientation === "portrait" ? gameHeight(platform, size.width, size.height) : null;
  const key = `${platform}/${orientation}`;
  const moved: Moved = settings.layouts[key] ?? {};
  const usual = useMemo(() => preset(platform, orientation), [platform, orientation]);
  const controls = useMemo(() => arranged(usual, settings.layouts[key]), [usual, settings.layouts, key]);
  const area = useMemo(() => size && { width: size.width, height: size.height - (top ?? 0) }, [size, top]);
  const store = (next: Moved) => update({ layouts: { ...settings.layouts, [key]: next } });
  const change = (id: string, to: Partial<Moved[string]>) => {
    if (!area) return;
    const p = place(controls.find((c) => c.id === id)!, area);
    store({ ...moved, [id]: { x: (100 * p.x) / area.width, y: (100 * p.y) / area.height, scale: moved[id]?.scale ?? 1, ...to } });
  };
  const selected = controls.find((c) => c.id === chosen);

  return (
    <div className="absolute inset-0 px-[env(safe-area-inset-left)] pb-[env(safe-area-inset-bottom)]">
      <div ref={box} className="relative size-full">
        {/* Always the same elements around the game, which would start again otherwise. */}
        <div className="absolute inset-x-0 top-0" style={{ height: top ?? "100%" }}>
          {children}
        </div>
        {shown && area && area.width > 0 && (
          <div className="pointer-events-none absolute inset-x-0 bottom-0" style={{ top: top ?? 0 }}>
            <Overlay
              controls={controls}
              area={area}
              pad={pad}
              opacity={top === null ? settings.opacity : Math.max(settings.opacity, 85)}
              vibrate={settings.vibrate}
              editing={editing}
              chosen={chosen}
              onChoose={setChosen}
              onMove={(id, x, y) => change(id, { x, y })}
            />
          </div>
        )}
        {editing && (
          <div className="absolute top-2 left-1/2 flex w-max max-w-[96%] -translate-x-1/2 flex-wrap items-center justify-center gap-2 rounded-2xl border border-line bg-panel px-3 py-2 text-sm shadow-2xl">
            <span className="text-dim">{selected ? selected.label : "Drag the buttons"}</span>
            {selected && (
              <input
                type="range"
                aria-label={`Size of ${selected.label}`}
                min={0.6}
                max={1.8}
                step={0.05}
                className="w-28 accent-touch"
                value={moved[selected.id]?.scale ?? 1}
                onChange={(e) => change(selected.id, { scale: Number(e.target.value) })}
              />
            )}
            <button type="button" className="btn btn-plain min-h-9 px-3" onClick={() => { store({}); setChosen(null); }}>
              Reset
            </button>
            <button type="button" className="btn btn-primary min-h-9 px-3" onClick={() => { setChosen(null); onEdited(); }}>
              Done
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
