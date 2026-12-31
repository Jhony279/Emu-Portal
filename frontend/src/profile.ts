import type { Platform, Remote } from "./api";
import type { PadProfiles } from "./gamepads";

export const BUTTONS = ["Up", "Down", "Left", "Right", "A", "B", "X", "Y", "L", "R", "Start", "Select"] as const;
export type Button = (typeof BUTTONS)[number];
export type Keys = Record<Button, string>;

export interface Preferences {
  start: "ask" | "internet" | "offline";
  fullscreen: boolean;
  /** Null leaves these as they are in the emulator. */
  volume: number | null;
  smooth: boolean | null;
  keys: Keys | null;
  /** What the buttons of controllers do. */
  pads: PadProfiles;
  nickname: string | null;
  language: number | null;
  /** Month and day. */
  birthday: [number, number] | null;
}

export interface Profile {
  /** A number in COLORS. */
  color: number | null;
  /** Changes with every new picture. */
  picture: string | null;
  preferences: Preferences;
}

export const NO_PROFILE: Profile = {
  color: null,
  picture: null,
  preferences: { start: "ask", fullscreen: true, volume: null, smooth: null, keys: null, pads: {}, nickname: null, language: null, birthday: null },
};

/** The sixteen of the DS, in its order. */
export const COLORS = [
  ["Blue grey", "#61829a"], ["Brown", "#ba4900"], ["Red", "#fb0018"], ["Pink", "#fb8afb"],
  ["Orange", "#fb9200"], ["Yellow", "#f3e300"], ["Lime", "#aafb00"], ["Green", "#00e800"],
  ["Dark green", "#00a238"], ["Turquoise", "#49db8a"], ["Light blue", "#30baf3"], ["Blue", "#0059f3"],
  ["Dark blue", "#000092"], ["Purple", "#8a00d3"], ["Violet", "#d300eb"], ["Magenta", "#fb0092"],
] as const;
const BRIGHT = new Set([3, 4, 5, 6, 7, 9, 10]); // these need dark text

export const colorStyle = (color: number | null) =>
  color === null
    ? { background: "linear-gradient(135deg, #8f7cf0, #5638b8)", color: "#fff" }
    : { background: COLORS[color][1], color: BRIGHT.has(color) ? "#111117" : "#fff" };

export const LANGUAGES = ["Japanese", "English", "French", "German", "Italian", "Spanish"];

/** In step with DEFAULT_KEYS in the backend's seeder.py. */
export const DEFAULT_KEYS: Keys = {
  Up: "up", Down: "down", Left: "left", Right: "right",
  A: "x", B: "z", X: "s", Y: "a", L: "q", R: "w", Start: "enter", Select: "backspace",
};

const NAMED: Record<string, string> = {
  ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "enter", Backspace: "backspace", " ": "space",
};
/** The other sticks and buttons of the N64, PlayStation, 3DS and Wii, and the microphone. */
const RESERVED = /^[tfghijklm12]$/;

/** The key that was pressed, or why it cannot be used. */
export function keyOf(e: { key: string }): { key: string } | { problem: string } {
  const key = NAMED[e.key] ?? e.key.toLowerCase();
  if (RESERVED.test(key)) return { problem: `${key.toUpperCase()} already has a use on the N64, PlayStation, 3DS, Wii or DS.` };
  if (NAMED[e.key] || /^[a-z0-9]$/.test(key)) return { key };
  return { problem: "Use a letter, a digit, an arrow key, Enter, Backspace or Space." };
}

/** Puts a button on another key. A button that had this key gets the old one. */
export function assign(keys: Keys, button: Button, key: string): Keys {
  const other = BUTTONS.find((b) => keys[b] === key);
  return { ...keys, ...(other && { [other]: keys[button] }), [button]: key };
}

export const keyName = (key: string) =>
  ({ up: "↑", down: "↓", left: "←", right: "→" })[key] ?? (key.length === 1 ? key.toUpperCase() : key[0].toUpperCase() + key.slice(1));

/** The ways to hold a Wii Remote, in words. */
export const REMOTES: Record<Remote, string> = {
  sideways: "Sideways, like a gamepad",
  wiimote: "Pointed at the screen",
  nunchuk: "With a Nunchuk",
  classic: "Classic Controller",
};

/** The keys of a console in words. `remote` is how a Wii Remote is held. */
export function keysText(platform: Platform, own: Keys | null, remote: Remote = "sideways"): string {
  const keys = own ?? DEFAULT_KEYS;
  const pads = (["Up", "Left", "Down", "Right"] as const).map((b) => keys[b]);
  const arrows = pads.join() === "up,left,down,right" ? "arrows" : pads.map(keyName).join(", ");
  const some = (...buttons: Button[]) => buttons.map((b) => `${keyName(keys[b])} = ${b}`).join(", ");
  const dpad = "T, F, G, H = D-pad";
  switch (platform) {
    case "gb":
      return `${arrows} = D-pad, ${some("A", "B", "Start", "Select")}`;
    case "gba":
      return `${arrows} = D-pad, ${some("A", "B", "L", "R", "Start", "Select")}`;
    case "n64":
      return `${arrows} = stick, ${some("A", "B")}, ${keyName(keys.Y)} = Z, I, J, K, L = C buttons, ${some("L", "R", "Start")}, ${dpad}`;
    case "psx": {
      const named = ([["B", "Cross"], ["A", "Circle"], ["Y", "Square"], ["X", "Triangle"], ["L", "L1"], ["R", "R1"]] as const).map(([b, name]) => `${keyName(keys[b])} = ${name}`);
      return `${arrows} = D-pad, ${named.join(", ")}, 1 = L2, 2 = R2, ${some("Start", "Select")}, in internet play also T, F, G, H = left stick, I, J, K, L = right stick`;
    }
    case "wii": {
      const [a, b, x, y, l, r] = (["A", "B", "X", "Y", "L", "R"] as const).map((button) => keyName(keys[button]));
      const menu = `${keyName(keys.Start)} = +, ${keyName(keys.Select)} = -`;
      const pointer = "the mouse points";
      switch (remote) {
        case "sideways":
          return `${arrows} = D-pad, ${a} = button 2 (usually jump), ${y} or ${b} = button 1 (usually run), ${l} or ${r} = shake, J, L = tilt, ${x} = A, key 2 or right click = B, ${menu}, key 3 = turn the remote to point at the screen and back`;
        case "wiimote":
          return `${pointer}, ${a} or click = A, ${b} or right click = B, ${arrows} = D-pad, ${y} = shake, ${x} = button 1, key 1 = button 2, hold ${r} and move the mouse = swing, hold ${l} = tilt, ${menu}, key 3 = turn the remote sideways and back`;
        case "nunchuk":
          return `${arrows} = stick, ${pointer}, ${a} or click = A, ${b} or right click = B, 1 = Z, ${l} = C, ${y} = shake, ${x} = shake the Nunchuk, hold ${r} and move the mouse = swing, ${dpad}, ${menu}`;
        default:
          return `${arrows} = left stick, ${a} = A, ${b} = B, ${x} = X, ${y} = Y, 1 = L, 2 = R, ${l} = ZL, ${r} = ZR, ${menu}, I, J, K, L = right stick, ${dpad}`;
      }
    }
    case "3ds":
      return `${arrows} = Circle Pad, ${some("A", "B", "X", "Y", "L", "R", "Start", "Select")}, ${dpad}. The mouse is the touch screen`;
    default:
      return `${arrows} = D-pad, ${some("A", "B", "X", "Y", "L", "R", "Start", "Select")}`;
  }
}

/** A small square JPEG from any picture that the browser can open. */
export async function toPicture(file: Blob, color: number | null): Promise<Blob> {
  let image: ImageBitmap;
  try {
    image = await createImageBitmap(file);
  } catch {
    throw new Error("This browser cannot open that picture. Try a JPEG or PNG.");
  }
  const size = 256;
  const side = Math.min(image.width, image.height);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = canvas.getContext("2d")!;
  context.fillStyle = color === null ? "#5638b8" : COLORS[color][1]; // behind transparent parts
  context.fillRect(0, 0, size, size);
  context.imageSmoothingQuality = "high";
  context.drawImage(image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, size, size);
  image.close();
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.88));
  if (!blob) throw new Error("The picture could not be prepared.");
  return blob;
}
