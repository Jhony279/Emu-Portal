import { useState } from "react";
import { api, messageOf, type Platform } from "../api";
import type { Portal } from "../App";
import type { PadProfiles } from "../gamepads";
import type { Profile } from "../profile";
import { hasTouch, useTouchSettings } from "../touch";
import PadEditor from "./PadEditor";
import { Choices, Modal } from "./ui";

/** Controller and touch settings during a game. They count at once. */
export default function ControlsModal({ portal, platform, onEdit, onClose }: { portal: Portal; platform: Platform; onEdit: () => void; onClose: () => void }) {
  const [settings, update] = useTouchSettings();
  const [problem, setProblem] = useState<string | null>(null);
  const { profile, setProfile } = portal;
  const store = (pads: PadProfiles) => {
    const next = { ...profile, preferences: { ...profile.preferences, pads } };
    setProfile(next);
    setProblem(null);
    api<Profile>("/profile", "PUT", { color: next.color, preferences: next.preferences }).catch((e) => setProblem(`This is not saved yet: ${messageOf(e)}`));
  };
  return (
    <Modal title="Controls" onClose={onClose}>
      <div className="space-y-6 text-sm">
        {hasTouch() && (
          <section className="space-y-3">
            <h3 className="font-semibold">Touch buttons</h3>
            <Choices
              label="Show the touch buttons"
              value={settings.mode}
              options={[
                { id: "auto", label: "Automatic", hint: "On phones and tablets without a controller" },
                { id: "on", label: "Always" },
                { id: "off", label: "Never" },
              ]}
              onChange={(mode) => update({ mode })}
            />
            <label className="flex items-center gap-3">
              <span className="w-24">Visibility</span>
              <input type="range" min={15} max={100} step={5} className="min-w-0 flex-1 accent-touch" value={settings.opacity} onChange={(e) => update({ opacity: Number(e.target.value) })} />
            </label>
            <label className="flex min-h-8 items-center gap-2.5">
              <input type="checkbox" className="size-4 accent-touch" checked={settings.vibrate} onChange={(e) => update({ vibrate: e.target.checked })} />
              Vibrate when I press a button
            </label>
            <button type="button" className="btn btn-plain" onClick={onEdit}>
              Move and resize the buttons
            </button>
            <p className="text-xs text-dim">Kept on this device, for each console, and separately for upright and sideways.</p>
          </section>
        )}
        <section className="space-y-3">
          <h3 className="font-semibold">Controller</h3>
          <PadEditor value={profile.preferences.pads} onChange={store} platform={platform} />
          {problem && <p role="alert" className="text-bad">{problem}</p>}
        </section>
      </div>
    </Modal>
  );
}
