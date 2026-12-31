import type { Platform } from "./api";
import { emptyPad, mappingFor, remap, typeOf, type PadProfiles, type PadState } from "./gamepads";
import { DEFAULT_KEYS, type Button, type Keys } from "./profile";
import type { TouchPad } from "./touch";

/** A key's button, or its axis and direction, on a standard gamepad. */
type Control = { button: number } | { axis: number; to: -1 | 1 };

const button = (n: number): Control => ({ button: n });
const axis = (n: number, to: -1 | 1): Control => ({ axis: n, to });
const DPAD = { KeyT: button(12), KeyG: button(13), KeyF: button(14), KeyH: button(15) };
const LEFT_STICK = { KeyF: axis(0, -1), KeyH: axis(0, 1), KeyT: axis(1, -1), KeyG: axis(1, 1) };
const RIGHT_STICK = { KeyJ: axis(2, -1), KeyL: axis(2, 1), KeyI: axis(3, -1), KeyK: axis(3, 1) };

/** The buttons that players can put on other keys. */
const STICK = { Left: axis(0, -1), Right: axis(0, 1), Up: axis(1, -1), Down: axis(1, 1) };
const FACE = { A: button(1), B: button(0), X: button(3), Y: button(2), L: button(4), R: button(5), Start: button(9), Select: button(8) };
const CONTROLS: Partial<Record<Platform, Partial<Record<Button, Control>>>> = {
  "3ds": { ...STICK, ...FACE },
  // The D-pad and the stick change places: every PlayStation game knows the D-pad.
  psx: { ...FACE, Up: button(12), Down: button(13), Left: button(14), Right: button(15) },
  // What the gamepad's buttons do on the Wii Remote depends on how it is held, see wii.py.
  wii: { ...STICK, ...FACE, A: button(0), B: button(1) },
  n64: { ...STICK, A: button(0), B: button(2), Y: button(6), L: button(4), R: button(5), Start: button(9) },
};
const CODES: Record<string, string> = {
  up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft", right: "ArrowRight", enter: "Enter", backspace: "Backspace", space: "Space",
};
const letter = (key: string) => (/^\d$/.test(key) ? `Digit${key}` : `Key${key.toUpperCase()}`);
/** By the letter on the key, like the emulators. By its place for alphabets other than ours. */
const codeOf = (e: KeyboardEvent) => (/^[a-z0-9]$/i.test(e.key) && !e.code.startsWith("Numpad") ? letter(e.key) : e.code);

function keyMap(platform: Platform, own: Keys | null): Record<string, Control> | null {
  const controls = CONTROLS[platform];
  if (!controls) return null;
  const keys = own ?? DEFAULT_KEYS;
  const map: Record<string, Control> = {
    ...(platform === "psx" ? LEFT_STICK : DPAD),
    ...RIGHT_STICK,
    ...(platform !== "n64" && { Digit1: button(6), Digit2: button(7) }),
    ...(platform === "wii" && { Digit3: button(11) }),
  };
  for (const [name, control] of Object.entries(controls)) map[CODES[keys[name as Button]] ?? letter(keys[name as Button])] = control;
  return map;
}

const SHORTEST_CLICK = 80;

let paused = false;
/** While buttons are being chosen, games see controllers at rest. */
export const pausePads = (on: boolean) => {
  paused = on;
};

interface Pads {
  platform: Platform;
  /** The keyboard acts as a gamepad too. */
  keyboard: boolean;
  own: Keys | null;
  profiles: () => PadProfiles;
  touch: TouchPad;
}

/**
 * Decides which gamepads a game sees, in a stream and in the emulator of offline play. Both only
 * ask the browser for them, so this is the one place for the player's profiles and touch buttons.
 *
 * With `keyboard`, the keys act as a gamepad inside a stream. Friends on a shared console can only
 * send a gamepad, and Azahar and Dolphin only listen to one. A real gamepad always comes first.
 *
 * On the Wii the mouse points: the remote aims at the pointer's place, which the right stick
 * tells. Its buttons are A and B.
 */
export function attachPads(frame: HTMLIFrameElement, { platform, keyboard, own, profiles, touch }: Pads): void {
  const keys = keyboard ? keyMap(platform, own) : null;
  const win = frame.contentWindow as (Window & typeof globalThis) | null;
  if (!win) return;
  const mouse = keys && platform === "wii" ? { x: 0, y: 0, buttons: 0, since: 0 } : null;
  const held = new Map<string, string>(); // by the key itself, which can report another letter as it is let go
  const press = (pad: PadState, n: number) => Object.assign(pad.buttons[n], { pressed: true, touched: true, value: 1 });
  let changed = win.performance.now();
  /** The keyboard, the mouse and the buttons on the screen, as one gamepad. */
  const made = (): PadState => {
    const pad = { ...emptyPad(), timestamp: changed };
    if (paused) return pad;
    for (const code of held.values()) {
      const control = keys![code];
      if ("button" in control) press(pad, control.button);
      else pad.axes[control.axis] += control.to;
    }
    if (mouse) {
      if (!pad.axes[2] && !pad.axes[3]) Object.assign(pad.axes, { 2: mouse.x, 3: mouse.y });
      for (const [mask, n] of [[1, 0], [2, 7]]) if (mouse.buttons & mask) press(pad, n);
    }
    for (const n of touch.buttons) press(pad, n);
    touch.axes.forEach((to, n) => {
      if (to) pad.axes[n] = to;
    });
    return pad;
  };
  const update = () => {
    changed = win.performance.now();
    win.dispatchEvent(new win.Event("touchgamepadinput")); // the stream then looks at once
  };

  const real = win.navigator.getGamepads.bind(win.navigator);
  const some = () => [...real()].some((p) => p?.connected);
  win.navigator.getGamepads = () => {
    const pads: (PadState | Gamepad | null)[] = [...real()].map((p) => p && (paused ? emptyPad(p.index) : remap(p, mappingFor(profiles(), typeOf(p).type, platform))));
    if (!some()) return (keys || touch.on ? [made(), null, null, null] : pads) as (Gamepad | null)[];
    // Both at once: the buttons on the screen count for the first controller.
    const first = pads.findIndex(Boolean);
    if (touch.on && !paused && (touch.buttons.size > 0 || touch.axes.some(Boolean))) {
      const { id, index, mapping, buttons, axes } = pads[first]!;
      const both: PadState = { ...emptyPad(index), id, mapping, axes: [...axes], buttons: buttons.map(({ pressed, touched, value }) => ({ pressed, touched, value })) };
      for (const n of touch.buttons) if (both.buttons[n]) press(both, n);
      touch.axes.forEach((to, n) => {
        if (to) both.axes[n] = to;
      });
      pads[first] = both;
    }
    return pads as (Gamepad | null)[];
  };
  // The stream looks for gamepads once it has started, and when it is told of one.
  const announce = () => {
    if (some() || !(keys || touch.on)) return;
    win.dispatchEvent(Object.assign(new win.Event("gamepadconnected"), { gamepad: made() }));
  };
  Object.assign(touch, { real: some, changed: update, shown: announce });
  win.setTimeout(announce, 1500);
  if (!keys) return;

  const onKey = (e: KeyboardEvent) => {
    const code = held.get(e.code) ?? codeOf(e);
    if (!(code in keys) || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (e.type === "keydown") held.set(e.code, code);
    else held.delete(e.code);
    update();
  };
  win.addEventListener("keydown", onKey, true);
  win.addEventListener("keyup", onKey, true);
  // A key let go elsewhere is never reported here.
  win.addEventListener("blur", () => {
    held.clear();
    update();
  });
  if (mouse) {
    let release: number | undefined;
    const onPointer = (e: PointerEvent) => {
      // Relative to the game's picture, which is 16:9 in the middle of the frame.
      const { innerWidth: w, innerHeight: h } = win;
      const side = (at: number, frame: number, picture: number) => Math.max(-1, Math.min(1, (2 * at - frame) / picture));
      Object.assign(mouse, {
        x: side(e.clientX, w, Math.min(w, (h * 16) / 9)),
        y: side(e.clientY, h, Math.min(h, (w * 9) / 16)),
      });
      const { buttons } = e;
      const set = () => {
        mouse.buttons = buttons;
        update();
      };
      // The tap of a touchpad can be over before the stream has looked at the gamepad.
      win.clearTimeout(release);
      const left = mouse.since + SHORTEST_CLICK - win.performance.now();
      if (mouse.buttons & ~buttons && left > 0) release = win.setTimeout(set, left);
      else {
        if (buttons & ~mouse.buttons) mouse.since = win.performance.now();
        set();
      }
    };
    for (const type of ["pointermove", "pointerdown", "pointerup", "pointercancel"] as const) win.addEventListener(type, onPointer, true);
    win.addEventListener("contextmenu", (e) => e.preventDefault(), true);
  }
}
