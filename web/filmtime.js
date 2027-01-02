// Films exactly to the picture: which one is on the screen, one on, one back, and cut-outs for the agents.
// Used by part.js to mark a moment, by check.js to compare one, and by marks.js.
import { exact } from "/sound.js";

const LONGEST_LOAD = 15000; // Milliseconds. Some browsers say nothing at all about a film they can't show
const PATIENCE = 100; // Milliseconds. If the picture was there already, the browser says nothing about it
const AROUND = 0.4; // So many seconds before and after a moment are played with it
const HOLD = 400; // Milliseconds until a held button goes on by itself
const AGAIN = 90;
const SMALL = 480; // The width of one picture in a cut-out

// ---------- When each picture starts ----------

// The browser doesn't tell how many pictures a film has, so its table of contents (the boxes of an mp4 file) is read here
function* boxes(view, from, to) {
  while (from + 8 <= to) {
    let size = view.getUint32(from);
    const name = String.fromCharCode(...[4, 5, 6, 7].map(at => view.getUint8(from + at)));
    const head = size === 1 ? 16 : 8;
    if (size === 1) size = Number(view.getBigUint64(from + 8));
    if (size === 0) size = to - from;
    if (size < head) return;
    yield { name, from: from + head, to: Math.min(to, from + size) };
    from += size;
  }
}
const inside = (view, box, ...names) => names.reduce((found, name) => found && [...boxes(view, found.from, found.to)].find(other => other.name === name), box);

/** { starts: the second each picture starts at, end } */
export function picturesOf(data) {
  const view = new DataView(data);
  const movie = inside(view, { from: 0, to: data.byteLength }, "moov");
  const isPicture = track => { const kind = inside(view, track, "mdia", "hdlr"); return kind && view.getUint32(kind.from + 8) === 0x76696465; }; // "vide"
  const track = movie && [...boxes(view, movie.from, movie.to)].find(box => box.name === "trak" && isPicture(box));
  const table = track && inside(view, track, "mdia", "minf", "stbl");
  const lengths = table && inside(view, table, "stts");
  if (!lengths) throw new Error("its pictures can't be counted");
  const units = box => view.getUint32(box.from + (view.getUint8(box.from) ? 20 : 12));
  const scale = units(inside(view, track, "mdia", "mdhd"));

  // Where the film really begins: coded pictures can lie before it, or it waits a moment
  let begin = 0;
  const edits = inside(view, track, "edts", "elst");
  for (let index = 0; edits && index < view.getUint32(edits.from + 4); index++) {
    const long = view.getUint8(edits.from) === 1;
    const at = edits.from + 8 + index * (long ? 20 : 12);
    const [length, first] = long ? [Number(view.getBigUint64(at)), Number(view.getBigInt64(at + 8))] : [view.getUint32(at), view.getInt32(at + 4)];
    if (first >= 0) {
      begin += first;
      break;
    }
    begin -= length / units(inside(view, movie, "mvhd")) * scale;
  }

  const shifts = []; // Pictures aren't stored in the order they are shown in
  const order = inside(view, table, "ctts");
  for (let index = 0; order && index < view.getUint32(order.from + 4); index++) {
    const at = order.from + 8 + index * 8;
    for (let left = view.getUint32(at); left > 0; left--) shifts.push(view.getInt32(at + 4));
  }
  const starts = [];
  let time = 0;
  let length = 0;
  for (let index = 0; index < view.getUint32(lengths.from + 4); index++) {
    const at = lengths.from + 8 + index * 8;
    length = view.getUint32(at + 4);
    for (let left = view.getUint32(at); left > 0; left--, time += length) starts.push((time + (shifts[starts.length] ?? 0) - begin) / scale);
  }
  starts.sort((a, b) => a - b);
  const shown = starts.filter(start => start > -0.0001);
  return { starts: shown, end: shown.at(-1) + length / scale };
}

/** Everything about a film: { blob, starts, end, buffer: its sound } */
export async function openFilm(address) {
  const response = await fetch(address);
  if (!response.ok) throw new Error("the file is gone");
  const blob = await response.blob();
  const { starts, end } = picturesOf(await blob.arrayBuffer());
  const context = new OfflineAudioContext(2, 1, 48000);
  const buffer = await context.decodeAudioData(await blob.arrayBuffer()).catch(() => context.createBuffer(1, Math.ceil(end * 48000), 48000)); // A silent film
  return { blob, starts, end, buffer };
}

/** The number of the picture at this second, from 0 */
export function pictureAt({ starts }, time) {
  let [low, high] = [0, starts.length - 1];
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (starts[middle] <= time + 0.0005) low = middle;
    else high = middle - 1;
  }
  return low;
}
export const endOf = ({ starts, end }, number) => starts[number + 1] ?? end;

// ---------- The screen ----------

/** Shows the film in a <video>. changed(): another picture is there, or it stopped. */
export function makeScreen(video, film, changed = () => {}) {
  const address = URL.createObjectURL(film.blob);
  let shown = 0; // What is really on the screen, as far as the browser says it
  let wanted = null;
  let running = null;
  let stopAt = null;
  // Some browsers count from the first coded picture, not from the first shown one. That is always the same difference, and it is
  // learned at the first picture, where no older message can be meant. Without it only the time of the film counts
  let lag = null;
  let closed = false; // From then on it says nothing and doesn't touch the video, which can show another film already
  let drop = () => {}; // Ends the seek that is running

  // Always to the middle of a picture. At its very beginning some browsers still show the one before
  const seek = number => new Promise(resolve => {
    let told = null;
    let call = null;
    let timer = null;
    drop = () => {
      clearTimeout(timer); // Or it would end the next one
      video.onseeked = null;
      if (call !== null) video.cancelVideoFrameCallback(call);
    };
    const finish = () => {
      drop();
      if (!number && told !== null) lag ??= told - film.starts[0];
      shown = pictureAt(film, told === null || lag === null ? video.currentTime : told - lag);
      resolve();
    };
    // The first message can still be about the picture before. So if it isn't the wanted one, the last message counts
    const fits = () => told !== null && (lag === null ? number === 0 : pictureAt(film, told - lag) === number);
    const listen = () => {
      call = video.requestVideoFrameCallback?.((_, { mediaTime }) => {
        told = mediaTime;
        if (fits() && !video.seeking) finish();
        else listen();
      }) ?? null;
    };
    listen();
    video.onseeked = () => { if (fits()) finish(); else timer = setTimeout(finish, call === null ? 0 : PATIENCE); };
    video.currentTime = (film.starts[number] + endOf(film, number)) / 2;
  });
  let patience = null;
  const ready = new Promise((resolve, reject) => {
    const refuse = () => reject(new Error("this browser can't show this film"));
    video.onloadeddata = resolve;
    video.onerror = refuse;
    patience = setTimeout(refuse, LONGEST_LOAD);
  }).then(() => {
    clearTimeout(patience);
    return seek(0);
  });
  video.src = address;

  async function follow() {
    try {
      await ready;
      while (wanted !== null) {
        const number = wanted;
        wanted = null;
        await seek(number);
        if (!closed) changed();
      }
    } finally {
      running = null;
    }
    return shown;
  }

  /** Goes to a picture. Returns the number of the one that is really there then. A finger can be faster: only the last wish counts. */
  function show(number) {
    halt();
    wanted = Math.min(film.starts.length - 1, Math.max(0, number));
    running ??= follow();
    return running;
  }
  function halt() {
    stopAt = null;
    video.pause();
  }
  function watch() {
    if (closed || video.paused) return;
    shown = pictureAt(film, video.currentTime);
    if (stopAt !== null && video.currentTime >= stopAt.to) {
      const { back } = stopAt;
      show(back);
    } else {
      changed();
      requestAnimationFrame(watch);
    }
  }
  async function play(from, until = null) {
    await ready;
    await running;
    if (closed) return;
    stopAt = until;
    video.currentTime = from;
    try {
      await video.play();
    } catch (problem) {
      if (problem.name === "AbortError") return; // Stopped again right away
      throw problem;
    }
    requestAnimationFrame(watch);
  }
  video.onended = () => show(film.starts.length - 1);

  return {
    show, play,
    shown: () => shown,
    playing: () => !video.paused,
    now: () => video.paused ? film.starts[shown] : video.currentTime,
    pause: () => show(pictureAt(film, video.currentTime)),
    /** Plays a moment with what is around it, and goes back to it. */
    around: ({ from, to }) => play(Math.max(0, from - AROUND), { to: Math.min(film.end - 0.02, to + AROUND), back: pictureAt(film, from) }),
    close() {
      if (closed) return;
      halt();
      closed = true;
      wanted = null;
      clearTimeout(patience);
      drop();
      video.onended = video.onloadeddata = video.onerror = null;
      video.removeAttribute("src");
      video.load();
      URL.revokeObjectURL(address);
    },
  };
}

/** A button that goes on as long as it is held. action() can take its time: the next one waits for it. */
export function holdable(button, action) {
  let held = null;
  const stop = () => { held = null; };
  const wait = time => new Promise(resolve => setTimeout(resolve, time));
  button.onpointerdown = async event => {
    if (event.button !== 0) return;
    const mine = held = {};
    action();
    await wait(HOLD);
    while (held === mine && button.isConnected && button.getClientRects().length) {
      await action();
      await wait(AGAIN);
    }
  };
  button.onpointerup = button.onpointercancel = button.onpointerleave = stop;
  button.oncontextmenu = event => event.preventDefault(); // A long press on a phone
  button.onclick = event => { if (event.detail === 0) action(); }; // The keyboard
}

// ---------- For the agents ----------

/** The picture before a part, its first one, and the one after it, or its last one if it has several. Side by side, each with its time. */
export async function drawAround(film, from, to) {
  const first = pictureAt(film, from);
  const last = pictureAt(film, to - 0.001);
  const video = document.createElement("video");
  video.muted = video.playsInline = true;
  const screen = makeScreen(video, film);
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d");
  try {
    for (const [index, number] of [first - 1, first, last > first ? last : first + 1].entries()) {
      const there = number >= 0 && number < film.starts.length;
      const shown = await screen.show(there ? number : first);
      if (!index) {
        canvas.width = 3 * SMALL + 16;
        canvas.height = Math.round(SMALL * video.videoHeight / video.videoWidth) + 24;
        context.fillStyle = "#000";
        context.fillRect(0, 0, canvas.width, canvas.height);
      }
      const x = index * (SMALL + 8);
      context.fillStyle = "#fff";
      context.font = "14px system-ui, sans-serif";
      context.fillText(there ? `picture ${shown + 1}, ${exact(film.starts[shown])}` : "the film has no picture here", x + 4, 16);
      if (there) context.drawImage(video, x, 24, SMALL, canvas.height - 24);
    }
  } finally {
    screen.close();
  }
  return canvas;
}
