// Marking a part of a song or a moment in a film: choose it on the waveform, hear it again, write what is wrong. Used by app.js.
// In a film everything goes by whole pictures, and the picture of the chosen moment stands above the waveform.
import { endOf, holdable, makeScreen, openFilm, pictureAt } from "/filmtime.js";
import { now, openSong, pause, play, player } from "/player.js";
import { clock, drawSound, exact, loudness } from "/sound.js";

const $ = selector => document.querySelector(selector);
const LONGEST = 30; // Seconds
const SHORTEST = 0.2;
const MOMENT = 1; // A tap marks this much before and after it
const TAP = 6; // Pixels
const NUDGE = 0.1;
const FINE = 1000; // How often a second the loudness of a film is measured. Its moments are short
const LEAST_ROOM = 0.15; // Seconds beside a moment in the close view. So one picture is wide enough for a finger
const WIDE_PICTURE = 8; // Pixels. From here on, lines show where the pictures begin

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

  let film = null; // Of the version he watched. Null for a song: { version, ...openFilm() }
  let screen = null;
  let opening = 0; // Counts up with every opening and closing. What was asked for before belongs to another window

  const song = () => ({ key: item.key, source: item.preview, small: item.small, state: item.token, name: item.name });
  const mine = () => item ? marks.of(item).filter(mark => !mark.closed && (!film || mark.file === fileOf(film))) : [];
  const chosen = () => mine().find(mark => mark.key === selected);
  const timesOf = mark => ({ from: mark.points[0][0] / 1000, to: mark.points[1][0] / 1000 });
  const fileOf = ({ version }) => `${version}.mp4`;
  const isOurs = () => Boolean(film) || player.key === item?.key;
  // What sounds: the player of the page, or the film itself, so that sound and picture stay together
  const playing = () => film ? screen.playing() : isOurs() && player.playing;
  const place = () => film ? screen.now() : now();
  const silence = () => film ? screen.pause() : pause();
  const start = (from, part) => film ? screen.play(from) : play(song(), from, part);
  const time = seconds => film ? exact(seconds) : clock(seconds);
  const isMoment = ({ from, to }) => Boolean(film) && pictureAt(film, from) === pictureAt(film, to - 0.001);
  const momentOf = number => ({ from: film.starts[number], to: endOf(film, number) });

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
    const sounding = isOurs() ? place() : null;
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
    drawSound(prepare(whole).context, { width: whole.clientWidth, height: whole.clientHeight, bars, perSecond: film ? FINE : undefined, from: 0, to: buffer.duration, parts, now: sounding });

    $("#part-chosen").hidden = !mark;
    if (mark && window_) {
      const lines = film ? film.starts.filter(start => start > window_.from && start < window_.to) : [];
      drawSound(prepare(close).context, { width: close.clientWidth, height: close.clientHeight, bars, perSecond: film ? FINE : undefined, ...window_, parts: [{ ...current, strong: true }], now: sounding,
        lines: close.clientWidth / lines.length >= WIDE_PICTURE ? lines : [] });
      $("#part-times").textContent = isMoment(current) ? `One picture, at ${time(current.from)}`
        : `${time(current.from)} to ${time(current.to)} (${(current.to - current.from).toFixed(film ? 3 : 1)} s)`;
      $("#part .nudges").hidden = mark.sent || isMoment(current);
    }
    $("#part-play").textContent = playing() ? "❚❚ Pause" : "▶ Play";
    $("#part-place").textContent = `${time(sounding ?? 0)} / ${time(buffer.duration)}`;
    const starts = $("#part-from");
    if (film) {
      $("#part-picture").textContent = `Picture ${screen.shown() + 1} of ${film.starts.length} · ${exact(film.starts[screen.shown()])}`;
      starts.disabled = false;
      starts.textContent = "Mark this moment";
      return;
    }
    starts.disabled = !playing();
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
    ticking = dialog.open && !film && playing(); // A film tells by itself when it has gone on
    if (ticking) requestAnimationFrame(tick);
  }

  // ---------- Choosing ----------

  // The close view shows the part with some room on both sides
  function look({ from, to }) {
    // A window that moves under his finger would be hard to hit
    if (film && window_ && from >= window_.from && to <= window_.to && to - from > (window_.to - window_.from) / 60) return;
    const room = Math.max(film ? LEAST_ROOM : 1, (to - from) * 0.5);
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
      if (film) screen.show(pictureAt(film, times.from)).catch(teller());
      else if (listen) hear(times);
    }
    drawList();
    draw();
  }

  const hear = ({ from, to }) => (film ? screen.around({ from, to }) : play(song(), from, [from, to])).catch(teller());
  // For what can go wrong later. A message about a film or song that is closed by then is dropped
  function teller() {
    const mine = opening;
    return problem => {
      if (mine !== opening) return;
      $("#part-problem").textContent = `Can't play it: ${problem.message}`;
      $("#part-problem").hidden = false;
    };
  }

  // Keeps a part inside the song and within its limits. fixed: the side that stays
  function limit({ from, to }, fixed = "from") {
    const { duration } = film ? { duration: film.end } : buffer;
    if (to < from) [from, to] = [to, from];
    if (film) {
      // Whole pictures
      const [first, last] = [pictureAt(film, from), pictureAt(film, Math.max(from, to - 0.001))];
      const most = pictureAt(film, LONGEST - 0.001); // So many pictures fit, counted from the start
      return { from: film.starts[Math.max(first, fixed === "to" ? last - most : 0)], to: endOf(film, fixed === "to" ? last : Math.min(last, first + most)) };
    }
    if (to - from > LONGEST) if (fixed === "from") to = from + LONGEST; else from = to - LONGEST;
    if (to - from < SHORTEST) if (fixed === "from") to = from + SHORTEST; else from = to - SHORTEST;
    if (to > duration) [from, to] = [Math.min(from, duration - SHORTEST), duration];
    return { from: Math.max(0, from), to: Math.min(duration, Math.max(to, SHORTEST)) };
  }

  const lengthOf = () => Math.round((film ? film.end : buffer.duration) * 1000);
  const pictureOf = ({ from }) => film ? { frame: pictureAt(film, from) + 1, frames: film.starts.length } : { frame: 0, frames: 0 };
  const points = ({ from, to }) => {
    const length = lengthOf();
    return [[Math.round(from * 1000), 0], [Math.min(length, Math.round(to * 1000)), 1]];
  };

  function add(times) {
    const key = marks.add({
      key: [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, "0")).join(""),
      area: film ? "effects" : "music", name: item.name, version: item.token, file: film ? fileOf(film) : decodeURIComponent(item.preview.split("?")[0].split("/").at(-1)),
      width: lengthOf(), height: 1, ...pictureOf(times), points: points(limit(times)), words: "",
    }, film ?? buffer);
    select(key);
  }

  function change(times, fixed) {
    shape = null;
    const next = limit(times, fixed);
    marks.reshape(selected, { points: points(next), ...pictureOf(next) }, film ?? buffer);
    look(next);
    if (film) screen.show(pictureAt(film, fixed === "to" || isMoment(next) ? next.from : next.to - 0.001)).catch(teller());
    else hear(next);
    draw();
  }

  // ---------- Moments in a film ----------

  // The moment he is setting: his chosen mark, as long as it is a single picture and not sent
  const moving = () => { const mark = chosen(); return film && mark && !mark.sent && isMoment(timesOf(mark)) ? mark : null; };

  // Goes to a picture, and the chosen moment goes along. What counts is the picture that is really on the screen
  async function go(number) {
    const key = moving()?.key;
    const [mine, say] = [opening, teller()];
    try {
      const there = await screen.show(number);
      if (mine !== opening || !key || key !== selected || !moving() || pictureAt(film, timesOf(chosen()).from) === there) return;
      const next = momentOf(there);
      marks.reshape(key, { points: points(next), ...pictureOf(next) }, film);
      look(next);
      draw();
    } catch (problem) {
      say(problem);
    }
  }
  const step = direction => go((screen.playing() ? pictureAt(film, screen.now()) : screen.shown()) + direction);
  holdable($("#part-back"), () => step(-1));
  holdable($("#part-on"), () => step(1));
  dialog.addEventListener("keydown", event => {
    if (!film || !["ArrowLeft", "ArrowRight"].includes(event.key) || event.target.closest("textarea")) return;
    event.preventDefault();
    step(event.key === "ArrowRight" ? 1 : -1);
  });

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
      const there = timeAt(whole, event, all());
      shape = limit({ from: Math.min(anchor, there), to: Math.max(anchor, there) }, there < anchor ? "to" : "from");
      if (film) screen.show(pictureAt(film, there)).catch(teller());
      draw();
    },
    // done: false if the phone took the finger for scrolling
    end(done) {
      const times = shape;
      shape = null;
      if (moved && times && (done || times.to - times.from > 1)) {
        add(times);
      } else if (done && !moved) {
        const near = film ? TAP / whole.clientWidth * buffer.duration : 0; // One picture is too thin to hit here
        const there = mine().find(mark => anchor >= timesOf(mark).from - near && anchor <= timesOf(mark).to + near);
        if (there) select(there.key);
        else if (film) add(momentOf(pictureAt(film, anchor)));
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
      const there = timeAt(close, event, window_);
      if (moving()) {
        go(pictureAt(film, there));
        return;
      }
      side = Math.abs(there - times.from) < Math.abs(there - times.to) ? "from" : "to";
      shape = times;
    },
    move(event) {
      const there = timeAt(close, event, window_);
      if (!shape && moving()) go(pictureAt(film, there));
      if (!shape) return;
      const other = side === "from" ? shape.to : shape.from;
      const least = film ? 0.002 : SHORTEST;
      // The ends can't pass each other
      shape = limit(side === "from" ? { from: Math.min(there, other - least), to: other } : { from: other, to: Math.max(there, other + least) }, side === "from" ? "to" : "from");
      if (film) screen.show(pictureAt(film, side === "from" ? shape.from : shape.to - 0.001)).catch(teller());
      draw();
    },
    end() { if (shape) change(shape, side === "from" ? "to" : "from"); },
  });

  for (const button of dialog.querySelectorAll("[data-nudge]")) {
    button.onclick = () => {
      const times = timesOf(chosen());
      const end = button.dataset.nudge;
      const by = Number(button.dataset.by);
      if (film) {
        const number = pictureAt(film, end === "from" ? times.from : times.to - 0.001) + by;
        if (number < 0 || number >= film.starts.length) return;
        times[end] = end === "from" ? film.starts[number] : endOf(film, number);
      } else {
        times[end] += by * NUDGE;
      }
      if (times.to - times.from < (film ? 0.002 : SHORTEST)) return;
      change(times, end === "from" ? "to" : "from");
    };
  }

  // ---------- Buttons ----------

  $("#part-play").onclick = () => {
    if (playing()) silence();
    else start(isOurs() ? place() : 0).catch(teller());
  };
  function toHere() {
    const from = fromHere;
    fromHere = null;
    if (from !== null) add({ from, to: Math.max(from + SHORTEST, now()) });
  }
  $("#part-from").onclick = async () => {
    if (film) {
      const number = screen.playing() ? pictureAt(film, screen.now()) : screen.shown();
      const [mine, say] = [opening, teller()];
      try {
        const there = await screen.show(number);
        if (mine === opening) add(momentOf(there));
      } catch (problem) {
        say(problem);
      }
      return;
    }
    if (fromHere !== null) {
      toHere();
      return;
    }
    // The whole song goes on, also if only a part was sounding
    const here = now();
    fromHere = here;
    select(null);
    play(song(), here).catch(teller());
  };
  // Done with this part, so it doesn't go on repeating
  function finish() {
    if (playing()) silence();
    select(null);
  }
  $("#part-again").onclick = () => hear(timesOf(chosen()));
  dialog.querySelector("[data-delete]").onclick = () => {
    marks.remove(selected, film ?? buffer);
    finish();
  };
  dialog.querySelector("[data-ok]").onclick = finish;
  $("#part-done").onclick = () => dialog.close();
  field.oninput = () => marks.write(selected, field.value);
  dialog.onclose = () => {
    if (playing() && fromHere !== null) toHere(); // Nothing he began gets lost
    opening++;
    if (film) screen?.close();
    else if (isOurs()) pause();
    item = buffer = bars = shape = fromHere = selected = window_ = film = screen = null;
  };
  new ResizeObserver(draw).observe(whole);

  return {
    isOpen: () => dialog.open,
    close: () => dialog.close(),
    // version: { name, address } of the film he watches. Without it, it is a song
    async open(name, newItem, version = null) {
      const mine = ++opening;
      item = newItem;
      title = version ? `${name}, ${version.name}` : name;
      selected = shape = fromHere = null;
      $("#part h2").textContent = title;
      $("#part-file").textContent = item.name;
      $("#part-problem").hidden = false;
      $("#part-problem").textContent = version ? "Loading the film…" : "Loading the song…";
      $("#part-body").hidden = true;
      $("#part-screen").hidden = !version;
      $("#part-again").textContent = version ? "▶ Play around it" : "▶ Play this part";
      $("#part-hint").textContent = version
        ? "Tap about where it is, then go picture by picture with ‹ and ›. Hold one to go on. Drag to mark a longer part."
        : "Drag over the part you mean, or tap a moment. Or play the song and press \"From here\" and \"To here\".";
      dialog.setAttribute("aria-label", version ? "Mark a moment in a film" : "Mark a part of a song");
      dialog.showModal();
      try {
        const loaded = version ? await openFilm(version.address) : await openSong(song());
        if (mine !== opening) return;
        if (version) {
          film = { ...loaded, version: version.name };
          screen = makeScreen($("#part-film"), film, draw);
          buffer = film.buffer;
          screen.show(0).catch(teller());
        } else {
          buffer = loaded;
        }
        bars = loudness(buffer, film ? FINE : undefined);
        $("#part-problem").hidden = true;
        $("#part-body").hidden = false;
        select(null);
      } catch (problem) {
        if (mine === opening) $("#part-problem").textContent = `This ${version ? "film" : "song"} can't be opened: ${problem.message}`;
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
