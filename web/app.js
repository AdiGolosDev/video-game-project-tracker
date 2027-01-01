// The page itself: sections, tabs, cards, comments, ratings and the enlarged picture.
// zoom.js moves the enlarged picture, player.js plays the songs, film.js the films with sound effects.
import { makeFilm } from "/film.js";
import { makeZoom } from "/zoom.js";
import { drawWave, now, pause, play, player, seek, setLoop, setOriginal, setVolume, waveform } from "/player.js";

const $ = selector => document.querySelector(selector);
const STAGE = 300;
const REFRESH_MS = 5000;
const PATIENCE_MS = 20000; // A phone that changes networks can leave a request hanging forever
const SYNC_LATE = 15 * 60; // Seconds

const waiting = item => !["keep-working", "discard"].includes(item.rating) || item.changed_since_rating;
const marked = (item, rating) => item.rating === rating && !item.changed_since_rating;
const inDraft = item => item.folder === "draft";
const exported = item => ["exports", "review"].includes(item.folder);
// Songs and sound effects aren't moved, so only the rating decides about their tab.
const RATED_TABS = {
  "To review": s => exported(s) && (!s.rating || s.changed_since_rating),
  "Keep working": s => exported(s) && marked(s, "keep-working"),
  "Approved": s => exported(s) && marked(s, "approved"),
  "In the game": s => s.folder === "in-game",
  "Discarded": s => exported(s) && marked(s, "discard"),
  "All": () => true,
};
// Reworked things come back to "To review", so nothing waits unseen in another tab.
const SECTIONS = {
  art: {
    label: "Art", items: [], tab: "To review", used: "finished-inuse",
    tabs: {
      "To review": p => inDraft(p) && waiting(p),
      "Keep working": p => inDraft(p) && marked(p, "keep-working"),
      "Approved": p => p.folder === "finished-potential",
      "In the game": p => p.folder === "finished-inuse",
      "Discarded": p => inDraft(p) && marked(p, "discard"),
      "All": () => true,
    },
  },
  music: {
    label: "Music", items: [], tab: "To review", used: "in-game",
    tabs: RATED_TABS,
  },
  effects: {
    label: "Sound effects", items: [], tab: "To review", used: "in-game",
    tabs: RATED_TABS,
  },
};

const keyOf = item => `${item.section}/${item.folder}/${item.name}`;
const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

// Cards are kept and updated, not rebuilt, so a refresh never eats a comment.
const cards = new Map();
let section = SECTIONS[location.hash.slice(1)] ? location.hash.slice(1) : "art";
let offline = false;
let unsaved = 0;
// Requests go out one after another, so a rating never overtakes a comment.
let queue = Promise.resolve();

function showError(text) {
  $("#error").textContent = text;
  $("#error").hidden = !text;
}

// Typed comments stay on this device until the server has them, even if the page is closed.
function toLogin() {
  unsaved = 0;
  location.replace("/login" + location.hash);
  return new Error("Please log in again.");
}

function post(url, data) {
  const request = queue.then(async () => {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      signal: AbortSignal.timeout(PATIENCE_MS),
    });
    if (response.status === 401) throw toLogin();
    if (!response.ok) throw new Error((await response.json()).error);
  });
  queue = request.catch(() => {});
  return request;
}

// Loading waits in the same queue, so it never brings back an older comment.
function load() {
  const loading = queue.then(async () => {
    try {
      const response = await fetch("/api/all", { signal: AbortSignal.timeout(PATIENCE_MS) });
      if (response.status === 401) throw toLogin();
      if (!response.ok) throw new Error(response.statusText);
      const all = await response.json();
      for (const [name, part] of Object.entries(SECTIONS)) {
        part.items = all.lists[name].map(item => ({ ...item, section: name }));
      }
      drawStatus(all);
    } catch {
      offline = true;
      showError("Can't reach the tracker. Trying again…");
      return;
    }
    if (offline) showError("");
    offline = false;
    draw();
    if (large.open) drawLarge();
  });
  queue = loading.catch(console.error);
  return queue;
}

function ago(seconds) {
  if (seconds < 90) return "just now";
  if (seconds < 5400) return `${Math.round(seconds / 60)} minutes ago`;
  if (seconds < 129600) return `${Math.round(seconds / 3600)} hours ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

function drawStatus({ project, last_sync, sync_problem, low_space }) {
  document.title = $("#project").textContent = project;
  const age = Date.now() / 1000 - last_sync;
  const parts = [last_sync ? `Files from the game's computer: ${ago(age)}${age > SYNC_LATE ? " (it may be asleep)" : ""}` : "No files were sent yet"];
  if (sync_problem) parts.push(`The last sync stopped: ${sync_problem}`);
  if (low_space !== null) parts.push(`Only ${low_space} GB free on the server`);
  $("#status").textContent = parts.join(" · ");
  $("#status").classList.toggle("warning", Boolean(sync_problem) || low_space !== null);
}

async function keepFresh() {
  await load();
  setTimeout(keepFresh, REFRESH_MS);
}

// ---------- Sections, tabs and the list ----------

function pressable(parent, label, onclick) {
  const button = document.createElement("button");
  const count = document.createElement("span");
  count.className = "count";
  button.append(label, count);
  button.onclick = onclick;
  parent.append(button);
  return (pressed, number) => {
    button.setAttribute("aria-pressed", pressed);
    count.textContent = number;
  };
}

function openTab(name) {
  SECTIONS[section].tab = name;
  scrollTo(0, 0);
  draw();
}

function openSection(name) {
  section = name;
  history.replaceState(null, "", `#${name}`); // A reload opens the same section
  drawTabs();
  scrollTo(0, 0);
  draw();
}

const sectionButtons = Object.entries(SECTIONS).map(([name, part]) => [name, pressable($("#sections"), part.label, () => openSection(name))]);
let tabButtons = [];
function drawTabs() {
  $("#tabs").replaceChildren();
  tabButtons = Object.keys(SECTIONS[section].tabs).map(name => [name, pressable($("#tabs"), name, () => openTab(name))]);
}

function visible(item) {
  const words = $("#search").value.trim().toLowerCase();
  const part = SECTIONS[section];
  return part.tabs[part.tab](item) && `${item.name} ${item.comment}`.toLowerCase().includes(words);
}

function draw() {
  const { items, tabs, tab } = SECTIONS[section];
  for (const [name, update] of sectionButtons) update(name === section, SECTIONS[name].items.filter(SECTIONS[name].tabs["To review"]).length || "");
  for (const [name, update] of tabButtons) update(name === tab, items.filter(tabs[name]).length);

  const list = $("#list");
  list.className = section;
  const box = document.activeElement.matches("#list textarea") ? document.activeElement : null;
  const typing = box?.closest(".card");
  const selection = box && [box.selectionStart, box.selectionEnd];
  // The card the user looks at stays where it is on the screen. At the very
  // top nothing is held in place, so new things are seen right away.
  const top = $("header").offsetHeight;
  const anchor = typing ?? (scrollY > 0 ? [...list.children].find(card => card.getBoundingClientRect().bottom > top) : null);
  const anchorTop = anchor?.getBoundingClientRect().top;

  const existing = new Set(Object.values(SECTIONS).flatMap(part => part.items.map(keyOf)));
  for (const key of cards.keys()) if (!existing.has(key)) cards.delete(key);
  const wanted = [];
  for (const item of items) {
    const key = keyOf(item);
    // A card doesn't leave the tab while the user is typing in it.
    const inUse = typing && cards.get(key)?.element === typing;
    if (!visible(item) && !inUse) continue;
    if (!cards.has(key)) cards.set(key, makeCard(section));
    cards.get(key).update(item);
    wanted.push(cards.get(key).element);
  }
  const keep = new Set(wanted);
  for (const card of [...list.children]) if (!keep.has(card)) card.remove();
  wanted.forEach((card, index) => {
    if (list.children[index] !== card) list.insertBefore(card, list.children[index] ?? null);
  });
  $("#empty").hidden = wanted.length > 0;
  $("#empty").textContent = $("#search").value.trim() ? "Nothing here matches your search." : "Nothing here.";

  // Moving a card in the page takes the cursor out of its text box.
  if (box?.isConnected && document.activeElement !== box) {
    box.focus({ preventScroll: true });
    box.setSelectionRange(...selection);
  }
  if (anchor?.isConnected) scrollBy(0, anchor.getBoundingClientRect().top - anchorTop);
}

// ---------- One card ----------

// Shows a picture in a card. show(item) is called on every refresh, seen() tells which state of the piece is visible.
function makePicture(stage, setDetail) {
  let source; // undefined until the first update
  let shownState = null;
  const show = item => {
    const newSource = item.preview;
    // Only another file of the piece changed, for example the .aseprite
    if (newSource === source && shownState) shownState = item.state;
    if (newSource === source) return;
    source = newSource;
    if (!source) {
      setDetail("");
      shownState = item.state;
      stage.textContent = "No preview: needs a PNG or GIF";
      return;
    }
    // The old picture stays until the new one is ready, so nothing flickers.
    const image = new Image();
    image.alt = item.name;
    image.title = "Click to enlarge";
    image.onload = () => {
      if (newSource !== source) return;
      shownState = item.state;
      // Whole-number zoom keeps all pixels the same size. Big images shrink.
      const room = Math.min(stage.clientWidth / image.naturalWidth || 1, STAGE / image.naturalHeight);
      const zoom = room > 1 ? Math.floor(room) : room;
      image.width = image.naturalWidth * zoom;
      image.height = image.naturalHeight * zoom;
      image.classList.toggle("crisp", zoom >= 1);
      setDetail(`${image.naturalWidth}x${image.naturalHeight}`);
      stage.replaceChildren(image);
    };
    image.onerror = () => { if (newSource === source) stage.textContent = "This image can't be opened"; };
    image.onclick = () => enlarge(item);
    image.src = source;
  };
  return { show, seen: () => shownState };
}

// Shows play button and waveform. A click in the waveform plays from there.
function makeSong(stage, setDetail) {
  let item = null;
  let source;
  let wave;
  let shape = null;
  const button = document.createElement("button");
  const canvas = document.createElement("canvas");
  button.className = "round";
  canvas.className = "wave";
  canvas.title = "Click to play from here";
  stage.classList.add("song");
  stage.append(button, canvas);

  const song = () => ({ key: keyOf(item), source, small: item.small, state: item.state, name: item.name });
  const start = from => play(song(), from).catch(problem => showError(`Can't play ${item.name}: ${problem.message}`));
  const isCurrent = () => player.key === keyOf(item);
  button.onclick = () => { if (isCurrent() && player.playing) pause(); else start(); };
  canvas.onclick = event => { if (shape) start(Math.min(event.offsetX / canvas.clientWidth, 0.9999) * shape.duration); };

  function redraw() {
    const playing = isCurrent() && player.playing;
    button.textContent = playing ? "❚❚" : "▶";
    button.setAttribute("aria-label", `${playing ? "Pause" : "Play"} ${item.name}`);
    stage.closest(".card").classList.toggle("playing", playing);
    if (shape && canvas.clientWidth) drawWave(canvas, shape, isCurrent() ? now() / player.duration : 0);
  }
  new ResizeObserver(() => { if (item) redraw(); }).observe(canvas);

  const show = newItem => {
    item = newItem;
    source = item.preview;
    if (item.wave === wave) return;
    const wanted = wave = item.wave;
    shape = null;
    if (!wanted) {
      setDetail("no waveform");
      return;
    }
    waveform(wanted).then(result => {
      if (wanted !== wave) return;
      shape = result;
      setDetail(`${result.duration.toFixed(1)} s`);
      redraw();
    }, () => { if (wanted === wave) wave = undefined; }); // The next refresh tries again
  };
  // While an older version still sounds, a rating is about that one.
  return { show, redraw, seen: () => isCurrent() ? player.state : item.state };
}

// Returns the card and update(item), which shows the newest state of its piece or song.
function makeCard(kind) {
  const card = $("#card").content.cloneNode(true).firstElementChild;
  const find = selector => card.querySelector(selector);
  const { used } = SECTIONS[kind];
  let item = null;
  let detail = "";
  const showInfo = () => { find(".info").textContent = [detail, item.files.join(", ")].filter(Boolean).join(" · "); };
  const setDetail = text => { detail = text; showInfo(); };
  const song = kind === "music" ? makeSong(find(".stage"), setDetail) : null;
  const film = kind === "effects" ? makeFilm(find(".stage"), {
    onversion: version => { find("[data-rating=approved]").textContent = `Approve ${version}`; },
    onplay: () => { if (player.playing) pause(); }, // Never a song and a film at once
    onerror: showError,
  }) : null;
  const { show, seen } = song ?? film ?? makePicture(find(".stage"), setDetail);

  const box = find("textarea");
  const saved = find(".saved");
  let timer = null;
  let edited = false; // The box holds text that isn't saved yet.
  const draftKey = () => `draft/${kind}/${item.name}`;
  const saveComment = async () => {
    if (timer === null) return;
    clearTimeout(timer);
    timer = null;
    const comment = box.value;
    try {
      await post("/api/comment", { area: kind, name: item.name, comment });
      item.comment = comment;
      edited = box.value !== comment;
      if (!edited) localStorage.removeItem(draftKey());
      saved.textContent = "Saved";
      showError("");
    } catch (problem) {
      saved.textContent = "Not saved";
      showError(`Comment not saved: ${problem.message}`);
    } finally {
      unsaved--;
    }
  };
  const saveSoon = wait => {
    edited = true;
    if (timer === null) unsaved++;
    clearTimeout(timer);
    timer = setTimeout(saveComment, wait);
    saved.textContent = "Saving…";
  };
  box.oninput = () => {
    localStorage.setItem(draftKey(), JSON.stringify({ text: box.value, before: item.comment }));
    saveSoon(500);
  };
  // Text that never reached the server, for example because the phone lost its connection.
  function restoreDraft() {
    const draft = JSON.parse(localStorage.getItem(draftKey()));
    if (!draft) return;
    if (draft.text === item.comment) return localStorage.removeItem(draftKey());
    // Another device may have saved a comment meanwhile. Then both stay.
    box.value = draft.before === item.comment ? draft.text : `${item.comment}\n${draft.text}`;
    saveSoon(500);
  }
  box.onblur = saveComment;

  for (const button of card.querySelectorAll("[data-rating]")) {
    button.onclick = async () => {
      saveComment();
      try {
        const state = seen();
        if (!state) throw new Error("it is still loading. Look at it first.");
        await post("/api/rate", { area: kind, folder: item.folder, name: item.name, rating: button.dataset.rating, state, version: film?.version() });
        showError("");
        await load();
      } catch (problem) {
        showError(`Not rated: ${problem.message}`);
      }
    };
  }

  function update(newItem) {
    const first = item === null;
    item = newItem;
    find("h2").textContent = item.name;
    find(".updated").hidden = !item.changed_since_rating;
    find(".moving").hidden = !item.moving;
    find(".moving").textContent = item.moving ?? "";
    show(item);
    showInfo();
    // Never replace text the user is writing or that failed to save.
    if (!edited && box.value !== item.comment) box.value = item.comment;
    if (first) restoreDraft();
    else if (edited && timer === null && saved.textContent === "Not saved") saveSoon(0);
    for (const button of card.querySelectorAll("[data-rating]")) {
      button.setAttribute("aria-pressed", button.dataset.rating === item.rating);
    }
    find(".ratings").hidden = item.folder === used;
    find(".in-game").hidden = item.folder !== used;
    song?.redraw();
  }
  return { element: card, update, redraw: song?.redraw };
}

// ---------- The enlarged picture ----------

const large = $("#large");
// The enlarged piece, its place in the tab, and the image it should show.
let largeKey = null;
let largeIndex = 0;
let largeSource = null;
let shownKey = null;
const zoom = makeZoom($("#picture"), value => {
  $("#zoom-level").textContent = value === null ? "" : value >= 1 ? `${value}x` : `${Math.round(value * 100)}%`;
});

// The images to switch between. The open one stays, even if it left the tab.
function largePieces() {
  return SECTIONS.art.items.filter(piece => piece.preview && (visible(piece) || keyOf(piece) === largeKey));
}

function enlarge(piece) {
  largeKey = keyOf(piece);
  large.showModal();
  drawLarge();
}

function step(direction) {
  const choices = largePieces();
  if (!choices.length) return;
  const index = choices.findIndex(piece => keyOf(piece) === largeKey);
  const from = index < 0 ? largeIndex : index;
  largeKey = keyOf(choices[(from + direction + choices.length) % choices.length]);
  drawLarge();
}

function drawLarge() {
  const choices = largePieces();
  const index = choices.findIndex(piece => keyOf(piece) === largeKey);
  if (index < 0) return; // Its file is gone: leave the last picture up.
  largeIndex = index;
  const piece = choices[index];
  $("#caption").textContent = `${piece.name} · ${index + 1} / ${choices.length}`;
  for (const button of large.querySelectorAll(".side")) button.hidden = choices.length < 2;

  const source = piece.preview;
  if (source === largeSource) return;
  largeSource = source;
  const key = largeKey;
  const image = new Image();
  image.alt = piece.name;
  image.onload = () => {
    if (source !== largeSource) return;
    zoom.show(image, key === shownKey);
    shownKey = key;
  };
  image.onerror = () => { if (source === largeSource) zoom.clear("This image can't be opened"); };
  image.src = source;
}

const ZOOMS = { in: () => zoom.step(1), out: () => zoom.step(-1), fit: zoom.fit, one: zoom.one };
for (const button of large.querySelectorAll("[data-zoom]")) button.onclick = ZOOMS[button.dataset.zoom];
$("#previous").onclick = () => step(-1);
$("#next").onclick = () => step(1);
$("#close").onclick = () => large.close();
// A click next to the picture closes it. Dragging the picture never does.
$("#picture").onclick = event => { if (event.target === $("#picture")) large.close(); };
large.onclose = () => {
  largeKey = largeSource = shownKey = null;
  zoom.clear();
};

// ---------- The player at the bottom ----------

function drawBar() {
  $("#bar").hidden = !player.key;
  if (!player.key) return;
  $("#bar-play").textContent = player.playing ? "❚❚" : "▶";
  $("#bar-name").textContent = player.name;
  $("#bar-time").textContent = `${clock(now())} / ${clock(player.duration)}`;
  $("#bar-seek").value = now() / player.duration;
}

let ticking = false;
function tick() {
  drawBar();
  cards.get(player.key)?.redraw();
  ticking = player.playing;
  if (ticking) requestAnimationFrame(tick);
}
player.onchange = () => {
  for (const card of cards.values()) card.redraw?.();
  drawBar();
  if (!ticking) tick();
};
const togglePlay = () => {
  if (player.playing) pause();
  else play(player).catch(problem => showError(`Can't play ${player.name}: ${problem.message}`));
};
$("#bar-play").onclick = togglePlay;
$("#bar-seek").oninput = event => seek(event.target.valueAsNumber);
$("#bar-loop").checked = player.loop;
$("#bar-loop").onchange = event => setLoop(event.target.checked);
$("#bar-original").checked = player.original;
$("#bar-original").onchange = event => setOriginal(event.target.checked)?.catch(problem => showError(`Can't play ${player.name}: ${problem.message}`));
$("#bar-volume").value = player.volume;
$("#bar-volume").oninput = event => setVolume(event.target.valueAsNumber);

// ---------- Keys ----------

addEventListener("keydown", event => {
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (large.open) {
    const action = {
      ArrowLeft: () => step(-1), ArrowRight: () => step(1),
      "+": ZOOMS.in, "=": ZOOMS.in, "-": ZOOMS.out, 0: zoom.fit, 1: zoom.one,
    }[event.key];
    if (action) { event.preventDefault(); action(); }
  } else if (event.key === " " && player.key && !event.target.closest("button, input, textarea")) {
    event.preventDefault();
    togglePlay();
  }
});

$("#search").oninput = draw;
// Warn before closing the page while a comment is still being saved.
addEventListener("beforeunload", event => { if (unsaved) event.preventDefault(); });
// Browsers slow down timers of hidden tabs, so catch up when the user returns.
addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
drawTabs();
keepFresh();
