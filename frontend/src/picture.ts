const WIDTH = 480;
const PATIENCE = 1500;
const DARK = 24;

function shrink(source: HTMLCanvasElement | HTMLVideoElement): HTMLCanvasElement | null {
  // Not instanceof: the elements of a frame are of its own classes.
  const [width, height] = "videoWidth" in source ? [source.videoWidth, source.videoHeight] : [source.width, source.height];
  if (!width || !height) return null;
  const draw = (x: number, y: number, w: number, h: number) => {
    const canvas = document.createElement("canvas");
    canvas.width = Math.min(WIDTH, Math.round(w));
    canvas.height = Math.max(1, Math.round((canvas.width * h) / w));
    const context = canvas.getContext("2d", { willReadFrequently: true })!;
    context.imageSmoothingQuality = "high";
    context.drawImage(source, x, y, w, h, 0, 0, canvas.width, canvas.height);
    return { canvas, context };
  };
  const { canvas, context } = draw(0, 0, width, height);
  const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
  let [left, top, right, bottom] = [canvas.width, canvas.height, -1, -1];
  for (let y = 0, i = 0; y < canvas.height; y++) {
    for (let x = 0; x < canvas.width; x++, i += 4) {
      if (Math.max(data[i], data[i + 1], data[i + 2]) <= DARK) continue;
      left = Math.min(left, x);
      right = Math.max(right, x);
      top = Math.min(top, y);
      bottom = y;
    }
  }
  // A black screen between two scenes says nothing, so the picture from before is kept.
  if (right - left < 8 || bottom - top < 8) return null;
  // Without the black bars beside the game, which are large on phones.
  const scale = width / canvas.width;
  return draw(left * scale, top * scale, (right - left + 1) * scale, (bottom - top + 1) * scale).canvas;
}

function screenOf(frame: HTMLIFrameElement | null) {
  // Of this site, so the page may look inside.
  const all = [...(frame?.contentDocument?.querySelectorAll<HTMLCanvasElement | HTMLVideoElement>("canvas, video") ?? [])];
  const area = (e: Element) => e.clientWidth * e.clientHeight;
  return all.sort((a, b) => area(b) - area(a))[0];
}

const send = (canvas: HTMLCanvasElement | null, gameId: number, save: string) =>
  new Promise<void>((done) => {
    if (!canvas) return done();
    canvas.toBlob(
      (blob) => {
        if (!blob) return done();
        const keepalive = blob.size < 60 * 1024;
        void fetch(`/api/games/${gameId}/saves/${save}/picture`, { method: "PUT", body: blob, keepalive }).then(() => done(), () => done());
      },
      "image/jpeg",
      0.8,
    );
  });

/**
 * Keeps what is on the game's screen as the picture of its save. Never fails, and never takes long:
 * the picture is only a help for choosing.
 */
export async function takePicture(frame: HTMLIFrameElement | null, gameId: number, save: string): Promise<void> {
  const late = new Promise<void>((done) => window.setTimeout(done, PATIENCE));
  const work = new Promise<void>((done) => {
    const screen = screenOf(frame);
    if (!screen) return done();
    // Emulators draw with WebGL, whose picture is only there until the frame has been shown.
    let tries = 20;
    const look = () => {
      try {
        const canvas = shrink(screen);
        if (canvas || --tries === 0) void send(canvas, gameId, save).then(done);
        else frame!.contentWindow!.requestAnimationFrame(look);
      } catch {
        done();
      }
    };
    frame!.contentWindow!.requestAnimationFrame(look);
  });
  await Promise.race([work, late]);
}

/** The same for a page that is about to go. Only for streams, which are not drawn with WebGL. */
export function takePictureNow(frame: HTMLIFrameElement | null, gameId: number, save: string): void {
  try {
    const screen = screenOf(frame);
    if (screen) void send(shrink(screen), gameId, save);
  } catch {
    // The one from before is kept.
  }
}
