// The library: small pictures for looking something up. Deciding happens on the page of a topic.
// A picture is drawn once at its small size, so many of them don't play at the same time.
import { drawBadge } from "/icons.js";
import { drawWave, waveform } from "/player.js";

const SIDE = 360; // Of a small picture, in real pixels
const LONG = 4; // This much wider than high: a strip of frames. Only its beginning is shown
const NEAR = "300px";
const BARS = 44; // Of a small waveform

// The loudest of each part, so single bars can be seen in a small picture
function coarse(bars) {
  const size = Math.max(1, Math.ceil(bars.length / BARS));
  return Array.from({ length: Math.ceil(bars.length / size) }, (_, part) => Math.max(...bars.slice(part * size, (part + 1) * size)));
}

const drawn = new Map(); // address -> a promise of the small picture

function shrink(address) {
  if (!drawn.has(address)) {
    const making = new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => {
        const { naturalWidth: width, naturalHeight: height } = image;
        const part = width > LONG * height ? height : width;
        const scale = Math.min(1, SIDE / Math.max(part, height));
        const small = document.createElement("canvas");
        small.width = Math.max(1, Math.round(part * scale));
        small.height = Math.max(1, Math.round(height * scale));
        small.getContext("2d").drawImage(image, 0, 0, part, height, 0, 0, small.width, small.height);
        resolve(small);
      };
      image.onerror = () => reject(new Error("no picture"));
      image.src = address;
    });
    drawn.set(address, making);
    making.catch(() => drawn.delete(address)); // The next one tries again
  }
  return drawn.get(address);
}

const watcher = new IntersectionObserver(entries => {
  for (const { target, isIntersecting } of entries) if (isIntersecting) target.near();
}, { rootMargin: NEAR });

/** A small picture, waveform or sign for one file. show(area, item) can be called again and again. */
export function makeThumb(kind = "") {
  const box = document.createElement("span");
  let wanted; // What is drawn or being drawn. Undefined: nothing
  let source = null;
  let area = null;
  let near = false;
  box.className = `thumb-box ${kind}`;
  box.setAttribute("aria-hidden", "true");

  async function draw() {
    const mine = source;
    if (!near || mine === wanted) return;
    wanted = mine;
    try {
      const canvas = document.createElement("canvas");
      if (!mine) {
        box.textContent = area === "effects" ? "♪ ▶" : "no picture";
        return;
      }
      if (area === "music") {
        const shape = await waveform(mine);
        if (mine !== source) return;
        box.replaceChildren(canvas);
        canvas.className = "thumb-wave";
        drawWave(canvas, { bars: coarse(shape.bars) }, 0, "dim");
        if (!canvas.width) wanted = undefined; // Another page was opened meanwhile. The next refresh draws it
        return;
      }
      const small = await shrink(mine);
      if (mine !== source) return;
      canvas.width = small.width;
      canvas.height = small.height;
      canvas.getContext("2d").drawImage(small, 0, 0);
      canvas.classList.toggle("crisp", Math.max(small.width, small.height) < 200);
      box.replaceChildren(canvas);
    } catch {
      if (mine === source) {
        wanted = undefined;
        box.textContent = "no picture";
      }
    }
  }
  box.near = () => {
    near = true;
    watcher.unobserve(box);
    draw();
  };
  watcher.observe(box);

  return {
    element: box,
    show(newArea, item) {
      area = newArea;
      const address = (area === "music" ? item.wave : area === "art" ? item.preview : null) ?? null;
      if (address !== source) wanted = undefined;
      source = address;
      draw();
    },
  };
}

/** The file that stands for a round. */
export const mainOf = round => round.pieces.find(item => item.name === round.main) ?? round.pieces[0];

/** The round that stands for a topic: what waits for him, else what he approved, else the newest. */
export const roundOf = topic => topic.rounds.find(round => round.status === "review") ?? topic.rounds.find(round => round.status === "approved") ?? topic.rounds[0];

/** One topic as a card with a small picture. open(topic): a tap. play(item): songs can be heard right here. */
export function makeTile({ open, play }) {
  const tile = document.createElement("article");
  const button = document.createElement("button");
  const words = document.createElement("span");
  const name = document.createElement("span");
  const badge = document.createElement("span");
  const marks = document.createElement("span");
  const thumb = makeThumb();
  let topic = null;
  let hear = null;
  tile.className = "tile";
  button.type = "button";
  button.className = "tile-open";
  words.className = "tile-words";
  name.className = "name";
  words.append(name, badge, marks);
  button.append(thumb.element, words);
  button.onclick = () => open(topic);
  tile.append(button);

  return {
    element: tile,
    update(newTopic, { open: openMarks, playing }) {
      topic = newTopic;
      const round = roundOf(topic);
      const item = mainOf(round);
      name.textContent = topic.name;
      drawBadge(badge, round.status);
      marks.hidden = !openMarks;
      if (openMarks) drawBadge(marks, "marks", openMarks === 1 ? "1 open mark" : `${openMarks} open marks`);
      thumb.show(topic.area, item);
      if (topic.area !== "music") return;
      if (!hear) {
        hear = document.createElement("button");
        hear.type = "button";
        hear.className = "round";
        tile.append(hear);
      }
      const sounds = playing === item.key;
      hear.textContent = sounds ? "❚❚" : "▶";
      hear.setAttribute("aria-label", `${sounds ? "Pause" : "Play"} ${topic.name}`);
      hear.onclick = () => play(item, sounds);
    },
  };
}
