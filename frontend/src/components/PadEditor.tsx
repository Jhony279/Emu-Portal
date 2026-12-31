import { useEffect, useRef, useState } from "react";
import { CONSOLES, type Platform } from "../api";
import { assignInput, connectedPads, CONSOLE_BUTTONS, heldInput, inputFor, inputName, typeLabel, typeOf, type PadProfiles, type PadType } from "../gamepads";
import { pausePads } from "../pad";

interface PadEditorProps {
  value: PadProfiles;
  onChange: (profiles: PadProfiles) => void;
  /** The console to start with. */
  platform?: Platform;
}

/** The controllers that are connected. A browser only tells once a button was pressed. */
function useConnected(): PadType[] {
  const [found, setFound] = useState<PadType[]>([]);
  useEffect(() => {
    const look = () =>
      setFound((old) => {
        const now = [...new Map(connectedPads().map(typeOf).map((t) => [t.type, t])).values()];
        return JSON.stringify(now) === JSON.stringify(old) ? old : now;
      });
    look();
    const timer = window.setInterval(look, 300);
    return () => window.clearInterval(timer);
  }, []);
  return found;
}

/** Which button of a controller does what, by type of controller and console. */
export default function PadEditor({ value, onChange, platform }: PadEditorProps) {
  const connected = useConnected();
  const [picked, setPicked] = useState<string | null>(null);
  const [console_, setConsole] = useState<Platform | "all">(platform ?? "all");
  const [waiting, setWaiting] = useState<string | null>(null);
  const types = [...connected, ...Object.keys(value).filter((t) => !connected.some((c) => c.type === t)).map((type) => ({ type, label: typeLabel(type) }))];
  const type = types.some((t) => t.type === picked) ? picked! : types[0]?.type;
  const here = connected.some((c) => c.type === type);
  const own = type === undefined ? undefined : value[type]?.[console_];
  const mapping = own ?? (type === undefined ? undefined : value[type]?.all) ?? {};
  const buttons = CONSOLE_BUTTONS[console_];

  // The game does not get what is pressed for this.
  useEffect(() => {
    pausePads(true);
    return () => pausePads(false);
  }, []);

  const store = (next: PadProfiles[string][Platform] | null) => {
    const mine = { ...value[type!] };
    if (next === null) delete mine[console_];
    else mine[console_] = next;
    const all = { ...value };
    if (Object.keys(mine).length === 0) delete all[type!];
    else all[type!] = mine;
    onChange(all);
  };
  const take = useRef<(input: string) => void>(() => {});
  take.current = (input) => {
    setWaiting(null);
    store(assignInput(mapping, buttons.map(([, place]) => place), waiting!, input));
  };
  useEffect(() => {
    if (waiting === null) return;
    const pads = () => connectedPads().filter((p) => typeOf(p).type === type);
    const rest = new Map(pads().map((p) => [p.index, [...p.axes]]));
    let free = false; // the button that chose this one may still be down
    let frame = 0;
    const look = () => {
      const held = pads().map((p) => heldInput(p, rest.get(p.index) ?? [])).find((i) => i !== null);
      if (!held) free = true;
      else if (free) return take.current(held);
      frame = requestAnimationFrame(look);
    };
    frame = requestAnimationFrame(look);
    const cancel = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault(); // keeps the dialog open
      setWaiting(null);
    };
    window.addEventListener("keydown", cancel, true);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("keydown", cancel, true);
    };
  }, [waiting, type]);

  if (type === undefined) return <p className="text-sm text-dim">Connect a controller and press any button on it. Its profile is then kept in your account, for every device.</p>;
  return (
    <div className="space-y-4 text-sm">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block space-y-1.5">
          <span className="block font-medium">Controller</span>
          <select className="field" value={type} onChange={(e) => { setPicked(e.target.value); setWaiting(null); }}>
            {types.map((t) => (
              <option key={t.type} value={t.type}>
                {t.label}
                {connected.some((c) => c.type === t.type) ? "" : " (not connected)"}
              </option>
            ))}
          </select>
        </label>
        <label className="block space-y-1.5">
          <span className="block font-medium">Console</span>
          <select className="field" value={console_} onChange={(e) => { setConsole(e.target.value as Platform | "all"); setWaiting(null); }}>
            <option value="all">All consoles</option>
            {(Object.keys(CONSOLES) as Platform[]).map((id) => (
              <option key={id} value={id}>
                {CONSOLES[id].name}
                {value[type]?.[id] ? " (changed)" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="text-xs text-dim">
        {!here
          ? "Connect this controller and press a button on it to change its profile."
          : console_ === "all"
            ? "For every console that has no profile of its own."
            : own
              ? "This console has its own profile."
              : "This console uses the profile for all consoles until you change a button here."}
      </p>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {buttons.map(([name, place]) => {
          const input = inputName(type, inputFor(mapping, place));
          return (
            <button
              key={place}
              type="button"
              disabled={!here}
              aria-label={waiting === place ? `Press a button for ${name}` : `${name}: ${input}. Change`}
              className={`flex min-h-10 items-center justify-between gap-2 rounded-full border bg-raised pr-1.5 pl-4 text-[13px] font-medium not-disabled:hover:border-white/25 disabled:opacity-60 ${waiting === place ? "border-touch" : "border-line"}`}
              onClick={() => setWaiting(waiting === place ? null : place)}
            >
              {name}
              <span className={`truncate rounded-full px-2.5 py-1 text-xs ${waiting === place ? "text-touch" : "bg-white text-[#111117]"}`}>{waiting === place ? "Press it now" : input}</span>
            </button>
          );
        })}
      </div>
      {own && (
        <button type="button" className="btn btn-plain rounded-full!" onClick={() => store(null)}>
          {console_ === "all" ? "Back to the usual buttons" : "Remove this console's profile"}
        </button>
      )}
    </div>
  );
}
