// The enlarged picture: zoom, the frames of a moving one, and marking spots on it. Used by app.js.
import { drawMark, isInside, labelOf, openPicture, tidyPoints } from "/marks.js";
import { canvasFor, inPieces } from "/picture.js";
import { makeZoom } from "/zoom.js";

const $ = selector => document.querySelector(selector);
const TAP = 8; // A shorter line is a tap: it makes a small circle
const TAP_CIRCLE = 16;
const NUMBER_REACH = 20; // So near to the number of a mark counts as a tap on it

// pieces(key): [{ topic, item }] to go through. closed(key): the last one that was shown.
export function makeLarge({ marks, pieces, closed }) {
  const large = $("#large");
  const ink = $("#ink");
  const panel = $("#mark-words");
  const field = panel.querySelector("textarea");
  let key = null; // The chosen file, and its place among the others
  let index = 0;
  let wanted = null; // The address that is being loaded
  let shown = null; // { key, item, source, picture, canvas, context }: what is on the screen
  let frame = 0;
  let playing = false;
  let marking = false;
  let stroke = null; // What is being drawn, in pixels of the picture
  let selected = null; // The key of a mark
  let first = 0; // The frame to stop at once the picture is there. 0: play

  const zoom = makeZoom($("#picture"), {
    onZoom: value => { $("#zoom-level").textContent = value === null ? "" : value >= 1 ? `${Math.round(value * 10) / 10}x` : `${Math.round(value * 100)}%`; },
    onPlace: drawInk,
    onTap: (x, y) => select(markAt(x, y)?.key ?? null),
    pen: () => marking && shown ? pen : null,
    sides: () => $("#next").offsetWidth ? 130 : 16,
  });

  // ---------- Going through the pictures ----------

  function step(direction) {
    const choices = pieces(key);
    if (!choices.length) return;
    const at = choices.findIndex(({ item }) => item.key === key);
    select(null);
    key = choices[((at < 0 ? index : at) + direction + choices.length) % choices.length].item.key;
    draw();
  }

  async function draw() {
    const choices = pieces(key);
    const at = choices.findIndex(({ item }) => item.key === key);
    if (at < 0) return; // Its file is gone: leave the last picture up.
    index = at;
    const { topic, item } = choices[at];
    // Nobody wants the picture to change under his finger
    const newer = marking && shown?.key === key && shown.source !== item.preview;
    $("#caption").textContent = newer ? "A newer version arrived. Close this to see it." : `${topic.name} · ${item.name} · ${at + 1} / ${choices.length}`;
    for (const button of large.querySelectorAll(".side")) button.hidden = choices.length < 2;
    drawTools();
    if (newer || item.preview === wanted) return;
    const source = wanted = item.preview;
    try {
      const picture = await openPicture(source);
      if (source !== wanted) return;
      const same = shown?.key === item.key;
      const { canvas, context } = canvasFor(picture);
      shown = { key: item.key, item, source, picture, canvas, context };
      const stop = Math.min(first, picture.delays.length);
      first = 0;
      show(Math.max(0, stop - 1));
      zoom.show(picture.delays.length ? canvas : inPieces(canvas, picture, item.name), picture.width, picture.height, same);
      play(picture.delays.length > 0 && !marking && !stop);
      drawTools();
    } catch (problem) {
      if (source !== wanted) return;
      console.error(problem);
      shown = null;
      play(false);
      zoom.clear("This image can't be opened");
      drawTools();
    }
  }

  // ---------- Frames ----------

  function show(number) {
    frame = number;
    const { canvas, context, picture } = shown;
    context.clearRect(0, 0, canvas.width, canvas.height);
    picture.draw(context, frame);
    $("#frame").value = frame + 1;
    $("#frame-number").textContent = `${frame + 1} / ${picture.delays.length}`;
    drawInk();
  }

  let due = 0;
  function tick(now) {
    if (!playing || !shown) return;
    if (now >= due) {
      const { delays } = shown.picture;
      // After a pause of the browser it goes on from here
      due = Math.max(due, now - 200) + delays[(frame + 1) % delays.length];
      show((frame + 1) % delays.length);
    }
    requestAnimationFrame(tick);
  }

  function play(wish) {
    const starts = wish && !playing;
    playing = wish;
    $("#play").textContent = playing ? "❚❚" : "▶";
    $("#play").setAttribute("aria-label", playing ? "Pause" : "Play");
    if (!starts) return;
    select(null);
    due = performance.now() + shown.picture.delays[frame];
    requestAnimationFrame(tick);
  }

  function turn(direction) {
    const count = shown?.picture.delays.length;
    if (!count) return;
    play(false);
    select(null);
    show((frame + direction + count) % count);
  }

  // ---------- Marks ----------

  const mine = () => shown ? marks.of(shown.item).filter(mark => !mark.closed) : [];
  const here = () => mine().filter(mark => mark.frame === (shown.picture.delays.length ? frame + 1 : 0));

  function drawInk() {
    const { clientWidth: width, clientHeight: height } = $("#picture");
    const sharp = devicePixelRatio || 1;
    if (ink.width !== Math.round(width * sharp) || ink.height !== Math.round(height * sharp)) {
      ink.width = Math.round(width * sharp);
      ink.height = Math.round(height * sharp);
    }
    const context = ink.getContext("2d");
    context.setTransform(sharp, 0, 0, sharp, 0, 0);
    context.clearRect(0, 0, width, height);
    if (!shown) return;
    const room = { width, height };
    for (const mark of here()) drawMark(context, mark, zoom.where(), { room, strong: mark.key === selected });
    if (stroke) drawMark(context, { points: stroke }, zoom.where(), { room, strong: true, open: true });
  }

  function markAt(x, y) {
    const place = zoom.where();
    const { clientWidth: width, clientHeight: height } = $("#picture");
    const near = here().find(({ points }) => {
      const label = labelOf(points, place, 1, { width, height });
      return label && Math.hypot(label[0] - x, label[1] - y) < NUMBER_REACH;
    });
    return near ?? (marking ? undefined : here().find(({ points }) => isInside(points, (x - place.x) / place.zoom, (y - place.y) / place.zoom)));
  }

  const inPicture = (x, y) => {
    const place = zoom.where();
    return [(x - place.x) / place.zoom, (y - place.y) / place.zoom];
  };
  const pen = {
    start: null,
    down(x, y) {
      this.start = [x, y];
      this.far = 0;
      stroke = [inPicture(x, y)];
    },
    move(x, y) {
      if (!stroke) return;
      this.far = Math.max(this.far, Math.hypot(x - this.start[0], y - this.start[1]));
      stroke.push(inPicture(x, y));
      drawInk();
    },
    up() {
      if (!stroke) return;
      const drawn = stroke;
      stroke = null;
      if (this.far >= TAP) {
        add(drawn);
        return;
      }
      const known = markAt(...this.start);
      if (known) {
        select(known.key);
        return;
      }
      const [x, y] = drawn[0];
      const around = Math.max(2, TAP_CIRCLE / zoom.where().zoom);
      add(Array.from({ length: 24 }, (_, part) => [x + around * Math.cos(part * Math.PI / 12), y + around * Math.sin(part * Math.PI / 12)]));
    },
    // A second finger: he wants to zoom. A longer line was meant
    cancel() {
      if (this.far >= 4 * TAP) this.up();
      stroke = null;
      drawInk();
    },
  };

  function add(points) {
    const { item, picture, canvas, source } = shown;
    const moving = picture.delays.length;
    // Everything next to the picture: there is nothing to mark
    const tidy = tidyPoints(points, picture.width, picture.height);
    if (!points.some(([x, y]) => x >= 0 && y >= 0 && x <= picture.width && y <= picture.height)) {
      drawInk();
      return;
    }
    const id = marks.add({
      key: [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, "0")).join(""),
      name: item.name, version: item.token, file: decodeURIComponent(source.split("?")[0].split("/").at(-1)),
      width: picture.width, height: picture.height, frame: moving ? frame + 1 : 0, frames: moving, points: tidy, words: "",
    }, canvas);
    select(id);
    field.focus();
  }

  function select(id) {
    const mark = mine().find(other => other.key === id);
    selected = mark?.key ?? null;
    panel.hidden = !mark;
    if (mark) {
      if (mark.frame && mark.frame !== frame + 1) {
        play(false);
        show(mark.frame - 1);
      }
      panel.querySelector(".badge").textContent = mark.number;
      field.value = mark.words;
      field.readOnly = mark.sent;
      panel.querySelector("[data-delete]").hidden = mark.sent;
    }
    drawTools();
    drawInk();
  }

  function setMarking(wish) {
    marking = wish;
    if (marking && playing) play(false);
    if (!marking) select(null);
    $("#picture").classList.toggle("marking", marking);
    zoom.refit(); // On a phone the buttons at the sides make room
    drawTools();
  }

  function drawTools() {
    const moving = shown?.picture.delays.length ?? 0;
    $("#frames").hidden = !moving;
    $("#frame").max = moving || 1;
    $("#mark").setAttribute("aria-pressed", marking);
    $("#mark-hint").hidden = !marking || Boolean(selected) || Boolean(stroke);
    const list = mine();
    const chips = $("#mark-list");
    chips.hidden = !list.length;
    const names = JSON.stringify(list.map(mark => [mark.key, mark.number, mark.sent, mark.frame]));
    if (chips.dataset.names !== names) {
      chips.dataset.names = names;
      chips.replaceChildren(...list.map(mark => {
        const button = document.createElement("button");
        button.textContent = mark.number;
        button.title = `${mark.sent ? "Sent" : "Not sent yet"}${mark.frame ? `, frame ${mark.frame}` : ""}`;
        button.setAttribute("aria-label", `Mark ${mark.number}, ${button.title}`);
        button.classList.toggle("unsent-mark", !mark.sent);
        button.onclick = () => select(mark.key);
        return button;
      }));
    }
    list.forEach((mark, at) => {
      const chip = chips.children[at];
      chip.setAttribute("aria-pressed", mark.key === selected);
      if (mark.key === selected) chips.scrollLeft = chip.offsetLeft - chips.offsetLeft - (chips.clientWidth - chip.offsetWidth) / 2;
    });
  }

  field.oninput = () => marks.write(selected, field.value);
  panel.querySelector("[data-ok]").onclick = () => select(null);
  panel.querySelector("[data-delete]").onclick = () => {
    const id = selected;
    marks.remove(id, shown.canvas);
    select(null);
  };

  const ZOOMS = { in: () => zoom.step(1), out: () => zoom.step(-1), fit: zoom.fit, one: zoom.one };
  for (const button of large.querySelectorAll("[data-zoom]")) button.onclick = ZOOMS[button.dataset.zoom];
  $("#previous").onclick = () => step(-1);
  $("#next").onclick = () => step(1);
  $("#close").onclick = () => large.close();
  $("#mark").onclick = () => setMarking(!marking);
  $("#play").onclick = () => { if (shown) play(!playing); };
  $("#frame-back").onclick = () => turn(-1);
  $("#frame-on").onclick = () => turn(1);
  let sliding = false;
  $("#frame").oninput = () => {
    play(false);
    select(null);
    if (sliding) return;
    // A far jump in a long GIF takes a moment, so only the newest place counts
    sliding = true;
    requestAnimationFrame(() => {
      sliding = false;
      if (shown) show($("#frame").valueAsNumber - 1);
    });
  };
  // A click next to the picture closes it. Dragging the picture never does, and drawing neither.
  $("#picture").onclick = event => { if (event.target === $("#picture") && !marking) large.close(); };
  large.onclose = () => {
    pen.up(); // A line that isn't finished is kept
    const last = key;
    setMarking(false);
    play(false);
    key = wanted = shown = null;
    zoom.clear();
    closed(last);
  };

  const KEYS = {
    ArrowLeft: () => step(-1), ArrowRight: () => step(1), ",": () => turn(-1), ".": () => turn(1), " ": () => { if (shown?.picture.delays.length) play(!playing); },
    m: () => setMarking(!marking), "+": ZOOMS.in, "=": ZOOMS.in, "-": ZOOMS.out, 0: zoom.fit, 1: zoom.one,
  };

  return {
    isOpen: () => large.open,
    close: () => large.close(),
    // frame: stop there instead of playing
    open(wish, mark = false, frame = 0) {
      key = wish;
      first = frame;
      large.showModal();
      $("#picture").focus(); // Else the space bar would press the first button
      setMarking(mark);
      draw();
    },
    // The data changed
    draw() {
      if (!large.open) return;
      draw();
      // Only the words of another device, never what he types
      if (selected && document.activeElement !== field) {
        const mark = mine().find(other => other.key === selected);
        if (mark) field.value = mark.words;
        else select(null);
      }
      drawInk();
    },
    // Returns true if the key was meant for this view
    press(event) {
      if (event.target.closest("textarea, input")) return false;
      const action = KEYS[event.key];
      if (!action || event.key === " " && event.target.closest("button")) return false;
      action();
      return true;
    },
  };
}
