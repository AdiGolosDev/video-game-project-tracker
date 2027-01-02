// Marks: spots he draws on a picture, parts of a song or moments in a film. This file keeps them, draws them and makes the pictures for the agents.
// large.js and part.js are the views he marks in. A mark is saved like typed text: first on this device, then on the server.
import { drawAround, openFilm } from "/filmtime.js";
import { openGif } from "/gif.js";
import { colour } from "/icons.js";
import { isStrip } from "/picture.js";
import { openSong } from "/player.js";
import { asText as soundAsText, pictureOf, wavOf } from "/sound.js";

const SAVE_MS = 500;
const NEAR = 0.5; // So many seconds before and after a moment go along. hearing.py counts on it
const SEND_MS = 60000; // Pictures take longer than text
const MOST_POINTS = 200;
const SPOT_SIDE = 480; // The cut-out is enlarged up to about this size
const WHOLE_SIDE = 960; // And a small whole picture up to this one, or the numbers would cover it
const MARGIN = 0.5; // So much around the spot, compared to its size
const LEAST_MARGIN = 16;
const LONGEST_SIDE = 4096;
const EDGE = "#000";

const local = key => `mark/${key}`;
const limits = points => {
  const xs = points.map(point => point[0]);
  const ys = points.map(point => point[1]);
  return { left: Math.min(...xs), top: Math.min(...ys), right: Math.max(...xs), bottom: Math.max(...ys) };
};
export const isInside = (points, x, y) => {
  let inside = false;
  points.forEach(([ax, ay], index) => {
    const [bx, by] = points.at(index - 1);
    if (ay > y !== by > y && x < (bx - ax) * (y - ay) / (by - ay) + ax) inside = !inside;
  });
  return inside;
};

// ---------- Pictures ----------

// Opens a picture: { width, height, delays (of a moving one, else empty), draw(context, index) }
export async function openPicture(address) {
  const response = await fetch(address);
  if (!response.ok) throw new Error("The file is gone");
  const blob = await response.blob();
  if (/\.gif(\?|$)/i.test(address)) {
    try {
      const gif = openGif(await blob.arrayBuffer());
      return gif.delays.length > 1 ? gif : { ...gif, delays: [] };
    } catch (problem) {
      console.error(problem); // Then it is shown like a picture that doesn't move
    }
  }
  const image = new Image();
  const source = URL.createObjectURL(blob);
  try {
    image.src = source;
    await image.decode();
  } finally {
    URL.revokeObjectURL(source);
  }
  return { width: image.naturalWidth, height: image.naturalHeight, delays: [], draw: context => context.drawImage(image, 0, 0) };
}

// Draws the line of a mark and its number beside it. A point of the picture stands at x + point * zoom.
// unit: how thick, 1 for a normal screen. room: { width, height } the number must stay in.
export function drawMark(context, { points, number }, { x, y, zoom }, { unit = 1, room, strong = false, open = false }) {
  context.beginPath();
  for (const [px, py] of points) context.lineTo(x + px * zoom, y + py * zoom);
  if (!open) context.closePath();
  context.lineJoin = context.lineCap = "round";
  for (const [line, thick] of [[EDGE, strong ? 7 : 5], [colour("mark"), strong ? 3.5 : 2]]) {
    context.strokeStyle = line;
    context.lineWidth = thick * unit;
    context.stroke();
  }
  if (!number) return;
  const label = labelOf(points, { x, y, zoom }, unit, room);
  if (!label) return;
  const [labelX, labelY] = label;
  context.beginPath();
  context.arc(labelX, labelY, 11 * unit, 0, 7);
  context.fillStyle = colour("mark");
  context.fill();
  context.strokeStyle = EDGE;
  context.lineWidth = 2 * unit;
  context.stroke();
  context.fillStyle = EDGE;
  context.font = `700 ${13 * unit}px system-ui, sans-serif`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillText(number, labelX, labelY + unit);
}

// The number stands outside of the line, where there is room. Returns null if the mark isn't in sight.
export function labelOf(points, { x, y, zoom }, unit, room) {
  const { left, top, right, bottom } = limits(points);
  if (x + right * zoom < 0 || y + bottom * zoom < 0 || x + left * zoom > room.width || y + top * zoom > room.height) return null;
  const away = 14 * unit;
  const at = x + right * zoom + away;
  const fits = at + away < room.width;
  return [Math.max(away, fits ? at : x + left * zoom - away), Math.min(room.height - away, Math.max(away, y + top * zoom))];
}

function canvasOf(width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width));
  canvas.height = Math.max(1, Math.round(height));
  return canvas;
}

// Cuts out a spot with some room around it: where it is in the source, and how much it is enlarged
function cutOf(source, { left, top, right, bottom }, times) {
  const margin = Math.max(LEAST_MARGIN, Math.max(right - left, bottom - top) * MARGIN);
  const x = Math.max(0, Math.floor(left - margin));
  const y = Math.max(0, Math.floor(top - margin));
  const width = Math.min(source.width, Math.ceil(right + margin)) - x;
  const height = Math.min(source.height, Math.ceil(bottom + margin)) - y;
  const room = SPOT_SIDE / Math.max(width, height);
  const zoom = room > 1 ? Math.floor(room) : Math.min(1, (LONGEST_SIDE - 8) / times / width, LONGEST_SIDE / height);
  return { x, y, width, height, zoom };
}

// The same place in another version, clean. box: [left, top, right, bottom]
export function spotOf(source, [left, top, right, bottom]) {
  const { x, y, width, height, zoom } = cutOf(source, { left, top, right, bottom }, 1);
  const canvas = canvasOf(width * zoom, height * zoom);
  const context = canvas.getContext("2d");
  context.imageSmoothingEnabled = zoom < 1;
  context.drawImage(source, x, y, width, height, 0, 0, canvas.width, canvas.height);
  return canvas;
}

// The spot twice, clean and with the line, because a line covers pixels
function drawSpot(source, mark) {
  const { x, y, width, height, zoom } = cutOf(source, limits(mark.points), 2);
  const canvas = canvasOf(width * zoom * 2 + 8, height * zoom);
  const context = canvas.getContext("2d");
  context.imageSmoothingEnabled = zoom < 1;
  const second = canvas.width - width * zoom;
  for (const at of [0, second]) context.drawImage(source, x, y, width, height, at, 0, width * zoom, height * zoom);
  context.beginPath();
  context.rect(second, 0, width * zoom, canvas.height);
  context.clip();
  drawMark(context, { points: mark.points }, { x: second - x * zoom, y: -y * zoom, zoom }, {});
  return canvas;
}

function drawWhole(source, marks) {
  if (isStrip(source)) return null; // It says nothing as a whole
  const side = Math.max(source.width, source.height);
  const zoom = side < WHOLE_SIDE ? Math.floor(WHOLE_SIDE / side) : Math.min(1, LONGEST_SIDE / side);
  const canvas = canvasOf(source.width * zoom, source.height * zoom);
  const context = canvas.getContext("2d");
  context.imageSmoothingEnabled = zoom < 1;
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  for (const mark of marks) drawMark(context, mark, { x: 0, y: 0, zoom }, { unit: Math.max(1, Math.max(canvas.width, canvas.height) / 900), room: canvas });
  return canvas;
}

const asText = canvas => canvas && canvas.toDataURL("image/png").split(",")[1];

// Fewer points, whole pixels, and nothing outside of the picture
export function tidyPoints(points, width, height) {
  const step = Math.max(1, points.length / MOST_POINTS);
  const fewer = Array.from({ length: Math.floor(points.length / step) }, (_, index) => points[Math.floor(index * step)]);
  return fewer.map(([x, y]) => [Math.min(width, Math.max(0, Math.round(x))), Math.min(height, Math.max(0, Math.round(y)))]);
}

// ---------- Keeping them ----------

// post(url, data, patience). pieceOf(area, name): the file as it is now. changed(): draw again.
export function makeMarks({ post, pieceOf, showError, changed }) {
  let known = []; // From the server
  const pending = new Map(); // key -> a mark this device has and the server doesn't yet. removed: to be taken away
  const pictures = new Map(); // key -> makes { spot, whole } or { spot, sound } to send
  let working = Promise.resolve(); // One after another, so nothing overtakes

  const all = () => [...known.filter(mark => !pending.has(mark.key)), ...[...pending.values()].filter(mark => !mark.removed)]
    .sort((a, b) => a.number - b.number);
  const of = item => all().filter(mark => mark.name === item.name && mark.version === item.token);
  const unsent = (area, names) => all().filter(mark => !mark.sent && mark.area === area && names.includes(mark.name));

  function keep(mark) {
    const { timer, refused, busy, ...plain } = mark;
    try {
      localStorage.setItem(local(mark.key), JSON.stringify(plain));
    } catch (problem) {
      console.error(problem); // The device is full. The server gets it anyway
    }
  }

  function later(mark, time = SAVE_MS) {
    clearTimeout(mark.timer);
    mark.timer = setTimeout(() => send(mark).catch(() => {}), time);
  }

  function put(mark, time) {
    clearTimeout(pending.get(mark.key)?.timer);
    const fresh = { ...mark, timer: null, refused: false, busy: false };
    pending.set(mark.key, fresh);
    keep(fresh);
    later(fresh, time);
    changed();
  }

  // Sends one mark and its pictures. Throws if it didn't work.
  function send(mark) {
    clearTimeout(mark.timer);
    mark.timer = null;
    mark.busy = true;
    const result = working.then(async () => {
      if (pending.get(mark.key) === mark) {
        try {
          if (mark.removed) {
            await post("/api/mark/remove", { key: mark.key });
            known = known.filter(other => other.key !== mark.key);
          } else {
            const { key, area, name, version, file, width, height, frame, frames, points, words, number } = mark;
            const { id } = await post("/api/mark", { key, area, name, version, file, width, height, frame, frames, points, words, number });
            const saved = { ...mark, number: id };
            known = [...known.filter(other => other.key !== key), saved];
            if (id !== number && pending.get(key) !== mark) Object.assign(pending.get(key), { number: id });
          }
        } catch (problem) {
          // The server said no, or it can't be reached. Only the second gets better by itself
          mark.refused = problem.constructor === Error;
          if (mark.refused) showError(`A mark isn't saved: ${problem.message}`);
          throw problem;
        }
        if (pending.get(mark.key) === mark) {
          pending.delete(mark.key);
          localStorage.removeItem(local(mark.key));
        }
      }
      await sendPictures(mark.key);
      changed();
    });
    working = result.catch(() => {}).then(() => { mark.busy = false; });
    return result;
  }

  async function sendPictures(key) {
    const ready = pictures.get(key);
    const mark = known.find(other => other.key === key);
    if (!ready || !mark) {
      pictures.delete(key);
      return;
    }
    const made = await ready();
    if (pictures.get(key) !== ready) return sendPictures(key); // He changed it meanwhile
    await post("/api/mark/pictures", { key, ...made }, SEND_MS);
    if (pictures.get(key) === ready) pictures.delete(key);
    if (made.spot) mark.pictured = true;
  }

  // Makes the pictures of a mark out of the frame that is shown right now, or the sound of a part out of its song or film
  function picture(mark, source) {
    if (mark.area === "effects") {
      const [from, to] = mark.points.map(([time]) => time / 1000);
      pictures.set(mark.key, async () => ({
        spot: asText(await drawAround(source, from, to)),
        sound: await soundAsText(wavOf(source.buffer, Math.max(0, from - NEAR), Math.min(source.buffer.duration, to + NEAR))),
      }));
      return;
    }
    if (mark.area === "music") {
      const [from, to] = mark.points.map(([time]) => time / 1000);
      pictures.set(mark.key, async () => ({
        spot: asText(pictureOf(source, { from, to, number: mark.number })), sound: await soundAsText(wavOf(source, from, to)),
      }));
      return;
    }
    const same = all().filter(other => other.name === mark.name && other.version === mark.version && other.frame === mark.frame);
    const made = { spot: asText(drawSpot(source, mark)), whole: asText(drawWhole(source, same)) };
    pictures.set(mark.key, () => made);
  }

  return {
    of, unsent,
    // The newest data from the server
    set(marks) {
      known = marks;
      for (const mark of known) {
        if (!mark.sent || !pending.has(mark.key)) continue;
        pending.delete(mark.key); // Sent from another device
        localStorage.removeItem(local(mark.key));
      }
      for (const mark of pending.values()) if (!mark.timer && !mark.refused && !mark.busy) later(mark, 0);
    },
    // What this device kept when the page was closed
    adopt() {
      for (const name of Object.keys(localStorage)) {
        if (!name.startsWith("mark/")) continue;
        const mark = { area: "art", ...JSON.parse(localStorage.getItem(name)) };
        if (!pending.has(mark.key)) put(mark, 0);
      }
    },
    // A new mark, drawn on this canvas
    add(mark, source) {
      const entry = { area: "art", ...mark, number: Math.max(0, ...of({ name: mark.name, token: mark.version }).map(other => other.number)) + 1, sent: false, pictured: false };
      pending.set(entry.key, entry);
      picture(entry, source);
      put(entry, 0);
      return entry.key;
    },
    write(key, words) {
      const mark = all().find(other => other.key === key);
      if (mark && !mark.sent && mark.words !== words) put({ ...mark, words });
    },
    // Another part of the song or film. place: { points, frame, frames }
    reshape(key, place, source) {
      const mark = all().find(other => other.key === key);
      if (!mark || mark.sent) return;
      const fresh = { ...mark, ...place, pictured: false };
      picture(fresh, source);
      put(fresh);
    },
    // source: the canvas with this frame, to draw the whole picture again without the mark
    remove(key, source) {
      const mark = all().find(other => other.key === key);
      if (!mark || mark.sent) return;
      pictures.delete(key);
      put({ ...mark, removed: true }, 0);
      if (mark.area !== "art") return;
      const other = of({ name: mark.name, token: mark.version }).find(other => other.frame === mark.frame);
      if (!other) return;
      const same = of({ name: mark.name, token: mark.version }).filter(left => left.frame === mark.frame);
      const before = pictures.get(other.key);
      const whole = asText(drawWhole(source, same));
      pictures.set(other.key, () => ({ ...before?.(), whole }));
      working = working.then(() => sendPictures(other.key)).catch(() => {});
    },
    // Before he sends them: everything must have arrived. Returns their keys.
    async ready(area, names) {
      for (const mark of [...pending.values()]) if (mark.area === area && names.includes(mark.name)) await send(mark);
      await working;
      const mine = unsent(area, names);
      for (const mark of mine) {
        if (mark.pictured && !pictures.has(mark.key)) continue;
        // The page was closed before its pictures were sent. They can only be made from the same version
        const piece = pieceOf(area, mark.name);
        const film = piece?.versions?.find(({ name }) => `${name}.mp4` === mark.file);
        if (!pictures.has(mark.key) && piece?.token === mark.version && film) {
          picture(mark, await openFilm(film.address));
        } else if (!pictures.has(mark.key) && piece?.token === mark.version && piece.preview && area === "music") {
          picture(mark, await openSong({ source: piece.preview, small: piece.small }));
        } else if (!pictures.has(mark.key) && piece?.token === mark.version && piece.preview) {
          const opened = await openPicture(piece.preview);
          const canvas = canvasOf(opened.width, opened.height);
          opened.draw(canvas.getContext("2d"), Math.max(0, mark.frame - 1));
          picture(mark, canvas);
        }
        await sendPictures(mark.key);
      }
      return mine.map(mark => mark.key);
    },
    // Is anything only on this device?
    waiting: () => pending.size > 0,
  };
}
