// Runs EmulatorJS inside a frame of the portal (see src/pages/Offline.tsx, which calls dsPlayer).
"use strict";

// The emulator by console, and where it keeps saves.
const CORES = {
  nds: {
    system: "melonds", saves: "/data/saves/melonDS", save: ".sav",
    layouts: ["melonds_screen_layout", { side: "Left/Right", stacked: "Top/Bottom", main: "Hybrid Top" }],
  },
  "3ds": {
    // Needs a newer EmulatorJS and threads, so it has a page of its own: 3ds.html.
    system: "azahar", threads: true, dataPath: "emulatorjs-4.3.0-pre/",
    saves: `/data/saves/Azahar/Azahar/sdmc/Nintendo 3DS/${"0".repeat(32)}/${"0".repeat(32)}/title/00040000`,
    layouts: ["citra_layout_option", { side: "side_by_side", stacked: "default", main: "large_screen" }],
    // The core places the screens itself, and gets the keys below instead of the whole keyboard.
    options: { citra_frontend_layout: "off", keyboardInput: "disabled" },
  },
  snes: { system: "snes9x", saves: "/data/saves/Snes9x", save: ".srm" },
  n64: { system: "mupen64plus_next", saves: "/data/saves/Mupen64Plus-Next", save: ".srm" },
  psx: { system: "pcsx_rearmed", saves: "/data/saves/PCSX-ReARMed", save: ".srm", discs: true },
  gba: { system: "mgba", saves: "/data/saves/mGBA", save: ".srm" },
  gb: { system: "gambatte", saves: "/data/saves/Gambatte", save: ".srm" },
  // Consoles that an admin can add from RomM. `scheme` names their buttons in the emulator's menu and on phones.
  gbc: { system: "gambatte", saves: "/data/saves/Gambatte", save: ".srm" },
  nes: { system: "fceumm", scheme: "nes", saves: "/data/saves/FCEUmm", save: ".srm" },
  virtualboy: { system: "beetle_vb", scheme: "vb", saves: "/data/saves/Beetle VB", save: ".srm" },
  genesis: { system: "genesis_plus_gx", scheme: "segaMD", saves: "/data/saves/Genesis Plus GX", save: ".srm" },
  sms: { system: "genesis_plus_gx", scheme: "segaMS", saves: "/data/saves/Genesis Plus GX", save: ".srm" },
  gamegear: { system: "genesis_plus_gx", scheme: "segaGG", saves: "/data/saves/Genesis Plus GX", save: ".srm" },
  tg16: { system: "mednafen_pce", scheme: "pce", saves: "/data/saves/Beetle PCE", save: ".srm" },
  ngp: { system: "mednafen_ngp", scheme: "ngp", saves: "/data/saves/Beetle NeoPop", save: ".flash" },
  ngpc: { system: "mednafen_ngp", scheme: "ngp", saves: "/data/saves/Beetle NeoPop", save: ".flash" },
  wonderswan: { system: "mednafen_wswan", scheme: "ws", saves: "/data/saves/Beetle WonderSwan", save: ".srm" },
  "wonderswan-color": { system: "mednafen_wswan", scheme: "ws", saves: "/data/saves/Beetle WonderSwan", save: ".srm" },
  atari2600: { system: "stella2014", scheme: "atari2600", saves: "/data/saves/Stella 2014", save: ".srm" },
  atari5200: { system: "a5200", scheme: "atari5200", saves: "/data/saves/a5200", save: ".srm" },
  atari7800: { system: "prosystem", scheme: "atari7800", saves: "/data/saves/ProSystem", save: ".srm" },
  lynx: { system: "handy", scheme: "lynx", saves: "/data/saves/Handy", save: ".srm" },
  jaguar: { system: "virtualjaguar", scheme: "jaguar", saves: "/data/saves/Virtual Jaguar", save: ".srm" },
};

// The same keys as in internet play, by RetroArch button number.
const KEYS = {
  8: "x", 0: "z", 9: "s", 1: "a", 10: "q", 11: "w", 3: "enter", 2: "backspace",
  4: "up arrow", 5: "down arrow", 6: "left arrow", 7: "right arrow",
  14: "m", // blow into the microphone
};
// By place, as on the server: button 1 is the lowest, 2 the one on the right. src/gamepads.ts builds on this.
const PAD = {
  8: "BUTTON_2", 0: "BUTTON_1", 9: "BUTTON_4", 1: "BUTTON_3", 10: "LEFT_TOP_SHOULDER", 11: "RIGHT_TOP_SHOULDER",
  3: "START", 2: "SELECT", 4: "DPAD_UP", 5: "DPAD_DOWN", 6: "DPAD_LEFT", 7: "DPAD_RIGHT", 14: "LEFT_STICK",
};

// Consoles with a stick have it on the arrow keys, and the D-pad on T, F, G and H.
const STICK_KEYS = {
  16: "right arrow", 17: "left arrow", 18: "down arrow", 19: "up arrow", 4: "t", 5: "g", 6: "f", 7: "h",
  20: "l", 21: "j", 22: "k", 23: "i",
};
const STICK_PAD = {
  16: "LEFT_STICK_X:+1", 17: "LEFT_STICK_X:-1", 18: "LEFT_STICK_Y:+1", 19: "LEFT_STICK_Y:-1",
  20: "RIGHT_STICK_X:+1", 21: "RIGHT_STICK_X:-1", 22: "RIGHT_STICK_Y:+1", 23: "RIGHT_STICK_Y:-1",
};
const WONDERSWAN = { ...KEYS, 13: "i", 12: "k", 10: "j", 11: "l" };
const WONDERSWAN_PAD = { ...PAD, 13: "RIGHT_STICK_Y:-1", 12: "RIGHT_STICK_Y:+1", 10: "RIGHT_STICK_X:-1", 11: "RIGHT_STICK_X:+1" };
const LAYOUT_OF_KEYS = {
  "3ds": [
    { ...KEYS, ...STICK_KEYS, 12: "1", 13: "2", 14: undefined },
    { ...PAD, ...STICK_PAD, 12: "LEFT_BOTTOM_SHOULDER", 13: "RIGHT_BOTTOM_SHOULDER" },
  ],
  // The controller without sticks: with the other one, this version of the core stops in many games.
  psx: [
    { ...KEYS, 12: "1", 13: "2", 14: undefined },
    { ...PAD, 12: "LEFT_BOTTOM_SHOULDER", 13: "RIGHT_BOTTOM_SHOULDER", 14: undefined },
  ],
  ngp: [{ ...KEYS, 0: "x", 8: "z" }, PAD],
  ngpc: [{ ...KEYS, 0: "x", 8: "z" }, PAD],
  // The right D-pad of the Virtual Boy, and the second set of buttons of the WonderSwan.
  virtualboy: [{ ...KEYS, 19: "i", 18: "k", 17: "j", 16: "l" }, { ...PAD, 16: "RIGHT_STICK_X:+1", 17: "RIGHT_STICK_X:-1", 18: "RIGHT_STICK_Y:+1", 19: "RIGHT_STICK_Y:-1" }],
  wonderswan: [WONDERSWAN, WONDERSWAN_PAD],
  "wonderswan-color": [WONDERSWAN, WONDERSWAN_PAD],
  // A and B are the buttons 0 and 1 of the core, Z is 12, and the right stick is C.
  n64: [
    { ...STICK_KEYS, 0: "x", 1: "z", 12: "a", 10: "q", 11: "w", 3: "enter" },
    { ...PAD, ...STICK_PAD, 0: "BUTTON_1", 1: "BUTTON_3", 12: "LEFT_BOTTOM_SHOULDER" },
  ],
};

/** The player's own keys, by button number: `own` is by button name, as in src/profile.ts. */
const A_FIRST = ["ngp", "ngpc"]; // their button A is the left one, which the core has as 0
function ownKeys(platform, own) {
  if (!own) return {};
  const name = (button) => ({ up: "up arrow", down: "down arrow", left: "left arrow", right: "right arrow" })[own[button]] ?? own[button];
  const stick = platform === "3ds" || platform === "n64";
  const numbers = {
    ...(platform === "n64" ? { A: 0, B: 1, Y: 12 } : { A: 8, B: 0, X: 9, Y: 1, Select: 2 }), L: 10, R: 11, Start: 3,
    ...(A_FIRST.includes(platform) && { A: 0, B: 8 }),
    ...(stick ? { Right: 16, Left: 17, Down: 18, Up: 19 } : { Up: 4, Down: 5, Left: 6, Right: 7 }),
  };
  if (platform.startsWith("wonderswan")) delete numbers.L, delete numbers.R; // it has none, and the core other uses for these
  return Object.fromEntries(Object.entries(numbers).map(([button, number]) => [number, name(button)]));
}

function controls(platform, own) {
  const [usual, pad] = LAYOUT_OF_KEYS[platform] ?? [KEYS, PAD];
  const keys = { ...usual, ...own };
  if (CORES[platform].scheme) delete keys[14]; // without a microphone, this can be a switch of the console
  const player = {};
  // The emulator expects all 30, including the ones that are not used.
  for (let i = 0; i < 30; i++) player[i] = keys[i] ? { value: keys[i], value2: pad[i] } : { value: "", value2: "" };
  return { 0: player, 1: {}, 2: {}, 3: {} };
}

// A 3DS game keeps a folder of files. The server takes and gives it as a zip without
// compression: see pack() in savefile.py, which this has to match byte for byte.
const CRC = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let i = 0; i < 8; i++) n = n & 1 ? (n >>> 1) ^ 0xedb88320 : n >>> 1;
  return n;
});
const crc32 = (data) => {
  let crc = ~0;
  for (const byte of data) crc = CRC[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return ~crc >>> 0;
};

function zip(files) {
  const utf8 = new TextEncoder();
  const entries = files.map(([name, data]) => [utf8.encode(name), data ?? new Uint8Array()]);
  const compare = (a, b) => {
    for (let i = 0; i < a.length && i < b.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
    return a.length - b.length;
  };
  entries.sort(([a], [b]) => compare(a, b));
  const size = entries.reduce((sum, [name, data]) => sum + 30 + 46 + 2 * name.length + data.length, 22);
  const out = new Uint8Array(size);
  const view = new DataView(out.buffer);
  const central = [];
  let at = 0;
  for (const [name, data] of entries) {
    const start = at;
    const crc = crc32(data);
    // Version, flags and method, 1 January 1980, checksum, both sizes, name length.
    const common = (p) => {
      view.setUint16(p, 20, true);
      view.setUint16(p + 6, 0, true);
      view.setUint16(p + 8, 33, true);
      view.setUint32(p + 10, crc, true);
      view.setUint32(p + 14, data.length, true);
      view.setUint32(p + 18, data.length, true);
      view.setUint16(p + 22, name.length, true);
    };
    view.setUint32(at, 0x04034b50, true);
    common(at + 4);
    out.set(name, at + 30);
    out.set(data, at + 30 + name.length);
    at += 30 + name.length + data.length;
    central.push([start, name, common]);
  }
  const directory = at;
  for (const [start, name, common] of central) {
    view.setUint32(at, 0x02014b50, true);
    view.setUint16(at + 4, 0x0314, true); // made on Unix
    common(at + 6);
    view.setUint32(at + 38, 0o600 << 16, true);
    view.setUint32(at + 42, start, true);
    out.set(name, at + 46);
    at += 46 + name.length;
  }
  view.setUint32(at, 0x06054b50, true);
  view.setUint16(at + 8, central.length, true);
  view.setUint16(at + 10, central.length, true);
  view.setUint32(at + 12, at - directory, true);
  view.setUint32(at + 16, directory, true);
  return out;
}

/** Only reads what zip() and the server write. */
function unzip(data) {
  const view = new DataView(data.buffer, data.byteOffset, data.length);
  const files = [];
  for (let at = 0; at + 30 <= data.length && view.getUint32(at, true) === 0x04034b50; ) {
    const size = view.getUint32(at + 18, true);
    const from = at + 30 + view.getUint16(at + 26, true);
    const name = new TextDecoder().decode(data.subarray(at + 30, from));
    at = from + view.getUint16(at + 28, true) + size;
    files.push([name, name.endsWith("/") ? null : data.slice(at - size, at)]);
  }
  return files;
}

const list = (fs, path) => fs.readdir(path).filter((name) => name !== "." && name !== "..");
const isDir = (fs, path) => fs.isDir(fs.stat(path).mode);

function makeDir(fs, path) {
  let made = "";
  for (const part of path.split("/").filter(Boolean)) {
    made += `/${part}`;
    if (!fs.analyzePath(made).exists) fs.mkdir(made);
  }
}

function empty(fs, folder) {
  for (const name of list(fs, folder)) {
    const path = `${folder}/${name}`;
    if (isDir(fs, path)) {
      empty(fs, path);
      fs.rmdir(path);
    } else fs.unlink(path);
  }
}

function writeFolder(fs, folder, save) {
  for (const [name, data] of unzip(save)) {
    const path = `${folder}/${name}`;
    makeDir(fs, data ? path.slice(0, path.lastIndexOf("/")) : path);
    if (data) fs.writeFile(path, data);
  }
}

/**
 * The Neo Geo Pocket core only writes its save when it closes. A savestate holds the same file,
 * behind its name and its size.
 */
function readFlash(state) {
  const name = [9, ...new TextEncoder().encode("flashdata")];
  for (let at = state.indexOf(name[0]); at >= 0; at = state.indexOf(name[0], at + 1)) {
    if (!name.every((byte, i) => state[at + i] === byte)) continue;
    const view = new DataView(state.buffer, state.byteOffset, state.length);
    const from = at + name.length + 4;
    const size = view.getUint32(from - 4, true);
    // The file starts with its number, how many blocks it has, and its size.
    if (from + size <= state.length && view.getUint16(from, true) === 0x53 && view.getUint32(from + 4, true) === size) return state.slice(from, from + size);
  }
  return null;
}

/** The save folder as a zip, or null while the game has not saved. */
function readFolder(fs, folder) {
  const files = [];
  const walk = (name) => {
    const path = `${folder}/${name}`;
    if (!isDir(fs, path)) return files.push([name, fs.readFile(path)]);
    files.push([`${name}/`, null]);
    for (const child of list(fs, path)) walk(`${name}/${child}`);
  };
  for (const title of list(fs, folder)) {
    if (!fs.analyzePath(`${folder}/${title}/data`).exists) continue;
    for (const child of list(fs, `${folder}/${title}/data`)) walk(`${title}/data/${child}`);
  }
  return files.some(([name, data]) => data && !name.endsWith(".metadata")) ? zip(files) : null;
}

// The emulator shuts the game down when the page is about to close, even if the player then
// chooses to stay.
window.addEventListener("beforeunload", (e) => e.stopImmediatePropagation());

// A function, because the emulator's scripts load after this one.
const emulatorClass = (onError, discs, name) =>
  class extends EmulatorJS {
    failed = false;
    // A PlayStation game is many files, and too large to be kept in the browser or held twice.
    async downloadRom() {
      if (!discs) return super.downloadRom();
      const fs = this.gameManager.FS;
      const text = this.localization("Download Game Data");
      try {
        const answer = await fetch(discs);
        if (!answer.ok) throw new Error();
        const list = await answer.json();
        const total = list.flatMap((disc) => disc.files).reduce((sum, file) => sum + file.size, 0);
        let done = 0;
        const index = [];
        for (const [i, disc] of list.entries()) {
          for (const [j, file] of disc.files.entries()) {
            const data = new Uint8Array(file.size);
            const body = await fetch(`${discs}/${i + 1}/${j + 1}`);
            if (!body.ok) throw new Error();
            const reader = body.body.getReader();
            let at = 0;
            for (let part = await reader.read(); !part.done; part = await reader.read()) {
              data.set(part.value, at);
              at += part.value.length;
              this.textElem.innerText = `${text} ${Math.floor((100 * (done + at)) / total)}%`;
            }
            if (at !== file.size) throw new Error();
            done += at;
            fs.writeFile(`/${file.name}`, data, { canOwn: true });
          }
          // The emulator's disc menu shows the names of these files.
          const sheet = disc.cue === null ? disc.files[0].name : `Disc ${i + 1}.cue`;
          if (disc.cue !== null) fs.writeFile(`/${sheet}`, disc.cue);
          index.push(`${sheet}\n`);
        }
        this.fileName = `${name}.m3u`;
        fs.writeFile(`/${this.fileName}`, index.join(""));
      } catch {
        this.startGameError("Network Error");
        return new Promise(() => {}); // the page shows the error instead
      }
    }
    // The original draws its settings menu without a game, which can crash the whole tab.
    startGameError(message) {
      if (this.failed) return;
      this.failed = this.failedToStart = true;
      onError(message);
    }
    // It asks for the size of the game first and cannot handle a failure there.
    async downloadFile(...args) {
      const result = await super.downloadFile(...args);
      return result === -1 && args.some((a) => a?.method === "HEAD") ? { headers: {} } : result;
    }
    // It fills this menu before the settings that the menu changes exist.
    setupDisksMenu() {
      this.settings ??= {};
      this.allSettings ??= {};
      super.setupDisksMenu();
    }
    // Its version is fixed here, and the check would contact the EmulatorJS website.
    checkForUpdates() {}
  };

/**
 * Leaves the other ports of the console empty, so that games see one controller. A port that
 * the player has set up keys for in the emulator's own menu stays in use.
 */
function unplug(fs, core, stored) {
  const free = [1, 2, 3].filter((port) => !Object.values(stored?.controlSettings?.[port] ?? {}).some((key) => key?.value || key?.value2));
  // RetroArch only takes this from a remap file, which it finds by the core's name.
  const path = `/home/web_user/retroarch/userdata/config/remaps/${core}`;
  makeDir(fs, path);
  fs.writeFile(`${path}/${core}.rmp`, free.map((port) => `input_libretro_device_p${port + 1} = "0"\n`).join(""));
}

let emulator = null;
let started = false;
let folder = null; // of the save, on the 3DS
let flash = false; // on the Neo Geo Pocket

window.dsPlayer = {
  /**
   * platform: a key of CORES.
   * rom: address of the game. Its last part, without the extension, names the save.
   * save: Uint8Array, or null to start without one.
   * volume, keys: from the player's profile, or null for what was last set here.
   */
  start({ platform, rom, save, layout, volume, keys, onStart, onError }) {
    const name = rom.split("/").pop().replace(/\.[^.]+$/, "");
    const core = CORES[platform];
    const own = ownKeys(platform, keys);
    flash = core.save === ".flash";
    const [layoutOption, layouts] = core.layouts ?? [];
    emulator = new (emulatorClass(onError, core.discs && `${rom.slice(0, rom.lastIndexOf("/rom/"))}/discs`, name))("#game", {
      gameUrl: rom,
      gameName: "ds-portal", // one set of controls and settings for all games of a console
      dataPath: core.dataPath ?? "emulatorjs-4.2.3/",
      system: core.system,
      ...(core.scheme && { controlScheme: core.scheme }),
      startOnLoad: true,
      threads: core.threads ?? false,
      // A 3DS game is too large to be kept in the browser as well.
      ...(core.threads && { cacheConfig: { enabled: false } }),
      shaders: {},
      color: "#8b74e8",
      backgroundColor: "#000",
      defaultControllers: controls(platform, own),
      ...(volume !== null && { volume: volume / 100 }),
      defaultOptions: {
        lockMouse: "disabled",
        ...core.options,
        ...(layouts && { [layoutOption]: layouts[layout] }),
        "virtual-gamepad": "disabled", // the portal has its own touch buttons
      },
      hideSettings: ["save-state-slot", "save-state-location", "lockMouse", "keyboardInput", "virtual-gamepad", "virtual-gamepad-left-handed-mode"],
      // Savestates would bring back old saves, and the portal has its own full screen button.
      buttonOpts: {
        saveState: false, loadState: false, quickSave: false, quickLoad: false,
        saveSavFiles: false, loadSavFiles: false, cheat: false, netplay: false,
        cacheManager: false, exitEmulation: false, fullscreen: false,
      },
    });
    // This menu cannot be turned off above. It offers savestates again.
    emulator.config.buttonOpts.rightClick = false;
    emulator.elements.bottomBar.contextMenu?.[0].remove();
    let stored = null; // what the player has set in the emulator's menu
    emulator.on("saveDatabaseLoaded", (fs) => {
      if (["snes", "n64", "psx"].includes(platform)) unplug(fs, core.saves.split("/").pop(), stored);
      // The browser keeps saves too, perhaps old ones or another player's. The server's count.
      makeDir(fs, core.saves);
      empty(fs, core.saves);
      if (platform === "3ds") folder = { fs, path: core.saves };
      if (!save?.length) return;
      if (folder) writeFolder(fs, core.saves, save);
      else fs.writeFile(`${core.saves}/${name}${core.save}`, save);
    });
    emulator.on("start", () => {
      started = true;
      onStart();
    });
    // What the player chose in the portal wins over what is remembered here.
    try {
      const key = emulator.getLocalStorageKey();
      stored = JSON.parse(localStorage.getItem(key) ?? "null");
      if (stored?.settings) {
        delete stored.settings[layoutOption];
        delete stored.settings["virtual-gamepad"];
        delete stored.settings.disk; // the one that was in last, perhaps of another game
        if (volume !== null) Object.assign(stored, { volume: volume / 100, muted: volume === 0 });
        // Controllers have their profiles in the portal, which go by the usual places.
        for (const [number, usual] of Object.entries(controls(platform, own)[0])) {
          const control = stored.controlSettings?.[0]?.[number];
          if (control) control.value2 = usual.value2;
        }
        for (const [number, key] of Object.entries(own)) {
          const control = stored.controlSettings?.[0]?.[number];
          if (control) control.value = key;
        }
        localStorage.setItem(key, JSON.stringify(stored));
      }
    } catch {
      // Nothing remembered, or storage is blocked.
    }
  },

  /** The game's save as it is now, or null. */
  save() {
    if (!started) return null;
    if (flash) return readFlash(emulator.gameManager.getState());
    return folder ? readFolder(folder.fs, folder.path) : emulator.gameManager.getSaveFile();
  },

  focus() {
    window.focus();
    emulator?.elements.parent.focus();
  },
};
