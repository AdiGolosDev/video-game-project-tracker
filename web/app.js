// The page itself: loading, requests, errors, the undo bar, and the review page with its sections, tabs,
// cards, comments, ratings and the enlarged picture.
// zoom.js moves the enlarged picture, player.js plays the songs, film.js the films with sound effects,
// dialogs.js holds the dialogs of a card, notes.js draws the tasks and ideas pages, home.js draws Home,
// Project and Timeline.
import {
  count, cutSign, day, fillAgent, fitThumb, isWide, roundName, showBelongs, showHistory, showRename, showSplit, sideways,
  VERDICTS, wideZoom,
} from "/dialogs.js";
import { makeFilm } from "/film.js";
import { countMarks, showCheck } from "/check.js";
import { makeLarge } from "/large.js";
import { makeMarks } from "/marks.js";
import { makePart } from "/part.js";
import { makeNotes } from "/notes.js";
import { makeHome } from "/home.js";
import { onOutbox, sendNotes, waitingNotes } from "/outbox.js";
import { drawWave, now, pause, play, player, seek, setLoop, setOriginal, setVolume, waveform } from "/player.js";

const $ = selector => document.querySelector(selector);
const STAGE = 300;
const SWIPE = 50; // This far to the side counts as a swipe
const SWIPE_EDGE = 24;
const REFRESH_MS = 5000;
const PATIENCE_MS = 20000; // A phone that changes networks can leave a request hanging forever
const SYNC_LATE = 15 * 60; // Seconds
const DRAFT_MS = 500;
const UNDO_MS = 10000;
const MESSAGE_MS = 3000;
const PHOTO_PATIENCE_MS = 60000;
const NEWER = "A newer version just arrived. Look at it, then decide.";
const PAGES = ["home", "project", "timeline", "tasks", "ideas"]; // Besides the review page
const UNDER_HOME = ["project", "timeline"]; // Pages that are reached from Home

const used = item => ["finished-inuse", "in-game"].includes(item.folder);
// The round that still can be worked on
const working = topic => topic.rounds.find(round => round.state === "open" && round.pieces.some(item => !used(item)));
// Each tab picks the round of a topic it shows. None: the topic isn't in that tab.
// Reworked things come back to "To review", so nothing waits unseen in another tab.
const TABS = {
  "To review": topic => topic.rounds.find(round => round.status === "review"),
  "Open marks": topic => marksOf(topic).length ? topic.rounds[0] : undefined,
  "Keep working": topic => {
    const round = working(topic);
    const wanted = round && (round.status === "keep-working"
      || round.pieces.some(item => !used(item) && item.rating === "keep-working" && !item.needs));
    return wanted ? round : undefined;
  },
  "Approved": topic => topic.rounds.find(round => round.status === "approved"),
  "In the game": topic => topic.rounds.find(round => round.pieces.some(used)),
  "Discarded": topic => {
    const round = working(topic);
    const kept = topic.rounds.some(other => other.status === "approved" || other.pieces.some(used));
    return round?.status === "discard" && !kept ? round : undefined;
  },
  "All": topic => topic.rounds[0],
};
let openMarks = []; // Of every topic, whatever its verdict is
const marksOf = topic => openMarks.filter(mark => mark.topic === topic.id);
const SECTIONS = {
  art: { label: "Art", topics: [], tab: "To review" },
  music: { label: "Music", topics: [], tab: "To review" },
  effects: { label: "Sound effects", topics: [], tab: "To review" },
};

const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

// Cards are kept and updated, not rebuilt, so a refresh never eats a comment.
const cards = new Map(); // topic id -> card
const looking = new Map(); // topic id -> the round chosen in its card, until the tab changes
const rounds = new Map(); // round id -> round
let section = SECTIONS[location.hash.slice(1)] ? location.hash.slice(1) : "art";
let page = "home"; // or "review", or one of PAGES
let offline = false;
let leaving = false;
// Requests go out one after another, so a rating never overtakes a comment.
let queue = Promise.resolve();

function showError(text) {
  $("#error").textContent = text;
  $("#error").hidden = !text;
}
$("#error").onclick = () => showError("");

// ---------- Requests ----------

// Typed comments stay on this device until the server has them, even if the page is closed.
function toLogin() {
  leaving = true;
  location.replace("/login" + location.hash);
  return new Error("Please log in again.");
}

function queued(task) {
  const result = queue.then(task);
  queue = result.catch(() => {});
  return result;
}

async function request(url, options, patience = PATIENCE_MS) {
  const response = await fetch(url, { ...options, signal: AbortSignal.timeout(patience) });
  if (response.status === 401) throw toLogin();
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.error ?? response.statusText);
  return response.json();
}

const get = url => queued(() => request(url));
const post = (url, data, patience) => queued(() => request(url, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
}, patience));
const upload = photo => queued(() => request("/api/photo", {
  method: "POST",
  headers: { "Content-Type": "image/jpeg" },
  body: photo,
}, PHOTO_PATIENCE_MS));

// Sorting by hand. Typed text goes first, because rounds can be joined.
async function act(url, data) {
  flushDrafts();
  await post(url, data);
  showError("");
  await load();
}

// Loading waits in the same queue, so it never brings back an older comment.
let adopted = false;
function load() {
  return queued(async () => {
    try {
      const all = await request("/api/all");
      rounds.clear();
      for (const [area, part] of Object.entries(SECTIONS)) {
        part.topics = all.lists[area];
        for (const topic of part.topics) {
          for (const round of topic.rounds) {
            rounds.set(round.id, round);
            for (const item of round.pieces) item.key = `${area}/${item.folder}/${item.name}`;
          }
        }
      }
      serverDrafts = all.drafts;
      marks.set(all.marks);
      openMarks = all.open_marks;
      notes.set(all);
      home.set(all);
      drawStatus(all);
    } catch {
      offline = true;
      showError("Can't reach the tracker. Trying again…");
      return;
    }
    if (offline) showError("");
    offline = false;
    if (!adopted) {
      adoptStored();
      marks.adopt();
    }
    adopted = true;
    for (const entry of drafts.values()) if (entry.failed && rounds.has(entry.number)) sendDraft(entry);
    draw();
    large.draw();
    part.draw();
    if (check?.isOpen()) check.update(openMarks);
    sendWaiting();
  }).catch(console.error);
}

// Sends the notes that still wait on this device, and loads again if one arrived
async function sendWaiting() {
  const before = waitingNotes().map(note => note.key);
  if (!before.length) return;
  try {
    await sendNotes();
    const left = new Set(waitingNotes().map(note => note.key));
    if (before.some(key => !left.has(key))) load();
  } catch (problem) {
    console.error(problem);
  }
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

// ---------- Typed text ----------

// A draft is "unsent" while it is in this map. Until then it is also kept in localStorage.
const drafts = new Map(); // key -> { number, name, text, base, timer, failed }
let serverDrafts = {}; // round id -> { file name or "": text }

const draftKey = (number, name) => `draft/${number}/${name}`;
const serverDraft = (number, name) => serverDrafts[number]?.[name] ?? "";

function setServerDraft(number, name, text) {
  if (text.trim()) (serverDrafts[number] ??= {})[name] = text;
  else delete serverDrafts[number]?.[name];
}

function store({ number, name, text, base }) {
  localStorage.setItem(draftKey(number, name), JSON.stringify({ text, base }));
}

function forget(key) {
  clearTimeout(drafts.get(key)?.timer);
  drafts.delete(key);
  localStorage.removeItem(key);
}

function keepDraft(entry) {
  drafts.set(draftKey(entry.number, entry.name), entry);
  store(entry);
  clearTimeout(entry.timer);
  entry.timer = setTimeout(sendDraft, DRAFT_MS, entry);
}

async function sendDraft(entry) {
  clearTimeout(entry.timer);
  entry.timer = null;
  entry.failed = false;
  const { number, name, text } = entry;
  const key = draftKey(number, name);
  try {
    await post("/api/draft", { number, name, text });
    setServerDraft(number, name, text);
    // It may have been said meanwhile, or typed on
    if (drafts.get(key) === entry) {
      entry.base = text;
      if (entry.text === text) forget(key);
      else store(entry);
    }
  } catch {
    entry.failed = true; // The next refresh tries again
  }
  for (const card of cards.values()) card.drawSaved();
}

function flushDrafts() {
  for (const entry of drafts.values()) if (rounds.has(entry.number)) sendDraft(entry);
}

// Text that never reached the server, for example because the phone lost its connection.
function adoptStored() {
  for (const stored of Object.keys(localStorage)) {
    const [, place, rest] = stored.match(/^draft\/(\d+|art|music|effects)\/(.*)$/s) ?? [];
    if (!place) continue;
    const { text, base, before } = JSON.parse(localStorage.getItem(stored));
    let number = Number(place);
    let name = rest;
    // Older pages kept a comment per file, not per round
    const old = Number.isNaN(number);
    if (old) {
      const round = SECTIONS[place].topics.flatMap(topic => topic.rounds).find(other => other.pieces.some(item => item.name === rest));
      if (!round) continue;
      number = round.id;
      if (round.pieces.length === 1) name = "";
    }
    if (!rounds.has(number)) continue;
    const server = serverDraft(number, name);
    localStorage.removeItem(stored);
    if (text === server || old && text === before) continue;
    // Another device may have saved something meanwhile. Then both stay.
    const merged = !old && base === server ? text : [server, text].filter(Boolean).join("\n");
    const entry = { number, name, text: merged, base: server };
    drafts.set(draftKey(number, name), entry);
    store(entry);
    sendDraft(entry);
  }
}

// Spots on the pictures. They are kept like typed text
const marks = makeMarks({
  post, showError,
  pieceOf: (area, name) => SECTIONS[area].topics.flatMap(topic => topic.rounds).flatMap(round => round.pieces).find(item => item.name === name),
  changed: () => {
    for (const card of cards.values()) card.drawMarks();
    large.draw();
    part.draw();
  },
});

// ---------- The undo bar ----------

let undoTimer = null;
function showBar(text, time, ...buttons) {
  const label = document.createElement("span");
  label.textContent = text;
  $("#undo").replaceChildren(label, ...buttons);
  $("#undo").hidden = false;
  clearTimeout(undoTimer);
  undoTimer = setTimeout(() => { $("#undo").hidden = true; }, time);
}

const showMessage = text => showBar(text, MESSAGE_MS);

// url: "/api/undo" for a verdict or comment, "/api/note/undo" for a note
function showUndo(text, id, url = "/api/undo") {
  const button = document.createElement("button");
  button.textContent = "Undo";
  button.onclick = async () => {
    button.disabled = true;
    clearTimeout(undoTimer);
    try {
      flushDrafts(); // The server puts the comment back in front of what is typed now
      await post(url, { number: id });
      showError("");
      await load();
    } catch (problem) {
      showError(`Not undone: ${problem.message}`);
    }
    if (button.isConnected) $("#undo").hidden = true; // Not a newer bar
  };
  showBar(text, UNDO_MS, button);
}

// ---------- The pages ----------

const notes = makeNotes({ get, post, upload, load, sendWaiting, showError, showUndo, showMessage, topicName, placeOf, showTopic, showReview, showMarks });

const home = makeHome({ get, notes, showError, showMessage, showReview, showMarks, openPage });

const inReview = part => part.topics.filter(TABS["To review"]).length;
const toReview = () => Object.values(SECTIONS).reduce((sum, part) => sum + inReview(part), 0);

// The navigation and, if one of them is open, a page other than the review page
function drawNotes() {
  const waiting = toReview();
  const badges = { review: waiting, tasks: notes.waiting().length };
  const marked = UNDER_HOME.includes(page) ? "home" : page;
  for (const [name, update] of pageButtons) update(name === marked, badges[name] || "");
  const unsent = waitingNotes().length > 0;
  $("#plus").classList.toggle("waiting", unsent);
  $("#plus").setAttribute("aria-label", unsent ? "Add. Some notes are not sent yet." : "Add");
  notes.draw(page, waiting);
  home.draw(page, waiting);
}

// Shows what the address says
function showPage() {
  const name = location.hash.slice(1);
  page = PAGES.includes(name) ? name : SECTIONS[name] ? "review" : "home";
  for (const part of ["#sections", "#tabs", "#search", "#page-review"]) $(part).hidden = page !== "review";
  for (const other of PAGES) $(`#page-${other}`).hidden = page !== other;
  if (page !== "review") {
    // A hidden film would go on sounding. Music has the player bar, so it keeps playing.
    for (const video of $("#list").querySelectorAll("video")) video.pause();
    large.close();
    part.close();
    $("#sheet").close();
  }
  if (SECTIONS[name] && name !== section) {
    section = name;
    drawTabs();
    startAfresh();
  } else {
    draw();
  }
  home.open();
}

// A new entry in the browser history, so Back returns to the page before
function openPage(hash) {
  if ((location.hash || "#home") !== `#${hash}`) history.pushState(null, "", `#${hash}`);
  turnPage();
}

// Another page starts at the top
function turnPage() {
  showPage();
  scrollTo(0, 0);
}

// To the first section that has something to review
function showReview() {
  const name = Object.keys(SECTIONS).find(other => inReview(SECTIONS[other])) ?? section;
  SECTIONS[name].tab = "To review";
  openPage(name);
  drawTabs();
  startAfresh();
}

function showMarks() {
  const name = openMarks.find(mark => mark.answer)?.area ?? "art";
  SECTIONS[name].tab = "Open marks";
  $("#search").value = "";
  openPage(name);
  drawTabs();
  startAfresh();
}

const areaOf = id => Object.keys(SECTIONS).find(name => SECTIONS[name].topics.some(topic => topic.id === id));

// Where a round is, as { topic, text }. Undefined if its files are gone
function placeOf(id) {
  for (const topic of Object.values(SECTIONS).flatMap(section => section.topics)) {
    const round = topic.rounds.find(other => other.id === id);
    if (round) return { topic: topic.id, text: `${topic.name}, round ${round.number}` };
  }
}

function topicName(id) {
  return SECTIONS[areaOf(id)]?.topics.find(topic => topic.id === id).name;
}

function showTopic(id) {
  const name = areaOf(id);
  if (!name) return;
  SECTIONS[name].tab = "All";
  $("#search").value = "";
  openPage(name);
  drawTabs();
  startAfresh();
  const card = cards.get(id)?.element;
  // Below what stays at the top: the header, or on a phone only the sections
  if (card) scrollBy(0, card.getBoundingClientRect().top - ($("header").offsetHeight || $("#sections").offsetHeight) - 12);
}

// ---------- Sections, tabs and the list ----------

function pressable(parent, label, onclick) {
  const button = document.createElement("button");
  const number = document.createElement("span");
  number.className = "count";
  button.append(label, number);
  button.onclick = onclick;
  parent.append(button);
  return (pressed, value) => {
    button.setAttribute("aria-pressed", pressed);
    number.textContent = value;
  };
}

// Another tab shows its own rounds again
function startAfresh() {
  looking.clear();
  for (const card of cards.values()) card.release();
  scrollTo(0, 0);
  draw();
}

function openTab(name) {
  SECTIONS[section].tab = name;
  startAfresh();
  $("#tabs [aria-pressed=true]").scrollIntoView({ block: "nearest", inline: "center" }); // On a phone the row is wider than the screen
}

function openSection(name) {
  section = name;
  history.replaceState(null, "", `#${name}`); // A reload opens the same section
  drawTabs();
  startAfresh();
}

const pageButtons = Object.entries({ home: "Home", review: "Review", tasks: "Tasks", ideas: "Ideas" })
  .map(([name, label]) => [name, pressable($("#pages"), label, () => openPage(name === "review" ? section : name))]);
$("#pages").append($("#plus"));
$("#plus").onclick = () => notes.openAdd();
const sectionButtons = Object.entries(SECTIONS).map(([name, part]) => [name, pressable($("#sections"), part.label, () => openSection(name))]);
let tabButtons = [];
function drawTabs() {
  $("#tabs").replaceChildren();
  tabButtons = Object.keys(TABS).filter(name => name !== "Open marks" || section !== "effects").map(name => [name, pressable($("#tabs"), name, () => openTab(name))]);
}

function matches(topic, words) {
  if (!words) return true;
  const texts = topic.rounds.flatMap(round => [...round.pieces.flatMap(item => [item.name, ...item.files]), round.last?.comment ?? ""]);
  return [topic.name, ...texts].join("\n").toLowerCase().includes(words);
}

function draw() {
  drawNotes();
  if (page !== "review") return; // Hidden cards can't measure anything
  const { topics, tab } = SECTIONS[section];
  const size = (list, name) => list.filter(TABS[name]).length;
  for (const [name, update] of sectionButtons) update(name === section, inReview(SECTIONS[name]) || "");
  for (const [name, update] of tabButtons) update(name === tab, size(topics, name));

  const list = $("#list");
  list.className = section;
  const focus = list.contains(document.activeElement) ? document.activeElement : null;
  const typing = focus?.matches("textarea") ? focus.closest(".card") : null;
  const selection = typing && [focus.selectionStart, focus.selectionEnd];
  // The card the user looks at stays where it is on the screen. At the very
  // top nothing is held in place, so new things are seen right away.
  const top = $("header").offsetHeight || $("#sections").offsetHeight; // On a phone only the sections stay
  const anchor = typing ?? (scrollY > 0 ? [...list.children].find(card => card.getBoundingClientRect().bottom > top) : null);
  const anchorTop = anchor?.getBoundingClientRect().top;

  const existing = new Set(Object.values(SECTIONS).flatMap(part => part.topics.map(topic => topic.id)));
  for (const id of cards.keys()) if (!existing.has(id)) cards.delete(id);
  const words = $("#search").value.trim().toLowerCase();
  const wanted = [];
  for (const topic of topics) {
    let card = cards.get(topic.id);
    const picked = TABS[tab](topic);
    // A card doesn't leave the tab while the user is typing in it.
    const inUse = typing && card?.element === typing;
    if (!inUse && !(picked && matches(topic, words))) continue;
    if (!card) cards.set(topic.id, card = makeCard(topic.area));
    card.update(topic, picked);
    wanted.push(card.element);
  }
  const keep = new Set(wanted);
  for (const card of [...list.children]) if (!keep.has(card)) card.remove();
  wanted.forEach((card, index) => {
    if (list.children[index] !== card) list.insertBefore(card, list.children[index] ?? null);
  });
  $("#empty").hidden = wanted.length > 0;
  $("#empty").textContent = words ? "Nothing here matches your search." : "Nothing here.";

  // Moving a card in the page takes the cursor out of it.
  if (focus?.isConnected && document.activeElement !== focus) {
    focus.focus({ preventScroll: true });
    if (selection) focus.setSelectionRange(...selection);
  }
  if (anchor?.isConnected) scrollBy(0, anchor.getBoundingClientRect().top - anchorTop);
}

// ---------- One card ----------

// A file without a picture: its name without the folder, and its type below
function labelFile(button, { name, files }) {
  if (!button.querySelector(".label")) {
    button.replaceChildren(document.createElement("span"), document.createElement("span"));
    button.firstChild.className = "label";
    button.lastChild.className = "type";
  }
  button.firstChild.textContent = name.slice(name.lastIndexOf("/") + 1);
  const types = files.filter(file => file.includes(".")).map(file => file.slice(file.lastIndexOf(".") + 1).toUpperCase());
  button.lastChild.textContent = [...new Set(types)].join(", ");
}

// Shows a picture in a card. show(item) is called on every refresh, seen() tells which state of the file is visible.
function makePicture(stage, setDetail) {
  let source; // undefined until the first update
  let drawn; // What the stage really shows
  let shownState = null;
  let item = null;
  const show = newItem => {
    item = newItem;
    const newSource = item.preview;
    if (newSource === source) {
      // Only another file of the item changed, for example the .aseprite
      if (drawn === source) shownState = item.state;
      return;
    }
    source = newSource;
    if (!source) {
      setDetail("");
      drawn = source;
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
      // Loaded while another page is open: there is no room to measure, so the next refresh does it again
      if (!stage.clientWidth) {
        source = undefined;
        return;
      }
      drawn = source;
      shownState = item.state;
      // Whole-number zoom keeps all pixels the same size. Big images shrink, very wide ones scroll sideways.
      const wide = isWide(image);
      const room = wide ? wideZoom(image.naturalHeight, STAGE)
        : Math.min(stage.clientWidth / image.naturalWidth || 1, STAGE / image.naturalHeight);
      const zoom = room > 1 ? Math.floor(room) : room;
      image.width = image.naturalWidth * zoom;
      image.height = image.naturalHeight * zoom;
      image.classList.toggle("crisp", zoom >= 1);
      setDetail(`${image.naturalWidth}x${image.naturalHeight}`);
      stage.replaceChildren(wide ? sideways(image) : image);
    };
    image.onerror = () => {
      if (newSource !== source) return;
      drawn = null;
      shownState = null;
      setDetail("");
      stage.textContent = "This image can't be opened";
    };
    const { key } = item; // The old picture stays up while another file loads
    image.onclick = () => large.open(key);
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

  const song = () => ({ key: item.key, source, small: item.small, state: item.state, name: item.name });
  const start = from => play(song(), from).catch(problem => showError(`Can't play ${item.name}: ${problem.message}`));
  const isCurrent = () => player.key === item.key;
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
    // Another song of the round: nothing of the one before stays
    if (item && item.key !== newItem.key) {
      wave = undefined;
      shape = null;
      canvas.width = canvas.width;
      setDetail("");
    }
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

// Calls back with 1 or -1 after a swipe to the left or right. Wide pictures scroll sideways themselves, and at the edge
// of the screen a swipe belongs to the phone.
function onSwipe(stage, callback) {
  let from = null;
  stage.addEventListener("touchstart", event => {
    const [touch] = event.touches;
    const free = event.touches.length === 1 && !event.target.closest(".sideways") && (visualViewport?.scale ?? 1) < 1.01
      && touch.clientX > SWIPE_EDGE && touch.clientX < innerWidth - SWIPE_EDGE;
    from = free ? touch : null;
  }, { passive: true });
  stage.addEventListener("touchend", event => {
    if (!from) return;
    const x = event.changedTouches[0].clientX - from.clientX;
    const y = event.changedTouches[0].clientY - from.clientY;
    from = null;
    if (Math.abs(x) > SWIPE && Math.abs(x) > 2 * Math.abs(y)) callback(x < 0 ? 1 : -1);
  }, { passive: true });
  stage.addEventListener("touchcancel", () => { from = null; });
}

let check = null; // The dialog that compares marks

// Returns the card of one topic. update(topic, round) shows its newest state.
function makeCard(area) {
  const card = $("#card").content.cloneNode(true).firstElementChild;
  const find = selector => card.querySelector(selector);
  const box = find("textarea");
  const saved = find(".saved");
  const send = find(".send");
  const strip = find(".strip");
  const select = find("select");
  const ratingButtons = [...card.querySelectorAll("[data-rating]")];
  const scopeButtons = [...card.querySelectorAll("[data-scope]")];
  let topic = null;
  let round = null;
  let item = null; // The file on the stage
  let paintedRound = null;
  let chosen = null; // The file tapped in the strip
  let scope = "whole";
  let target = null; // { number, name } the box belongs to
  let boxKey = null;
  let before = ""; // What the box held before the last key
  let busy = false;
  let detail = "";

  const showInfo = () => { find(".files").textContent = [detail, item.files.join(", ")].filter(Boolean).join(" · "); };
  const setDetail = text => { detail = text; showInfo(); };
  const song = area === "music" ? makeSong(find(".stage"), setDetail) : null;
  const film = area === "effects" ? makeFilm(find(".stage"), {
    onversion: version => { find("[data-rating=approved]").textContent = `Approve ${version}`; },
    onplay: () => { if (player.playing) pause(); }, // Never a song and a film at once
    onerror: showError,
  }) : null;
  const { show, seen } = song ?? film ?? makePicture(find(".stage"), setDetail);

  function drawSaved() {
    saved.textContent = drafts.has(boxKey) ? "Not saved yet" : box.value ? "Draft saved" : "\u00a0";
    const { length } = unsentMarks();
    send.disabled = busy || !box.value.trim() && !length;
    send.textContent = `Send ${[(box.value.trim() || !length) && "comment", length && (length === 1 ? "1 mark" : `${length} marks`)].filter(Boolean).join(" and ")}`;
  }

  // The marks that go along with what he says now
  const unsentMarks = () => area !== "effects" && round ? marks.unsent(area, scope === "file" ? [item.name] : round.pieces.map(piece => piece.name)) : [];

  function drawMarks() {
    if (area === "effects" || !round) return;
    const row = find(".marks");
    row.hidden = !item.preview;
    const mine = unsentMarks();
    const older = mine.filter(mark => !round.pieces.some(piece => piece.name === mark.name && piece.token === mark.version)).length;
    const open = marksOf(topic);
    const plural = number => number === 1 ? "1 mark" : `${number} marks`;
    row.querySelector(".info").textContent = [
      mine.length && `${plural(mine.length)} not sent yet${older ? ` (${older} on an earlier version)` : ""}`,
    ].filter(Boolean).join(" · ");
    const button = row.querySelector(".check-marks");
    button.hidden = !open.length;
    button.textContent = countMarks(open);
    button.classList.toggle("primary", open.some(mark => mark.answer));
    drawSaved();
  }
  const markSpot = find(".marks .mark-spot");
  if (area === "music") markSpot.textContent = "Mark a part";
  markSpot.onclick = () => { if (area === "music") part.open(topic.name, item); else large.open(item.key, true); };
  find(".check-marks").onclick = () => {
    check = showCheck(topic, openMarks, { post, load, openLarge: (key, frame) => large.open(key, false, frame) });
  };

  box.oninput = () => {
    const entry = drafts.get(boxKey) ?? { ...target, base: before };
    entry.text = before = box.value;
    keepDraft(entry);
    drawSaved();
  };
  box.onblur = () => {
    const entry = drafts.get(boxKey);
    if (entry?.timer) sendDraft(entry);
  };

  async function say(rating) {
    if (busy) return;
    if (seen() !== item.token) return showError(NEWER);
    const { number, name } = target;
    const key = boxKey;
    const text = box.value;
    const data = { number, token: name ? item.token : round.token, comment: text };
    if (name) Object.assign(data, { name, folder: item.folder });
    if (rating) Object.assign(data, { rating, version: film?.version() });
    const files = name ? 1 : round.applies_to.length || 1;
    const marked = unsentMarks();
    const sentMarks = marked.length === 1 ? "1 mark" : `${marked.length} marks`;
    const said = rating || text.trim()
      ? `${topic.name}: ${rating ? VERDICTS[rating].toLowerCase() : "comment sent"}, ${count(files)}${marked.length ? `, ${sentMarks}` : ""}`
      : `${topic.name}: ${sentMarks} sent`;
    const waiting = drafts.get(key);
    if (waiting) {
      clearTimeout(waiting.timer);
      waiting.failed = false; // Else a refresh could save it again after it was said
    }
    busy = true;
    drawButtons();
    try {
      if (marked.length) data.marks = await marks.ready(area, name ? [name] : round.pieces.map(piece => piece.name));
      const { id } = await post("/api/say", data);
      setServerDraft(number, name, "");
      const entry = drafts.get(key);
      // Text typed while this ran stays
      if (!entry || entry.text === text) {
        forget(key);
        if (boxKey === key && box.value === text) box.value = before = "";
      } else {
        // Only what was added is new
        if (entry.text.startsWith(text)) entry.text = entry.text.slice(text.length).trimStart();
        entry.base = "";
        if (boxKey === key) box.value = before = entry.text;
        keepDraft(entry);
      }
      showError("");
      showUndo(said, id);
      await load();
    } catch (problem) {
      showError(`Not sent: ${problem.message}`);
      const entry = drafts.get(key);
      if (entry) sendDraft(entry);
    } finally {
      busy = false;
      drawButtons();
    }
  }
  for (const button of ratingButtons) button.onclick = () => say(button.dataset.rating);
  send.onclick = () => say();

  function drawButtons() {
    for (const button of ratingButtons) button.disabled = busy;
    drawSaved();
  }

  for (const button of scopeButtons) {
    button.onclick = () => {
      scope = button.dataset.scope;
      paint();
    };
  }

  select.onchange = () => {
    looking.set(topic.id, Number(select.value));
    draw();
  };

  // A button of the card that sorts by hand
  async function sort(button, url, data) {
    button.disabled = true;
    try {
      await act(url, data);
    } catch (problem) {
      showError(`Not done: ${problem.message}`);
    } finally {
      button.disabled = false;
    }
  }
  const yes = find(".hint .yes");
  const no = find(".hint .no");
  yes.onclick = () => {
    const { rounds: numbers, topic: known, name } = round.hint;
    sort(yes, "/api/join", known === null ? { numbers, name } : { numbers, topic: known });
  };
  no.onclick = () => sort(no, "/api/alone", { numbers: round.hint.rounds });

  // Another file of the round on the stage. Only what is shown changes, like a tap in the strip.
  function pick(piece) {
    chosen = piece;
    paint();
    const button = strip.querySelector("[aria-pressed=true]");
    if (!button) return;
    const [from, to] = [strip.getBoundingClientRect(), button.getBoundingClientRect()];
    if (to.left < from.left || to.right > from.right) strip.scrollLeft += to.left - from.left - (from.width - to.width) / 2;
  }
  function turn(direction) {
    const { pieces } = round;
    pick(pieces[(pieces.indexOf(item) + direction + pieces.length) % pieces.length]);
  }
  const turnButtons = area === "art" ? [...card.querySelectorAll(".turn")] : [];
  for (const button of turnButtons) button.onclick = () => turn(Number(button.dataset.turn));
  if (area === "art") onSwipe(find(".stage"), turn);

  const more = Object.fromEntries([...card.querySelectorAll("[data-more]")].map(button => [button.dataset.more, button]));
  more.history.onclick = () => showHistory(topic, get);
  more.state.onclick = () => sort(more.state, "/api/state", { number: round.id, state: round.state === "open" ? "aside" : "open" });
  more.rename.onclick = () => showRename(topic, act);
  more.main.onclick = () => sort(more.main, "/api/main", { number: round.id, name: item.name });
  more.belongs.onclick = () => showBelongs(round, SECTIONS[area].topics.filter(other => other.id !== topic.id), act);
  more.split.onclick = () => showSplit(round, act);
  more.note.onclick = () => notes.openAdd(topic);
  more.task.onclick = () => notes.showTasks(round.id, `${topic.name}, round ${round.number}`);
  if (area !== "art") more.main.textContent = "Use this file as the main one";

  function drawStrip() {
    strip.hidden = round.pieces.length < 2;
    const pieces = strip.hidden ? [] : round.pieces;
    const keys = pieces.map(piece => piece.key).join("\n");
    // The buttons are only made again when the files change, so the small previews don't reload.
    if (strip.dataset.keys !== keys) {
      strip.dataset.keys = keys;
      strip.replaceChildren(...pieces.map(() => document.createElement("button")));
    }
    pieces.forEach((piece, index) => {
      const button = strip.children[index];
      const picture = area === "art" && Boolean(piece.preview);
      if (picture) {
        let image = button.querySelector("img");
        if (!image) {
          image = document.createElement("img");
          const sign = cutSign();
          sign.hidden = true;
          image.loading = "lazy";
          image.alt = "";
          image.onload = () => fitThumb(image, sign);
          button.replaceChildren(image, sign);
        }
        if (image.getAttribute("src") !== piece.preview) image.src = piece.preview;
      } else if (area === "art") {
        labelFile(button, piece);
      } else {
        button.textContent = piece.name;
      }
      const marks = [
        piece.needs && "needs a verdict",
        piece.own && `own verdict: ${VERDICTS[piece.rating]}`,
        used(piece) && "in the game",
      ].filter(Boolean);
      button.title = [piece.name, ...marks].join(", ");
      button.setAttribute("aria-label", button.title);
      button.classList.toggle("picture", picture);
      button.classList.toggle("plain", area === "art" && !picture);
      button.classList.toggle("needs", piece.needs);
      button.classList.toggle("used", used(piece));
      if (piece.own) button.dataset.own = piece.rating;
      else delete button.dataset.own;
      button.setAttribute("aria-pressed", piece === item);
      button.onclick = () => pick(piece);
    });
  }

  function drawTitle() {
    find("h2").textContent = topic.name;
    const several = topic.rounds.length > 1;
    find(".number").hidden = several || round.number <= 1;
    find(".number").textContent = `Round ${round.number}`;
    select.hidden = !several;
    const names = topic.rounds.map(other => `${other.id} ${roundName(other)}`).join("\n");
    // Making the choices again would close an open list
    if (select.dataset.names !== names) {
      select.dataset.names = names;
      select.replaceChildren(...topic.rounds.map(other => new Option(roundName(other), other.id)));
    }
    select.value = round.id;
  }

  function drawHint() {
    const { hint } = round;
    find(".hint").hidden = !hint;
    if (!hint) return;
    find(".hint span").textContent = hint.topic === null ? `These ${hint.rounds.length} may belong together.` : `Is this a new round of ${hint.name}?`;
    yes.textContent = hint.topic === null ? `Join as ${hint.name}` : "Yes";
  }

  function drawAgent() {
    const { agent } = round;
    find(".agent").hidden = !agent;
    if (agent) fillAgent(find(".agent"), agent);
  }

  function drawLast() {
    const last = scope === "file" && item.last || round.last;
    find(".last").hidden = !last;
    if (!last) return;
    const when = round.status === "review" ? "You said last time" : last.at ? `You said on ${day(last.at)}` : "You said before the tracker";
    const verdict = last.rating ? ` ${[VERDICTS[last.rating], last.version].filter(Boolean).join(" ")}` : "";
    find(".last .info").textContent = `${when}:${verdict}`;
    find(".last p").textContent = last.comment ?? "";
  }

  function paint() {
    if (round.id !== paintedRound) {
      paintedRound = round.id;
      chosen = null;
      scope = "whole";
    }
    // The same file stays, also after it moved to another folder
    item = round.pieces.find(piece => piece.key === chosen?.key)
      ?? round.pieces.find(piece => piece.name === chosen?.name)
      ?? round.pieces.find(piece => piece.name === round.main);
    chosen = item;
    if (round.pieces.length < 2) scope = "whole";
    const name = scope === "file" ? item.name : "";

    show({ ...item, state: item.token });
    showInfo();
    for (const button of turnButtons) button.hidden = round.pieces.length < 2;
    drawStrip();
    drawTitle();
    find(".moving").hidden = !item.moving;
    find(".moving").textContent = item.moving ?? "";
    find(".updated").hidden = !item.changed_since_rating;
    drawHint();
    drawAgent();
    drawLast();
    notes.fillTopic(find(".topic-notes"), topic.id, topic.rounds.map(other => other.id));

    const onlyUsed = name ? used(item) : round.pieces.every(used);
    find(".scope").hidden = round.pieces.length < 2;
    for (const button of scopeButtons) button.setAttribute("aria-pressed", button.dataset.scope === scope);
    const applies = find(".applies");
    applies.hidden = Boolean(name) || !round.applies_to.length;
    applies.textContent = `Applies to ${count(round.applies_to.length)}`
      + (round.own ? `, ${round.own} ${round.own === 1 ? "has its" : "have their"} own verdict` : "");

    target = { number: round.id, name };
    const key = draftKey(round.id, name);
    const entry = drafts.get(key);
    // Never replace text the user is writing or that isn't saved yet.
    if (key !== boxKey || !entry && document.activeElement !== box) {
      boxKey = key;
      box.value = before = entry ? entry.text : serverDraft(round.id, name);
    }

    const rating = name ? item.rating : round.rating;
    for (const button of ratingButtons) button.setAttribute("aria-pressed", button.dataset.rating === rating);
    find(".ratings").classList.toggle("unused", onlyUsed); // Keeps its room, so the cards of a row stay level
    find(".in-game").hidden = !onlyUsed;
    more.state.textContent = round.state === "open" ? "Put aside" : "Bring back";
    more.main.hidden = round.pieces.length < 2 || item.name === round.main;
    more.split.hidden = new Set(round.pieces.map(piece => piece.name)).size < 2;
    drawMarks();
    drawButtons();
    song?.redraw();
  }

  function update(newTopic, picked) {
    topic = newTopic;
    const same = id => topic.rounds.find(other => other.id === id);
    // While something is typed here, the card doesn't jump to another round.
    const held = round && (document.activeElement === box || drafts.has(boxKey)) ? same(round.id) : undefined;
    round = same(looking.get(topic.id)) ?? held ?? picked ?? same(round?.id) ?? topic.rounds[0];
    paint();
  }
  return {
    element: card, update, drawSaved, drawMarks, redraw: song?.redraw,
    round: () => round,
    release: () => { round = null; },
    turn: turnButtons.length ? direction => { if (round.pieces.length > 1) turn(direction); } : null,
    pick: key => {
      const piece = round?.pieces.find(other => other.key === key);
      if (piece && piece !== item) pick(piece);
    },
    plays: key => area === "music" && item?.key === key,
  };
}

// ---------- The enlarged picture ----------

// The images to switch between: those of the rounds on screen. The open one stays, even if it left the tab.
function largePieces(key) {
  return SECTIONS.art.topics.flatMap(topic => {
    const open = topic.rounds.find(round => round.pieces.some(item => item.key === key));
    const card = cards.get(topic.id);
    const round = open ?? (card?.element.isConnected ? card.round() : null);
    return round ? round.pieces.filter(item => item.preview).map(item => ({ topic, item })) : [];
  });
}

const large = makeLarge({
  marks,
  pieces: largePieces,
  // The card shows what was looked at last
  closed: key => {
    for (const card of cards.values()) if (card.element.isConnected) card.pick(key);
    draw();
  },
});

const part = makePart({ marks });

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
  for (const card of cards.values()) if (card.plays(player.key)) card.redraw();
  ticking = player.playing;
  if (ticking) requestAnimationFrame(tick);
}
player.onchange = () => {
  for (const card of cards.values()) card.redraw?.();
  part.draw();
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
  if (large.isOpen()) {
    if (large.press(event)) event.preventDefault();
  } else if (part.isOpen()) {
    if (event.key === " " && !event.target.closest("button, textarea")) {
      event.preventDefault();
      $("#part-play").click();
    }
  } else if (event.key === " " && player.key && !event.target.closest("button, input, textarea, select, summary, dialog")) {
    event.preventDefault();
    togglePlay();
  } else if ((event.key === "ArrowLeft" || event.key === "ArrowRight") && !event.shiftKey
    && !document.querySelector("dialog[open]") && !event.target.closest("input, textarea, select, video")) {
    // The card the keyboard is on, else the one under the mouse
    const all = [...cards.values()].filter(card => card.element.isConnected && card.turn);
    const card = all.find(({ element }) => element.querySelector(":focus-visible")) ?? all.find(({ element }) => element.matches(":hover"));
    if (!card) return;
    event.preventDefault();
    card.turn(event.key === "ArrowRight" ? 1 : -1);
  }
});

$("#search").oninput = draw;
addEventListener("popstate", turnPage);
history.scrollRestoration = "manual";
onOutbox(drawNotes);
// The page ends above the player, the undo bar and errors
new ResizeObserver(() => document.documentElement.style.setProperty("--bottom", `${$("#bottom").offsetHeight}px`)).observe($("#bottom"));
// Warn before closing the page while typed text isn't on the server yet.
addEventListener("beforeunload", event => { if ((drafts.size || marks.waiting()) && !leaving) event.preventDefault(); });
// Browsers slow down timers of hidden tabs, so catch up when the user returns.
addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
drawTabs();
showPage();
keepFresh();
