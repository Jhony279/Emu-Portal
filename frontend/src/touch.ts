import { useEffect, useReducer } from "react";
import type { Platform } from "./api";
import type { Place } from "./gamepads";

/** What the fingers hold. pad.ts makes it part of the gamepad that the emulator sees. */
export class TouchPad {
  /** The buttons on the screen are shown. */
  on = false;
  buttons = new Set<number>();
  axes = [0, 0, 0, 0];
  /** Set by pad.ts: whether a real controller is there, and a call after every change. */
  real: () => boolean = () => false;
  changed: () => void = () => {};
  shown: () => void = () => {};
  clear() {
    this.buttons.clear();
    this.axes = [0, 0, 0, 0];
    this.changed();
  }
}

export type Orientation = "portrait" | "landscape";
export interface Control {
  id: string;
  label: string;
  kind: "button" | "dpad" | "stick";
  /** Buttons: what it presses. D-pad and stick: the first of its four places, or its first axis. */
  place: Place;
  /** The middle: percent of the area, and from there in hundredths of its shorter side. */
  x: number;
  y: number;
  dx: number;
  dy: number;
  size: number;
  /** Wider than high, such as Start. */
  wide?: boolean;
}
type Spot = [x: number, y: number, dx?: number, dy?: number];

/** Width by height of the picture, for the place above the buttons when the device is held upright. */
const ASPECT: Partial<Record<Platform, number>> = {
  nds: 256 / 384, "3ds": 400 / 480, wii: 16 / 9, gb: 160 / 144, gbc: 160 / 144, gba: 240 / 160, gamegear: 160 / 144, ngp: 160 / 152, ngpc: 160 / 152,
  wonderswan: 224 / 144, "wonderswan-color": 224 / 144, lynx: 160 / 102, virtualboy: 384 / 224,
};

/** How much of the area the game gets when the device is held upright. The rest is for the buttons. */
export function gameHeight(platform: Platform, width: number, height: number): number {
  const buttons = Math.max(Math.min(230, height / 2), height * 0.34);
  return Math.round(Math.min(width / (ASPECT[platform] ?? 4 / 3), height - buttons));
}

const button = (label: string, place: Place, [x, y, dx = 0, dy = 0]: Spot, size: number, wide = false): Control => ({
  id: label, label, kind: "button", place, x, y, dx, dy, size, wide,
});

type Names = [label: string, place: Place][];
interface Parts {
  /** Two or three beside each other going up, or four in a diamond: right, bottom, top, left. */
  face: Names;
  shoulders?: Names;
  menu: Names;
  /** On the left. */
  stick?: boolean;
  dpad?: boolean;
  /** Four small ones on the right, for the second stick or pad. */
  second?: string;
}
const AB: Names = [["A", "1"], ["B", "0"]];
const FACE: Names = [["A", "1"], ["B", "0"], ["X", "3"], ["Y", "2"]];
const LR: Names = [["L", "4"], ["R", "5"]];
const MENU: Names = [["Select", "8"], ["Start", "9"]];
const PARTS: Record<Platform, Parts> = {
  nds: { face: FACE, shoulders: LR, menu: MENU },
  "3ds": { face: FACE, shoulders: LR, menu: MENU, stick: true, dpad: true },
  // The picture itself is the pointer, and a tap on it is A.
  wii: { face: [["1", "1"], ["2", "0"], ["A", "3"], ["Shake", "2"]], shoulders: [["C", "4"], ["Z", "6"], ["B", "7"]], menu: [["-", "8"], ["+", "9"]], stick: true, dpad: true },
  psx: { face: [["○", "1"], ["✕", "0"], ["△", "3"], ["□", "2"]], shoulders: [["L1", "4"], ["R1", "5"], ["L2", "6"], ["R2", "7"]], menu: MENU },
  snes: { face: FACE, shoulders: LR, menu: MENU },
  n64: { face: [["A", "0"], ["B", "2"]], shoulders: [["Z", "6"], ["R", "5"], ["L", "4"]], menu: [["Start", "9"]], stick: true, second: "C" },
  gba: { face: AB, shoulders: LR, menu: MENU },
  gb: { face: AB, menu: MENU },
  gbc: { face: AB, menu: MENU },
  nes: { face: AB, menu: MENU },
  virtualboy: { face: AB, shoulders: LR, menu: MENU, second: "R" },
  genesis: { face: [["C", "1"], ["B", "0"], ["A", "2"]], shoulders: [["X", "4"], ["Z", "5"], ["Y", "3"]], menu: [["Mode", "8"], ["Start", "9"]] },
  sms: { face: [["2", "1"], ["1", "0"]], menu: [["Pause", "9"]] },
  gamegear: { face: [["2", "1"], ["1", "0"]], menu: [["Start", "9"]] },
  tg16: { face: [["I", "1"], ["II", "0"]], menu: [["Select", "8"], ["Run", "9"]] },
  ngp: { face: [["B", "1"], ["A", "0"]], menu: [["Option", "9"]] },
  ngpc: { face: [["B", "1"], ["A", "0"]], menu: [["Option", "9"]] },
  wonderswan: { face: AB, menu: [["Start", "9"]], second: "Y" },
  "wonderswan-color": { face: AB, menu: [["Start", "9"]], second: "Y" },
  atari2600: { face: [["Fire", "0"]], menu: [["Select", "8"], ["Reset", "9"]] },
  atari5200: { face: [["2", "1"], ["Fire", "0"]], menu: [["Pause", "8"], ["Start", "9"]] },
  atari7800: { face: [["2", "1"], ["1", "0"]], menu: [["Select", "8"], ["Pause", "9"]] },
  lynx: { face: AB, shoulders: [["Opt 1", "4"], ["Opt 2", "5"]], menu: [["Pause", "9"]] },
  jaguar: { face: [["A", "1"], ["B", "0"], ["C", "2"]], menu: [["Pause", "8"], ["Option", "9"]] },
};

/** Where the buttons are until the player moves them. */
export function preset(platform: Platform, orientation: Orientation): Control[] {
  const { face, shoulders = [], menu, stick, dpad = !stick, second } = PARTS[platform];
  const upright = orientation === "portrait";
  const both = stick && dpad;
  const found: Control[] = [];
  const left: Spot = upright ? [0, 50, 24] : [0, 62, 24];
  const right: Spot = upright ? [100, 50, -24] : [100, 62, -24];
  const at = ([x, y, dx = 0, dy = 0]: Spot, mx: number, my: number): Spot => [x, y, dx + mx, dy + my];
  const area = (id: string, kind: "dpad" | "stick", place: Place, spot: Spot, size: number): Control => ({
    id, label: id, kind, place, x: spot[0], y: spot[1], dx: spot[2] ?? 0, dy: spot[3] ?? 0, size,
  });
  if (stick) found.push(area("Stick", "stick", "0", both ? at(left, 0, -8) : left, both ? 32 : 38));
  if (dpad) found.push(area("D-pad", "dpad", "12", both ? at(left, 10, 23) : left, both ? 24 : 38));
  if (second) found.push(area(second, "dpad", "a2", at(right, 6, -17), 27));

  const middle = second ? at(right, -4, 15) : right;
  const shapes: Record<number, [number, number, number][]> = {
    1: [[0, 0, 22]],
    2: [[10, -7, 19], [-10, 7, 19]],
    3: [[15, -9, 17], [-1, 0, 17], [-17, 9, 17]],
    4: [[13, 0, 15.5], [0, 13, 15.5], [0, -13, 15.5], [-13, 0, 15.5]],
  };
  face.forEach(([label, place], i) => {
    const [mx, my, size] = shapes[face.length][i];
    found.push(button(label, place, at(middle, mx, my), size));
  });
  // The outer pair first, the next ones further in.
  const top = upright ? 0 : 22;
  shoulders.forEach(([label, place], i) => {
    const lone = shoulders.length === 3 && i === 2;
    const onLeft = i % 2 === 0 && !lone;
    const inward = 13 + 23 * Math.floor(i / 2);
    const x = onLeft ? inward : -(lone ? 36 : inward);
    found.push(button(label, place, [onLeft ? 0 : 100, top, x, upright ? 7 : 0], 11, true));
  });
  menu.forEach(([label, place], i) => {
    // Sideways, the lower middle is the DS's touch screen, so they go next to L and R if there is room.
    const onLeft = i === 0 && menu.length > 1;
    const spot: Spot = upright || shoulders.length > 2 ? [50, 100, (i - (menu.length - 1) / 2) * 24, -7] : [onLeft ? 0 : 100, top, onLeft ? 34 : -34];
    found.push(button(label, place, spot, 8.5, true));
  });
  return found;
}

/** What the player changed, by the control's id. Percent of the area, and a factor for the size. */
export type Moved = Record<string, { x: number; y: number; scale: number }>;
export interface TouchSettings {
  /** auto: on phones and tablets, as long as no controller is connected. */
  mode: "auto" | "on" | "off";
  opacity: number;
  vibrate: boolean;
  /** By console and orientation, such as "gba/portrait". */
  layouts: Record<string, Moved>;
}

const KEY = "emu-portal-touch"; // per device, because the screens are different
const DEFAULTS: TouchSettings = { mode: "auto", opacity: 55, vibrate: true, layouts: {} };
let current: TouchSettings | null = null;
const watchers = new Set<() => void>();

function read(): TouchSettings {
  if (current) return current;
  try {
    current = { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) ?? "{}") };
  } catch {
    current = DEFAULTS; // storage is blocked or damaged
  }
  return current!;
}

export function useTouchSettings(): [TouchSettings, (change: Partial<TouchSettings>) => void] {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    watchers.add(redraw);
    return () => void watchers.delete(redraw);
  }, []);
  const update = (change: Partial<TouchSettings>) => {
    current = { ...read(), ...change };
    try {
      localStorage.setItem(KEY, JSON.stringify(current));
    } catch {
      // Kept until the page is closed.
    }
    watchers.forEach((watcher) => watcher());
  };
  return [read(), update];
}

/** The controls with the player's changes. */
export const arranged = (controls: Control[], moved: Moved | undefined): Control[] =>
  controls.map((c) => {
    const m = moved?.[c.id];
    return m ? { ...c, x: m.x, y: m.y, dx: 0, dy: 0, size: c.size * m.scale } : c;
  });

export const hasTouch = () => navigator.maxTouchPoints > 0;
