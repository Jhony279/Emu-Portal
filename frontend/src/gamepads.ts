import type { Platform } from "./api";

/**
 * One control of a standard gamepad: a button by its number, such as "0", or a direction of an axis,
 * such as "a1-". Every emulator goes by these places, on the server and in the browser.
 */
export type Place = string;
/** What is really pressed on a controller for each place, where that is not the same: "b3" or "a0+". */
export type Mapping = Record<Place, string>;
/** By type of controller, then by console. "all" is for the consoles without one of their own. */
export type PadProfiles = Record<string, Partial<Record<Platform | "all", Mapping>>>;

export interface PadType {
  /** Names the profile. Controllers of one type share it. */
  type: string;
  label: string;
}

const KNOWN: Record<string, string> = {
  xbox: "Xbox controller",
  dualsense: "DualSense (PS5)",
  dualshock: "DualShock 4 (PS4)",
  switch: "Switch Pro Controller",
  "8bitdo": "8BitDo controller",
};

export const typeLabel = (type: string) => KNOWN[type] ?? `Controller ${type}`;

/** Browsers only give a text, which is different in each of them. */
export function typeOf(pad: { id: string; mapping: string }): PadType {
  const id = pad.id;
  const [, vendor = "", product = ""] = /Vendor: ([0-9a-f]{4}) Product: ([0-9a-f]{4})/i.exec(id) ?? /^([0-9a-f]{1,4})-([0-9a-f]{1,4})-/i.exec(id) ?? [];
  const [v, p] = [vendor, product].map((x) => x.toLowerCase().padStart(4, "0"));
  // Without the standard mapping, the numbers of the buttons are the model's own.
  if (pad.mapping !== "standard") return { type: vendor ? `${v}-${p}` : "other", label: id.replace(/\s*\(.*|^[0-9a-f]+-[0-9a-f]+-/gi, "").trim().slice(0, 40) || "Other controller" };
  const type =
    v === "2dc8" || /8bitdo/i.test(id) ? "8bitdo"
    : (v === "054c" && ["0ce6", "0df2"].includes(p)) || /dualsense/i.test(id) ? "dualsense"
    : v === "054c" || /dualshock/i.test(id) ? "dualshock"
    : v === "057e" || /pro controller|joy-con/i.test(id) ? "switch"
    : v === "045e" || /xbox|xinput/i.test(id) ? "xbox"
    : vendor ? `${v}-${p}`
    : "other";
  return { type, label: KNOWN[type] ?? (id.replace(/\s*\(.*|^[0-9a-f]+-[0-9a-f]+-/gi, "").trim().slice(0, 40) || "Other controller") };
}

const REST = ["Up", "Down", "Left", "Right", "Home"];
const NAMES: Record<string, string[]> = {
  xbox: ["A", "B", "X", "Y", "LB", "RB", "LT", "RT", "View", "Menu", "Left stick click", "Right stick click", ...REST],
  dualsense: ["Cross", "Circle", "Square", "Triangle", "L1", "R1", "L2", "R2", "Create", "Options", "L3", "R3", ...REST],
  dualshock: ["Cross", "Circle", "Square", "Triangle", "L1", "R1", "L2", "R2", "Share", "Options", "L3", "R3", ...REST],
  switch: ["B", "A", "Y", "X", "L", "R", "ZL", "ZR", "Minus", "Plus", "Left stick click", "Right stick click", ...REST],
  "8bitdo": ["B", "A", "Y", "X", "L", "R", "L2", "R2", "Select", "Start", "L3", "R3", ...REST],
};
const AXES = [["Left stick left", "Left stick right"], ["Left stick up", "Left stick down"], ["Right stick left", "Right stick right"], ["Right stick up", "Right stick down"]];

/** What is printed on that type of controller. */
export function inputName(type: string, input: string): string {
  const n = parseInt(input.slice(1), 10);
  if (input[0] === "a") return AXES[n]?.[input.endsWith("+") ? 1 : 0] ?? `Axis ${n + 1} ${input.at(-1)}`;
  return NAMES[type]?.[n] ?? `Button ${n + 1}`;
}

const DPAD: [string, Place][] = [["Up", "12"], ["Down", "13"], ["Left", "14"], ["Right", "15"]];
const stick = (name: string, n: 0 | 2): [string, Place][] => [
  [`${name} up`, `a${n + 1}-`], [`${name} down`, `a${n + 1}+`], [`${name} left`, `a${n}-`], [`${name} right`, `a${n}+`],
];
const AB: [string, Place][] = [["A", "1"], ["B", "0"]];
const FACE: [string, Place][] = [...AB, ["X", "3"], ["Y", "2"]];
const LR: [string, Place][] = [["L", "4"], ["R", "5"]];
const MENU: [string, Place][] = [["Start", "9"], ["Select", "8"]];
const NES = [...AB, ...MENU, ...DPAD];
const SNES = [...FACE, ...LR, ...MENU, ...DPAD];
const NEO: [string, Place][] = [["A", "0"], ["B", "1"], ["Option", "9"], ...DPAD];
const WONDERSWAN: [string, Place][] = [...AB, ["Start", "9"], ...DPAD.map(([n, p]): [string, Place] => [`X ${n.toLowerCase()}`, p]), ...stick("Y", 2)];

/** The buttons of each console, and where they are on a standard gamepad. In step with CORES in player.js. */
export const CONSOLE_BUTTONS: Record<Platform | "all", [string, Place][]> = {
  all: [["A (right)", "1"], ["B (bottom)", "0"], ["X (top)", "3"], ["Y (left)", "2"], ...LR, ["L2", "6"], ["R2", "7"], ...MENU, ...DPAD],
  nds: SNES,
  "3ds": [...FACE, ...LR, ["ZL", "6"], ["ZR", "7"], ...MENU, ...DPAD, ...stick("Circle Pad", 0), ...stick("C-Stick", 2)],
  // What these do depends on how the remote is held, see wii.py.
  wii: [["Bottom button", "0"], ["Right button", "1"], ["Left button", "2"], ["Top button", "3"], ...LR, ["L trigger", "6"], ["R trigger", "7"], ["+", "9"], ["-", "8"], ...DPAD, ...stick("Stick", 0), ...stick("Pointer", 2)],
  psx: [["Cross", "0"], ["Circle", "1"], ["Square", "2"], ["Triangle", "3"], ["L1", "4"], ["R1", "5"], ["L2", "6"], ["R2", "7"], ...MENU, ...DPAD, ...stick("Left stick", 0), ...stick("Right stick", 2)],
  snes: SNES,
  n64: [["A", "0"], ["B", "2"], ["Z", "6"], ...LR, ["Start", "9"], ...stick("Stick", 0), ...stick("C", 2), ...DPAD],
  gba: [...AB, ...LR, ...MENU, ...DPAD],
  gb: NES,
  gbc: NES,
  nes: NES,
  virtualboy: [...AB, ...LR, ...MENU, ...DPAD, ...stick("Right pad", 2)],
  genesis: [["A", "2"], ["B", "0"], ["C", "1"], ["X", "4"], ["Y", "3"], ["Z", "5"], ["Start", "9"], ["Mode", "8"], ...DPAD],
  sms: [["1", "0"], ["2", "1"], ["Pause", "9"], ...DPAD],
  gamegear: [["1", "0"], ["2", "1"], ["Start", "9"], ...DPAD],
  tg16: [["I", "1"], ["II", "0"], ["Run", "9"], ["Select", "8"], ...DPAD],
  ngp: NEO,
  ngpc: NEO,
  wonderswan: WONDERSWAN,
  "wonderswan-color": WONDERSWAN,
  atari2600: [["Fire", "0"], ["Select", "8"], ["Reset", "9"], ...DPAD],
  atari5200: [["Fire", "0"], ["Fire 2", "1"], ["Start", "9"], ["Pause", "8"], ...DPAD],
  atari7800: [["1", "0"], ["2", "1"], ["Pause", "9"], ["Select", "8"], ...DPAD],
  lynx: [...AB, ["Option 1", "4"], ["Option 2", "5"], ["Pause", "9"], ...DPAD],
  jaguar: [["A", "1"], ["B", "0"], ["C", "2"], ["Option", "9"], ["Pause", "8"], ...DPAD],
};

const usual = (place: Place) => (place[0] === "a" ? place : `b${place}`);
export const inputFor = (mapping: Mapping | undefined, place: Place) => mapping?.[place] ?? usual(place);
export const mappingFor = (profiles: PadProfiles, type: string, platform: Platform | "all") => profiles[type]?.[platform] ?? profiles[type]?.all;

/** Puts a console's button on another one of the controller. The button that was there gets the old one. */
export function assignInput(mapping: Mapping, places: Place[], place: Place, input: string): Mapping {
  const next = { ...mapping };
  const put = (p: Place, i: string) => {
    if (i === usual(p)) delete next[p];
    else next[p] = i;
  };
  const other = places.find((p) => p !== place && inputFor(mapping, p) === input);
  if (other) put(other, inputFor(mapping, place));
  put(place, input);
  return next;
}

const value = (pad: Gamepad, input: string): number => {
  const n = parseInt(input.slice(1), 10);
  if (input[0] === "b") return pad.buttons[n]?.value ?? 0;
  const at = pad.axes[n] ?? 0;
  return Math.max(0, input.endsWith("+") ? at : -at);
};

const PRESSED = 0.5;

/** The control that is held on this controller, or null. `rest` is how its axes were before. */
export function heldInput(pad: Gamepad, rest: readonly number[]): string | null {
  const button = pad.buttons.findIndex((b) => b.pressed || b.value > PRESSED);
  if (button >= 0) return `b${button}`;
  // Some triggers are axes that rest at one end.
  const axis = pad.axes.findIndex((a, i) => Math.abs(a) > PRESSED && Math.abs(a - (rest[i] ?? 0)) > PRESSED);
  return axis < 0 ? null : `a${axis}${pad.axes[axis] > 0 ? "+" : "-"}`;
}

export interface PadState {
  id: string;
  index: number;
  connected: boolean;
  mapping: string;
  timestamp: number;
  axes: number[];
  buttons: { pressed: boolean; touched: boolean; value: number }[];
  vibrationActuator?: unknown;
}
export const emptyPad = (index = 0): PadState => ({
  id: "Emu-Portal (STANDARD GAMEPAD Vendor: 045e Product: 028e)",
  index,
  connected: true,
  mapping: "standard",
  timestamp: performance.now(),
  axes: [0, 0, 0, 0],
  buttons: Array.from({ length: 17 }, () => ({ pressed: false, touched: false, value: 0 })),
  vibrationActuator: null,
});

/** The controller as the emulator should see it. Without a profile, that is the controller itself. */
export function remap(pad: Gamepad, mapping: Mapping | undefined): PadState | Gamepad {
  if (!mapping || Object.keys(mapping).length === 0) return pad;
  const out = { ...emptyPad(pad.index), timestamp: pad.timestamp, vibrationActuator: (pad as { vibrationActuator?: unknown }).vibrationActuator ?? null };
  out.buttons.forEach((b, n) => {
    const v = value(pad, inputFor(mapping, String(n)));
    Object.assign(b, { value: v, pressed: v > PRESSED, touched: v > 0 });
  });
  out.axes = out.axes.map((_, n) => value(pad, inputFor(mapping, `a${n}+`)) - value(pad, inputFor(mapping, `a${n}-`)));
  return out;
}

export const connectedPads = () => [...(navigator.getGamepads?.() ?? [])].filter((p): p is Gamepad => p !== null && p.connected);
