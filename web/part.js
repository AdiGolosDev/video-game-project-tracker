// Marking a part of a song: choose it on the waveform, hear it again and again, write what is wrong. Used by app.js.
import { now, openSong, pause, play, player } from "/player.js";
import { clock, drawSound, loudness } from "/sound.js";

const $ = selector => document.querySelector(selector);
const LONGEST = 30; // Seconds
const SHORTEST = 0.2;
const MOMENT = 1; // A tap marks this much before and after it
const TAP = 6; // Pixels
const NUDGE = 0.1;

export function makePart({ marks }) {
  const dialog = $("#part");
  const whole = $("#part-whole");
  const close = $("#part-close");
  const field = dialog.querySelector("textarea");
  let item = null;
  let title = "";
  let buffer = null;
  let bars = null;
  let selected = null; // The key of a mark
  let shape = null; // { from, to } while it is being changed
  let fromHere = null; // "From here" was pressed
  let window_ = null; // What the close view shows: { from, to }

  const song = () => ({ key: item.key, source: item.preview, small: item.small, state: item.token, name: item.name });
  const mine = () => item ? marks.of(item).filter(mark => !mark.closed) : [];
  const chosen = () => mine().find(mark => mark.key === selected);
  const timesOf = mark => ({ from: mark.points[0][0] / 1000, to: mark.points[1][0] / 1000 });
  const isOurs = () => player.key === item?.key;

  // ---------- Drawing ----------

  function prepare(canvas) {
    const sharp = devicePixelRatio || 1;
    const { clientWidth: width, clientHeight: height } = canvas;
    if (canvas.width !== Math.round(width * sharp) || canvas.height !== Math.round(height * sharp)) {
      canvas.width = Math.round(width * sharp);
      canvas.height = Math.round(height * sharp);
    }
    const context = canvas.getContext("2d");
    context.setTransform(sharp, 0, 0, sharp, 0, 0);
    return { context, width, height };
  }

  function draw() {
    if (!buffer || !dialog.open) return;
    const sounding = isOurs() ? now() : null;
    if (fromHere !== null && sounding !== null && sounding < fromHere) {
      // The song ended or began again: what he meant goes to its end
      const from = fromHere;
      fromHere = null;
      add({ from, to: buffer.duration });
      return;
    }
    const mark = chosen();
    const current = shape ?? (mark && timesOf(mark));
    const parts = mine().filter(other => other.key !== selected).map(other => ({ ...timesOf(other), number: other.number }));
    if (fromHere !== null) parts.push({ from: fromHere, to: Math.max(fromHere, Math.min(sounding ?? fromHere, fromHere + LONGEST)), strong: true });
    if (current) parts.push({ ...current, number: mark?.number, strong: true });
    drawSound(prepare(whole).context, { width: whole.clientWidth, height: whole.clientHeight, bars, from: 0, to: buffer.duration, parts, now: sounding });

    $("#part-chosen").hidden = !mark;
    if (mark && window_) {
      drawSound(prepare(close).context, { width: close.clientWidth, height: close.clientHeight, bars, ...window_, parts: [{ ...current, strong: true }], now: sounding });
      $("#part-times").textContent = `${clock(current.from)} to ${clock(current.to)} (${(current.to - current.from).toFixed(1)} s)`;
    }
    $("#part-play").textContent = isOurs() && player.playing ? "❚❚ Pause" : "▶ Play";
    $("#part-place").textContent = `${clock(sounding ?? 0)} / ${clock(buffer.duration)}`;
    const starts = $("#part-from");
    starts.disabled = !(isOurs() && player.playing);
    starts.textContent = fromHere === null ? "From here" : `To here (from ${clock(fromHere)})`;
    starts.classList.toggle("primary", fromHere !== null);
    $("#part-limit").hidden = fromHere === null || (sounding ?? 0) - fromHere < LONGEST;
  }

  function drawList() {
    const list = mine();
    const names = JSON.stringify(list.map(mark => [mark.key, mark.number, mark.sent]));
    const chips = $("#part-list");
    chips.hidden = !list.length;
    if (chips.dataset.names !== names) {
      chips.dataset.names = names;
      chips.replaceChildren(...list.map(mark => {
        const button = document.createElement("button");
        button.textContent = mark.number;
        button.title = mark.sent ? "Sent" : "Not sent yet";
        button.setAttribute("aria-label", `Mark ${mark.number}, ${button.title}`);
        button.classList.toggle("unsent-mark", !mark.sent);
        button.onclick = () => select(mark.key);
        return button;
      }));
    }
    list.forEach((mark, index) => chips.children[index].setAttribute("aria-pressed", mark.key === selected));
  }

  let ticking = false;
  function tick() {
    draw();
    ticking = dialog.open && isOurs() && player.playing;
    if (ticking) requestAnimationFrame(tick);
  }

  // ---------- Choosing ----------

  // The close view shows the part with some room on both sides
  function look({ from, to }) {
    const room = Math.max(1, (to - from) * 0.5);
    window_ = { from: Math.max(0, from - room), to: Math.min(buffer.duration, to + room) };
  }

  function select(key, listen = true) {
    selected = key;
    const mark = chosen();
    if (!mark) selected = null;
    if (mark) {
      const times = timesOf(mark);
      look(times);
      dialog.querySelector(".badge").textContent = mark.number;
      field.value = mark.words;
      field.readOnly = mark.sent;
      for (const own of dialog.querySelectorAll(".own-mark")) own.hidden = mark.sent;
      if (listen) hear(times);
    }
    drawList();
    draw();
  }

  const hear = ({ from, to }) => play(song(), from, [from, to]).catch(say);
  const say = problem => { $("#part-problem").textContent = `Can't play it: ${problem.message}`; $("#part-problem").hidden = false; };

  // Keeps a part inside the song and within its limits. fixed: the side that stays
  function limit({ from, to }, fixed = "from") {
    const { duration } = buffer;
    if (to < from) [from, to] = [to, from];
    if (to - from > LONGEST) if (fixed === "from") to = from + LONGEST; else from = to - LONGEST;
    if (to - from < SHORTEST) if (fixed === "from") to = from + SHORTEST; else from = to - SHORTEST;
    if (to > duration) [from, to] = [Math.min(from, duration - SHORTEST), duration];
    return { from: Math.max(0, from), to: Math.min(duration, Math.max(to, SHORTEST)) };
  }

  const points = ({ from, to }) => {
    const length = Math.round(buffer.duration * 1000);
    return [[Math.round(from * 1000), 0], [Math.min(length, Math.round(to * 1000)), 1]];
  };

  function add(times) {
    const key = marks.add({
      key: [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, "0")).join(""),
      area: "music", name: item.name, version: item.token, file: decodeURIComponent(item.preview.split("?")[0].split("/").at(-1)),
      width: Math.round(buffer.duration * 1000), height: 1, frame: 0, frames: 0, points: points(limit(times)), words: "",
    }, buffer);
    select(key);
  }

  function change(times, fixed) {
    shape = null;
    const next = limit(times, fixed);
    marks.reshape(selected, points(next), buffer);
    look(next);
    hear(next);
    draw();
  }

  // ---------- Fingers and the mouse ----------

  const timeAt = (canvas, event, { from, to }) => {
    const box = canvas.getBoundingClientRect();
    return Math.min(to, Math.max(from, from + (event.clientX - box.left) / box.width * (to - from)));
  };

  function drag(canvas, { start, move, end }) {
    let active = null;
    canvas.onpointerdown = event => {
      if (!buffer || event.button !== 0 || active !== null) return;
      active = event.pointerId;
      canvas.setPointerCapture(active);
      start(event);
    };
    canvas.onpointermove = event => { if (event.pointerId === active) move(event); };
    const finish = event => {
      if (event.pointerId !== active) return;
      active = null;
      end(event.type === "pointerup");
    };
    canvas.onpointerup = canvas.onpointercancel = finish;
  }

  let anchor = 0;
  let startX = 0;
  let moved = false;
  const all = () => ({ from: 0, to: buffer.duration });
  drag(whole, {
    start(event) {
      anchor = timeAt(whole, event, all());
      startX = event.clientX;
      moved = false;
    },
    move(event) {
      moved ||= Math.abs(event.clientX - startX) > TAP;
      if (!moved) return;
      selected = null;
      const time = timeAt(whole, event, all());
      shape = limit({ from: Math.min(anchor, time), to: Math.max(anchor, time) }, time < anchor ? "to" : "from");
      draw();
    },
    // done: false if the phone took the finger for scrolling
    end(done) {
      const times = shape;
      shape = null;
      if (moved && times && (done || times.to - times.from > 1)) {
        add(times);
      } else if (done && !moved) {
        const there = mine().find(mark => anchor >= timesOf(mark).from && anchor <= timesOf(mark).to);
        if (there) select(there.key);
        else add({ from: Math.max(0, anchor - MOMENT), to: Math.min(buffer.duration, anchor + MOMENT) });
      } else {
        draw();
      }
    },
  });

  let side = null;
  drag(close, {
    start(event) {
      const mark = chosen();
      if (!mark || mark.sent) return;
      const times = timesOf(mark);
      const time = timeAt(close, event, window_);
      side = Math.abs(time - times.from) < Math.abs(time - times.to) ? "from" : "to";
      shape = times;
    },
    move(event) {
      if (!shape) return;
      const time = timeAt(close, event, window_);
      const other = side === "from" ? shape.to : shape.from;
      // The ends can't pass each other
      shape = limit(side === "from" ? { from: Math.min(time, other - SHORTEST), to: other } : { from: other, to: Math.max(time, other + SHORTEST) }, side === "from" ? "to" : "from");
      draw();
    },
    end() { if (shape) change(shape, side === "from" ? "to" : "from"); },
  });

  for (const button of dialog.querySelectorAll("[data-nudge]")) {
    button.onclick = () => {
      const times = timesOf(chosen());
      const end = button.dataset.nudge;
      times[end] += Number(button.dataset.by) * NUDGE;
      if (times.to - times.from < SHORTEST) return;
      change(times, end === "from" ? "to" : "from");
    };
  }

  // ---------- Buttons ----------

  $("#part-play").onclick = () => {
    if (isOurs() && player.playing) pause();
    else play(song(), isOurs() ? now() : 0).catch(say);
  };
  function toHere() {
    const from = fromHere;
    fromHere = null;
    if (from !== null) add({ from, to: Math.max(from + SHORTEST, now()) });
  }
  $("#part-from").onclick = () => {
    if (fromHere !== null) {
      toHere();
      return;
    }
    // The whole song goes on, also if only a part was sounding
    const here = now();
    fromHere = here;
    select(null);
    play(song(), here).catch(say);
  };
  // Done with this part, so it doesn't go on repeating
  function finish() {
    if (isOurs() && player.playing) pause();
    select(null);
  }
  $("#part-again").onclick = () => hear(timesOf(chosen()));
  dialog.querySelector("[data-delete]").onclick = () => {
    marks.remove(selected, buffer);
    finish();
  };
  dialog.querySelector("[data-ok]").onclick = finish;
  $("#part-done").onclick = () => dialog.close();
  field.oninput = () => marks.write(selected, field.value);
  dialog.onclose = () => {
    if (isOurs() && player.playing && fromHere !== null) toHere(); // Nothing he began gets lost
    if (isOurs()) pause();
    item = buffer = bars = shape = fromHere = selected = null;
  };
  new ResizeObserver(draw).observe(whole);

  return {
    isOpen: () => dialog.open,
    close: () => dialog.close(),
    async open(name, newItem) {
      item = newItem;
      title = name;
      selected = shape = fromHere = null;
      $("#part h2").textContent = title;
      $("#part-file").textContent = item.name;
      $("#part-problem").hidden = false;
      $("#part-problem").textContent = "Loading the song…";
      $("#part-body").hidden = true;
      dialog.showModal();
      try {
        const loaded = await openSong(song());
        if (item !== newItem) return;
        buffer = loaded;
        bars = loudness(buffer);
        $("#part-problem").hidden = true;
        $("#part-body").hidden = false;
        select(null);
      } catch (problem) {
        if (item === newItem) $("#part-problem").textContent = `This song can't be opened: ${problem.message}`;
      }
    },
    // The data or the player changed
    draw() {
      if (!dialog.open || !buffer) return;
      drawList();
      const mark = chosen();
      if (selected && !mark) select(null);
      else if (mark && document.activeElement !== field) field.value = mark.words;
      draw();
      if (!ticking) tick();
    },
  };
}
