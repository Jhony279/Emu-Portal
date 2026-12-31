import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api, messageOf } from "../api";
import type { Portal } from "../App";
import { LAYOUTS, useLaunchOptions } from "../launch";
import { assign, BUTTONS, COLORS, DEFAULT_KEYS, keyName, keyOf, LANGUAGES, toPicture, type Button, type Preferences, type Profile } from "../profile";
import Avatar from "./Avatar";
import PadEditor from "./PadEditor";
import RommSync from "./RommSync";
import { Choices, Modal, useAction } from "./ui";

type Tab = "profile" | "games" | "keys" | "pads" | "console";
const TABS: { id: Tab; label: string }[] = [
  { id: "profile", label: "Profile" },
  { id: "games", label: "Games" },
  { id: "keys", label: "Keys" },
  { id: "pads", label: "Controller" },
  { id: "console", label: "Console" },
];
const MONTHS = Array.from({ length: 12 }, (_, m) => new Date(2024, m, 1).toLocaleString("en", { month: "long" }));
const days = (month: number) => new Date(2024, month, 0).getDate();

function Setting({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <div role="group" aria-label={title} className="space-y-2">
      <p className="font-medium">{title}</p>
      {children}
      {note && <p className="text-xs text-dim">{note}</p>}
    </div>
  );
}

function KeyEditor({ value, onChange }: { value: Preferences["keys"]; onChange: (keys: Preferences["keys"]) => void }) {
  const [waiting, setWaiting] = useState<Button | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const keys = value ?? DEFAULT_KEYS;
  const onKeyDown = (e: KeyboardEvent) => {
    if (!waiting || e.key === "Tab") return setWaiting(null);
    e.preventDefault(); // also keeps the dialog open on Escape
    if (e.repeat || ["Shift", "Control", "Alt", "Meta"].includes(e.key)) return;
    setProblem(null);
    if (e.key === "Escape") return setWaiting(null);
    const pressed = keyOf(e);
    if ("problem" in pressed) return setProblem(pressed.problem);
    onChange(assign(keys, waiting, pressed.key));
    setWaiting(null);
  };
  return (
    <Setting
      title="Keyboard"
      note="For every console. On the N64, Y is the Z button and the D-pad keys move the stick. The other keys of the N64, PlayStation, 3DS and Wii stay as they are. Controllers have their own tab."
    >
      <div className="grid grid-cols-2 gap-2">
        {BUTTONS.map((b) => (
          <button
            key={b}
            type="button"
            aria-label={waiting === b ? `Press a key for ${b}` : `${b}: ${keyName(keys[b])}. Change`}
            className={`flex min-h-10 items-center justify-between gap-2 rounded-full border bg-raised pr-1.5 pl-3 text-[13px] sm:pl-4 font-medium hover:border-white/25 ${waiting === b ? "border-touch" : "border-line"}`}
            onClick={() => {
              setProblem(null);
              setWaiting(b);
            }}
            onKeyDown={onKeyDown}
            // Space would otherwise click the button again when it is let go.
            onKeyUp={(e) => e.key === " " && e.preventDefault()}
            onBlur={() => setWaiting(null)}
          >
            {b}
            <span className={`rounded-full px-2 py-1 text-xs whitespace-nowrap sm:px-2.5 ${waiting === b ? "text-touch" : "bg-white text-[#111117]"}`}>
              {waiting === b ? "Press a key" : keyName(keys[b])}
            </span>
          </button>
        ))}
      </div>
      {problem && <p role="alert" className="text-xs text-bad">{problem}</p>}
      {value && BUTTONS.some((b) => value[b] !== DEFAULT_KEYS[b]) && (
        <button type="button" className="btn btn-plain rounded-full!" onClick={() => onChange(DEFAULT_KEYS)}>
          Back to the usual keys
        </button>
      )}
    </Setting>
  );
}

/** Everything a player can set for themselves. Nothing changes until it is saved. */
export default function ProfileModal({ portal, onClose }: { portal: Portal; onClose: () => void }) {
  const { me, profile, setProfile } = portal;
  const [tab, setTab] = useState<Tab>("profile");
  const [color, setColor] = useState(profile.color);
  const [prefs, setPrefs] = useState(profile.preferences);
  const [layout, setLayout] = useLaunchOptions();
  /** undefined: as it is. null: none. */
  const [picture, setPicture] = useState<Blob | null | undefined>(undefined);
  const [problem, setProblem] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const file = useRef<HTMLInputElement>(null);
  const preview = useMemo(() => (picture ? URL.createObjectURL(picture) : undefined), [picture]);
  useEffect(() => () => void (preview && URL.revokeObjectURL(preview)), [preview]);

  const set = (change: Partial<Preferences>) => setPrefs((old) => ({ ...old, ...change }));
  const changed = picture !== undefined || color !== profile.color || JSON.stringify(prefs) !== JSON.stringify(profile.preferences);
  const close = () => {
    if (!changed || window.confirm("Close without saving your changes?")) onClose();
  };
  const save = () =>
    run("save", async () => {
      const nickname = prefs.nickname?.trim() || null;
      let saved = await api<Profile>("/profile", "PUT", { color, preferences: { ...prefs, nickname } });
      if (picture) saved = await api<Profile>("/profile/picture", "PUT", picture);
      else if (picture === null) saved = await api<Profile>("/profile/picture", "DELETE");
      setProfile(saved);
      onClose();
    });
  const choose = async (chosen: File | undefined) => {
    if (!chosen) return;
    setProblem(null);
    try {
      setPicture(await toPicture(chosen, color));
    } catch (e) {
      setProblem(messageOf(e));
    }
  };
  const [month, day] = prefs.birthday ?? [0, 0];
  const hasPicture = picture !== undefined ? picture !== null : profile.picture !== null;

  return (
    <Modal title="Profile and settings" onClose={close}>
      <div className="space-y-6 text-sm">
        <div className="max-sm:[&_button]:px-1.5 max-sm:[&_button]:text-xs">
          <Choices label="Settings" value={tab} options={TABS} onChange={setTab} />
        </div>

        {tab === "profile" && (
          <>
            <div className="flex items-center gap-4">
              <Avatar slug={me.slug} name={me.username} color={color} picture={picture === null ? null : profile.picture} src={preview} className="size-20 text-3xl" />
              <div className="min-w-0 space-y-2">
                <p className="truncate text-base font-semibold">{me.username}</p>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn btn-plain rounded-full!" onClick={() => file.current?.click()}>
                    {hasPicture ? "Change picture" : "Add picture"}
                  </button>
                  {hasPicture && (
                    <button type="button" className="btn btn-plain rounded-full!" onClick={() => setPicture(profile.picture ? null : undefined)}>
                      Remove
                    </button>
                  )}
                </div>
                <input
                  ref={file}
                  type="file"
                  accept="image/*"
                  aria-label="Profile picture"
                  className="hidden"
                  onChange={(e) => {
                    void choose(e.target.files?.[0]);
                    e.target.value = ""; // the same file can be chosen again
                  }}
                />
              </div>
            </div>
            {problem && <p role="alert" className="text-bad">{problem}</p>}
            <Setting title="Colour" note="Behind your initial when you have no picture, and the colour of your DS menu.">
              <div className="grid w-fit grid-cols-8 gap-2">
                {COLORS.map(([name, hex], i) => (
                  <button
                    key={name}
                    type="button"
                    aria-label={name}
                    aria-pressed={color === i}
                    title={name}
                    className={`size-7 rounded-full ring-offset-2 ring-offset-panel hover:scale-110 ${color === i ? "ring-2 ring-white" : "border border-line"}`}
                    style={{ background: hex }}
                    onClick={() => setColor(color === i ? null : i)}
                  />
                ))}
              </div>
            </Setting>
          </>
        )}

        {tab === "games" && (
          <>
            <Setting title="When I press Play" note="Skips the question where to play. You still get the options if a game has several versions, you have several saves of it, or another game is running.">
              <Choices
                label="When I press Play"
                value={prefs.start}
                options={[
                  { id: "ask", label: "Ask me" },
                  { id: "internet", label: "Internet" },
                  { id: "offline", label: "Offline" },
                ]}
                onChange={(start) => set({ start })}
              />
            </Setting>
            <label className="flex min-h-8 items-center gap-2.5">
              <input type="checkbox" className="size-4 accent-touch" checked={prefs.fullscreen} onChange={(e) => set({ fullscreen: e.target.checked })} />
              <span className="font-medium">Open games in full screen</span>
            </label>
            <Setting title="Game volume">
              <div className="flex items-center gap-3">
                <input
                  type="range"
                  aria-label="Game volume"
                  min={0}
                  max={100}
                  step={5}
                  className="min-w-0 flex-1 accent-touch"
                  value={prefs.volume ?? 100}
                  onChange={(e) => set({ volume: Number(e.target.value) })}
                />
                <span className="w-16 text-right text-dim tabular-nums">{prefs.volume === null ? "Not set" : `${prefs.volume}%`}</span>
              </div>
            </Setting>
            <Setting title="Picture" note="Sharp shows every pixel, smooth blurs the edges. For internet play.">
              <Choices
                label="Picture"
                value={prefs.smooth === null ? "default" : prefs.smooth ? "smooth" : "sharp"}
                options={[
                  { id: "default", label: "Not set" },
                  { id: "sharp", label: "Sharp" },
                  { id: "smooth", label: "Smooth" },
                ]}
                onChange={(id) => set({ smooth: id === "default" ? null : id === "smooth" })}
              />
            </Setting>
            <RommSync />
            <Setting title="DS and 3DS screens" note="Changes at once, and only on this device.">
              <div className="max-sm:[&_button]:px-2">
                <Choices label="DS and 3DS screens" value={layout.layout} options={LAYOUTS} onChange={(l) => setLayout({ layout: l })} />
              </div>
            </Setting>
          </>
        )}

        {tab === "keys" && <KeyEditor value={prefs.keys} onChange={(keys) => set({ keys })} />}

        {tab === "pads" && <PadEditor value={prefs.pads} onChange={(pads) => set({ pads })} />}

        {tab === "console" && (
          <>
            <p className="text-dim">What DS and 3DS games know about you in internet play.</p>
            <label className="block space-y-2">
              <span className="block font-medium">Name</span>
              <input
                className="field"
                maxLength={10}
                placeholder={me.username.slice(0, 10)}
                value={prefs.nickname ?? ""}
                onChange={(e) => set({ nickname: e.target.value.replace(/[^A-Za-z0-9 ._-]/g, "").trimStart() || null })}
              />
              <span className="block text-xs text-dim">Up to ten letters and digits. On the 3DS, a name with a space or fewer than four characters gets an ending.</span>
            </label>
            <Setting title="Birthday">
              <div className="flex gap-2">
                <select
                  aria-label="Month"
                  className="field"
                  value={month}
                  onChange={(e) => {
                    const m = Number(e.target.value);
                    set({ birthday: m ? [m, Math.min(day || 1, days(m))] : null });
                  }}
                >
                  <option value={0}>Not set</option>
                  {MONTHS.map((name, i) => (
                    <option key={name} value={i + 1}>
                      {name}
                    </option>
                  ))}
                </select>
                {month > 0 && (
                  <select aria-label="Day" className="field w-24!" value={day} onChange={(e) => set({ birthday: [month, Number(e.target.value)] })}>
                    {Array.from({ length: days(month) }, (_, i) => (
                      <option key={i} value={i + 1}>
                        {i + 1}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            </Setting>
            <Setting title="Language" note="Only for games that have several languages.">
              <select
                aria-label="Language"
                className="field"
                value={prefs.language ?? ""}
                onChange={(e) => set({ language: e.target.value === "" ? null : Number(e.target.value) })}
              >
                <option value="">Not set</option>
                {LANGUAGES.map((name, i) => (
                  <option key={name} value={i}>
                    {name}
                  </option>
                ))}
              </select>
            </Setting>
          </>
        )}

        <div className="sticky -bottom-5 -mx-5 -mb-5 flex flex-wrap items-center gap-3 border-t border-line bg-panel px-5 py-3">
          <button type="button" className="btn btn-primary" disabled={!changed || busy !== null} onClick={() => void save()}>
            Save
          </button>
          <p className="min-w-0 flex-1 text-xs text-dim">
            {error ? <span role="alert" className="text-bad">{error}</span> : tab !== "profile" && "Used the next time you start a game."}
          </p>
        </div>
      </div>
    </Modal>
  );
}
