// The page itself: loading, requests, errors, the undo bar, typed text, and which page is shown.
// topic.js is the view of one topic, library.js its small pictures, rows.js the rows that say what to do.
// notes.js draws the tasks and ideas pages, home.js Home, Project and Timeline, check.js compares marks.
// large.js is the enlarged picture, part.js a part of a song, player.js plays the songs, film.js the films with SFX.
import { makeChecks } from "/check.js";
import { colour, icon } from "/icons.js";
import { makeHome } from "/home.js";
import { makeLarge } from "/large.js";
import { makeTile, roundOf } from "/library.js";
import { makeMarks } from "/marks.js";
import { arrange, element, makeNotes } from "/notes.js";
import { onOutbox, sendNotes, waitingNotes } from "/outbox.js";
import { makePart } from "/part.js";
import { now, pause, play, player, seek, setLoop, setOriginal, setVolume, stop } from "/player.js";
import { isOpen, makeRow, onRows, showRows } from "/rows.js";
import { swipeDown } from "/swipe.js";
import { AREAS, draftKey, makeTopic, used } from "/topic.js";

const $ = selector => document.querySelector(selector);
const REFRESH_MS = 5000;
const PATIENCE_MS = 20000; // A phone that changes networks can leave a request hanging forever
const SYNC_LATE = 15 * 60; // Seconds
const DRAFT_MS = 500;
const UNDO_MS = 10000;
const MESSAGE_MS = 3000;
const PHOTO_PATIENCE_MS = 60000;
const PAGES = ["home", "tasks", "library", "topic", "ideas", "project", "timeline"];
const MENU = { home: "Home", tasks: "Tasks", library: "Library", ideas: "Ideas", project: "Project" };
const UNDER = { topic: "library", timeline: "project" }; // Which entry of the menu a page belongs to

// The round that still can be worked on
const working = topic => topic.rounds.find(round => round.state === "open" && round.pieces.some(item => !used(item)));
// What the library can show. Reworked things come back to "To review", so nothing waits unseen anywhere else
const FILTERS = {
  "All": () => true,
  "To review": topic => topic.rounds.find(round => round.status === "review"),
  "Open marks": topic => marksOf(topic).length > 0,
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
  "Without a task": topic => !topic.rounds.some(round => Object.values(belongs).some(links => links.rounds.includes(round.id))),
};
let openMarks = []; // Of every topic, whatever its verdict is
const marksOf = topic => openMarks.filter(mark => mark.topic === topic.id);
let belongs = {}; // note id -> the rounds and marks that were made for it
const SECTIONS = Object.fromEntries(Object.entries(AREAS).map(([area, label]) => [area, { label, topics: [], filter: "All" }]));
const allTopics = () => Object.values(SECTIONS).flatMap(part => part.topics);

const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

// Views are kept and updated, not rebuilt, so a refresh never eats a comment.
const views = new Map(); // topic id -> its view, on its own page or in an open row
const looking = new Map(); // topic id -> the round chosen on its page, until the page is left
const rounds = new Map(); // round id -> round
let section = "art"; // Of the library
let page = "home"; // One of PAGES
let topicId = null; // The topic whose page is open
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
            Object.defineProperty(round, "topic", { value: topic }); // Not part of the data
            for (const item of round.pieces) item.key = `${area}/${item.folder}/${item.name}`;
          }
        }
      }
      serverDrafts = all.drafts;
      marks.set(all.marks);
      openMarks = all.open_marks;
      belongs = all.belongs;
      notes.set(all);
      home.set(all);
      drawStatus(all);
    } catch (problem) {
      console.error(problem);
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
    for (const view of views.values()) view.checking();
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

function drawStatus({ project, name_colours, last_sync, sync_problem, low_space }) {
  document.title = project;
  $("#name").replaceChildren(...name_colours.map(([part, colour]) => {
    const span = document.createElement("span");
    span.textContent = part;
    span.style.color = `var(--${colour})`;
    return span;
  }));
  const age = Date.now() / 1000 - last_sync;
  const files = last_sync ? `Files from the game's computer: ${ago(age)}${age > SYNC_LATE ? " (it may be asleep)" : ""}` : "No files were sent yet";
  const parts = [];
  if (sync_problem) parts.push(`The last sync stopped: ${sync_problem}`);
  if (low_space !== null) parts.push(`Only ${low_space} GB free on the server`);
  // At the end of the page, because it is rarely interesting. At the top, if something is wrong
  $("#status").textContent = files;
  $("#warning").textContent = [...parts, files].join(" · ");
  $("#warning").hidden = !parts.length;
}

async function keepFresh() {
  await load();
  setTimeout(keepFresh, REFRESH_MS);
}

// ---------- Typed text ----------

// A draft is "unsent" while it is in this map. Until then it is also kept in localStorage.
const drafts = new Map(); // key -> { number, name, text, base, timer, failed }
let serverDrafts = {}; // round id -> { file name or "": text }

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
  for (const view of views.values()) view.drawSaved();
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
    for (const view of views.values()) view.drawMarks();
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

// ---------- What belongs together ----------

const plural = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`;
const openLarge = (key, frame) => large.open(key, false, frame);
const saidMark = (text, id) => showUndo(text, id, "/api/mark/undo");

// Where a round is, as { topic, text }. Undefined if its files are gone
function placeOf(id) {
  const round = rounds.get(id);
  return round && { topic: round.topic.id, text: `${round.topic.name}, round ${round.number}` };
}
const topicOf = id => allTopics().find(topic => topic.id === id);
const showTopic = id => { if (topicOf(id)) openPage(`topic/${id}`); };

function showMark(id) {
  const mark = openMarks.find(other => other.id === id);
  if (mark) showTopic(mark.topic);
  else showMessage("This mark is closed. The history of its topic has it.");
}

function viewOf(topic) {
  if (!views.has(topic.id)) {
    views.set(topic.id, makeTopic(topic.area, {
      act, draw, drafts, forget, get, keepDraft, load, looking, marks, marksOf, notes, openTopic: showTopic, post, sendDraft, serverDraft, setServerDraft, showError, showUndo,
      large: () => large, part: () => part, others: area => SECTIONS[area].topics,
    }));
  }
  return views.get(topic.id);
}

// What he can decide about what was made for a task
function insideOf(links) {
  return {
    rate: (links?.rounds ?? []).map(id => rounds.get(id)).filter(round => round?.status === "review"),
    check: openMarks.filter(mark => mark.answer && links?.marks.includes(mark.id)),
  };
}

// Small pictures and marks that stand in a row, by the key of the row
const kept = new Map();
function keep(key) {
  if (!kept.has(key)) kept.set(key, { tiles: new Map(), box: element("div", "", "tiles"), checks: makeChecks({ post, load, openLarge, said: saidMark }) });
  return kept.get(key);
}

const playSong = (item, sounds) => {
  if (sounds) pause();
  else play({ key: item.key, source: item.preview, small: item.small, state: item.token, name: item.name }).catch(problem => showError(`Can't play ${item.name}: ${problem.message}`));
};

function drawTiles(box, tiles, topics) {
  const playing = player.playing ? player.key : null;
  arrange(box, topics.map(topic => {
    if (!tiles.has(topic.id)) tiles.set(topic.id, makeTile({ open: other => showTopic(other.id), play: playSong }));
    const tile = tiles.get(topic.id);
    tile.update(topic, { open: marksOf(topic).length, playing });
    return tile.element;
  }));
}

// Fills an open row with what was made for a task: what waits for a verdict, his marks, and the rest as small pictures
function drawInside(box, key, links) {
  const { rate, check } = insideOf(links);
  const judged = new Map(); // One view per topic. Its next round follows after this one
  for (const round of rate) if (!judged.has(round.topic.id)) judged.set(round.topic.id, round);
  const { tiles, box: small, checks } = keep(key);
  const rest = [...new Set((links?.rounds ?? []).map(id => rounds.get(id)?.topic).filter(Boolean))].filter(topic => !judged.has(topic.id));
  checks.update(check);
  arrange(box, [...[...judged.values()].map(showIn), ...check.length || checks.typing() ? [checks.element] : [], ...rest.length ? [small] : []]);
  drawTiles(small, tiles, rest);
}

// The view of a topic inside a row
function showIn(round) {
  const view = viewOf(round.topic);
  view.update(round.topic, round, true);
  return view.element;
}

// ---------- What waits for him ----------

const waitingRows = new Map(); // key -> the row of a round or mark that is in no waiting task

function waitingRow(key, sign, words, fill) {
  if (!waitingRows.has(key)) waitingRows.set(key, makeRow(key, sign));
  const row = waitingRows.get(key);
  if (row.set(words)) arrange(row.body, [fill()]);
  return row.root;
}

// Everything that waits, each as one row. What belongs to a task that is shown here stands only inside it.
function listWaiting() {
  const own = notes.waiting();
  const inside = own.map(note => belongs[note.id]).filter(Boolean);
  // While something is typed about a round, its row stays
  const waits = round => round.status === "review" || isOpen(`round/${round.id}`) && views.get(round.topic.id)?.typing();
  return {
    own,
    rate: allTopics().flatMap(topic => topic.rounds.filter(waits)).filter(round => !inside.some(links => links.rounds.includes(round.id))),
    check: openMarks.filter(mark => mark.answer && !inside.some(links => links.marks.includes(mark.id))),
  };
}

function drawWaiting(box) {
  const { own, rate, check } = listWaiting();
  arrange(box, [
    ...rate.map(round => waitingRow(`round/${round.id}`, "rate", {
      label: "To do:", text: `Rate ${round.topic.name}`, sub: [AREAS[round.topic.area], `round ${round.number}`, round.pieces.length > 1 && plural(round.pieces.length, "file")].filter(Boolean).join(" · "),
    }, () => showIn(round))),
    ...check.map(mark => waitingRow(`mark/${mark.id}`, "mark", {
      label: "To do:", text: `Check if your mark on ${topicOf(mark.topic)?.name ?? mark.name} is fixed`, sub: mark.words && `“${mark.words}”`,
    }, () => {
      const { checks } = keep(`mark/${mark.id}`);
      checks.update([mark]);
      return checks.element;
    })),
    ...notes.rowsFor(own, "waiting"),
  ]);
  for (const key of waitingRows.keys()) if (!box.querySelector(`[data-key="${key}"]`)) waitingRows.delete(key);
  return box.children.length;
}

// ---------- The pages ----------

const notes = makeNotes({
  get, post, upload, load, sendWaiting, showError, showUndo, showMessage, placeOf, showTopic, showMark, insideOf, drawInside,
  topicName: id => topicOf(id)?.name,
});
const home = makeHome({ get, notes, showError, showMessage, openPage, showTopic, topicOf, drawWaiting });

// The menu
function button(label, sign, onclick) {
  const made = document.createElement("button");
  const number = document.createElement("span");
  const words = document.createElement("span");
  made.type = "button";
  words.textContent = label;
  number.className = "badge";
  made.append(icon(sign), words, number);
  made.onclick = onclick;
  $("#pages").append(made);
  return { made, number };
}
const menu = Object.entries(MENU).map(([name, label]) => [name, button(label, name, () => openPage(name))]);
const plus = button("Add", "add", () => notes.openAdd());
plus.made.id = "plus";
plus.number.hidden = true;

function drawMenu() {
  const { own, rate, check } = listWaiting();
  const waiting = own.length + rate.length + check.length;
  for (const [name, { made, number }] of menu) {
    if (name === (UNDER[page] ?? page)) made.setAttribute("aria-current", "page");
    else made.removeAttribute("aria-current");
    number.textContent = name === "home" ? waiting : "";
    number.hidden = name !== "home" || !waiting;
  }
  const unsent = waitingNotes().length > 0;
  plus.made.classList.toggle("waiting", unsent);
  plus.made.setAttribute("aria-label", unsent ? "Add. Some notes are not sent yet." : "Add");
}

// What the address says: { page, area, topic }
function readAddress() {
  const [name, id] = location.hash.slice(1).split("/");
  if (SECTIONS[name]) return { page: "library", area: name };
  if (name === "topic") return { page: Number(id) ? "topic" : "library", topic: Number(id) };
  return { page: PAGES.includes(name) ? name : "home" };
}

// fresh: opened anew and not with Back, so no row is open
function showPage(fresh) {
  const address = readAddress();
  page = address.page;
  section = address.area ?? section;
  if (address.topic !== topicId) looking.clear();
  topicId = address.topic ?? null;
  for (const other of PAGES) $(`#page-${other}`).hidden = page !== other;
  // A hidden film would go on sounding. Music has the player bar, so it keeps playing.
  for (const video of $("main").querySelectorAll("video")) video.pause();
  large.close();
  part.close();
  $("#sheet").close();
  showRows(page, fresh);
  draw();
  home.open(page);
}

// A new entry in the browser history, so Back returns to the page before, and to the same place on it
const places = new Map(); // address -> how far down it was
let shownAddress = location.hash;
function openPage(hash) {
  places.set(shownAddress, scrollY);
  if ((location.hash || "#home") !== `#${hash}`) history.pushState(null, "", `#${hash}`);
  shownAddress = location.hash;
  showPage(true);
  scrollTo(0, 0);
}
function goBack() {
  places.set(shownAddress, scrollY);
  shownAddress = location.hash;
  showPage(false);
  scrollTo(0, places.get(shownAddress) ?? 0);
}
$("#back").onclick = () => { if (places.size) history.back(); else openPage("library"); };

// ---------- The library ----------

const tiles = new Map(); // topic id -> its small picture
const areaButtons = Object.entries(SECTIONS).map(([name, { label }]) => {
  const made = element("button");
  const number = element("span", "", "count");
  made.type = "button";
  made.append(label, number);
  made.onclick = () => {
    section = name;
    $("#search").value = "";
    history.replaceState(null, "", `#${name}`); // A reload opens the same area
    shownAddress = location.hash;
    draw();
  };
  $("#areas").append(made);
  return [name, made, number];
});
$("#filter").onchange = () => {
  SECTIONS[section].filter = $("#filter").value;
  draw();
};

function matches(topic, words) {
  const texts = topic.rounds.flatMap(round => [...round.pieces.flatMap(item => [item.name, ...item.files]), round.last?.comment ?? ""]);
  return [topic.name, ...texts].join("\n").toLowerCase().includes(words);
}

function drawLibrary() {
  const { topics, filter } = SECTIONS[section];
  const words = $("#search").value.trim().toLowerCase();
  for (const [name, made, number] of areaButtons) {
    made.setAttribute("aria-pressed", name === section && !words);
    number.textContent = SECTIONS[name].topics.length;
  }
  const choices = Object.entries(FILTERS).filter(([name]) => name !== "Open marks" || section !== "effects")
    .map(([name, test]) => [name, topics.filter(test).length]);
  const text = JSON.stringify(choices);
  // Making the choices again would close an open list
  if ($("#filter").dataset.shows !== text) {
    $("#filter").dataset.shows = text;
    $("#filter").replaceChildren(...choices.map(([name, size]) => new Option(`${name} (${size})`, name)));
  }
  $("#filter").value = filter;
  // A search looks everywhere
  const shown = words ? allTopics().filter(topic => matches(topic, words)) : topics.filter(FILTERS[filter]);
  drawTiles($("#list"), tiles, shown);
  $("#empty").hidden = shown.length > 0;
  $("#empty").textContent = words ? "Nothing matches your search." : "Nothing here. Choose “All” or another area.";
}

function drawTopic() {
  const topic = topicOf(topicId);
  $("#gone").hidden = Boolean(topic);
  if (!topic) return $("#topic-place").replaceChildren();
  const view = viewOf(topic);
  arrange($("#topic-place"), [view.element]);
  view.update(topic, roundOf(topic));
}

// ---------- Drawing ----------

const isShown = made => made.isConnected && made.getClientRects().length > 0;

// What he looks at stays where it is on the screen, and the cursor stays in its field
function steady(change) {
  const main = $("main");
  const focus = main.contains(document.activeElement) ? document.activeElement : null;
  const selection = focus?.matches("textarea") && [focus.selectionStart, focus.selectionEnd];
  const top = $("header").offsetHeight;
  // At the very top nothing is held in place, so new things are seen right away
  const anchors = (scrollY > 0 || focus?.matches("textarea") ? [...main.querySelectorAll(".todo, .tile, .topic, .held")] : [])
    .filter(isShown).map(made => ({ made, box: made.getBoundingClientRect() })).filter(({ box }) => box.bottom > top)
    .sort((a, b) => b.made.contains(focus) - a.made.contains(focus));
  change();
  if (focus?.isConnected && document.activeElement !== focus) {
    focus.focus({ preventScroll: true });
    if (selection) focus.setSelectionRange(...selection);
  }
  const anchor = anchors.find(({ made }) => isShown(made));
  if (anchor) scrollBy(0, anchor.made.getBoundingClientRect().top - anchor.box.top);
}

function draw() {
  const existing = new Set(allTopics().map(topic => topic.id));
  for (const id of views.keys()) if (!existing.has(id)) views.delete(id);
  steady(() => {
    drawMenu();
    if (page === "library") drawLibrary();
    else if (page === "topic") drawTopic();
    notes.draw(page);
    home.draw(page);
  });
}
onRows(draw);

// ---------- The enlarged picture ----------

// The images to switch between: those of the rounds on screen. The open one stays, even if it left the tab.
function largePieces(key) {
  return SECTIONS.art.topics.flatMap(topic => {
    const open = topic.rounds.find(round => round.pieces.some(item => item.key === key));
    const view = views.get(topic.id);
    const round = open ?? (view && isShown(view.element) ? view.round() : null);
    return round ? round.pieces.filter(item => item.preview).map(item => ({ topic, item })) : [];
  });
}

const large = makeLarge({
  marks,
  pieces: largePieces,
  // The view shows what was looked at last
  closed: key => {
    for (const view of views.values()) if (isShown(view.element)) view.pick(key);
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
  for (const view of views.values()) if (view.plays(player.key)) view.redraw();
  ticking = player.playing;
  if (ticking) requestAnimationFrame(tick);
}
player.onchange = () => {
  for (const view of views.values()) view.redraw?.();
  if (page === "library") drawLibrary();
  for (const { tiles } of kept.values()) for (const tile of tiles.values()) tile.drawHear(player.playing ? player.key : null);
  part.draw();
  drawBar();
  if (!ticking) tick();
};
const togglePlay = () => {
  if (player.playing) pause();
  else play(player).catch(problem => showError(`Can't play ${player.name}: ${problem.message}`));
};
$("#bar-play").onclick = togglePlay;
$("#bar-close").onclick = stop;
swipeDown($("#bar"), stop);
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
    // The view the keyboard is on, else the one under the mouse, else the first
    const all = [...views.values()].filter(view => isShown(view.element) && view.turn);
    const view = all.find(({ element }) => element.querySelector(":focus-visible")) ?? all.find(({ element }) => element.matches(":hover")) ?? all[0];
    if (!view) return;
    event.preventDefault();
    view.turn(event.key === "ArrowRight" ? 1 : -1);
  }
});

$("#search").oninput = draw;
addEventListener("popstate", goBack);
history.scrollRestoration = "manual";
$("meta[name=theme-color]").content = colour("page");
onOutbox(draw);
// The page ends above the player, the undo bar and errors
new ResizeObserver(() => document.documentElement.style.setProperty("--bottom", `${$("#bottom").offsetHeight}px`)).observe($("#bottom"));
// Warn before closing the page while typed text isn't on the server yet.
addEventListener("beforeunload", event => { if ((drafts.size || marks.waiting()) && !leaving) event.preventDefault(); });
// Browsers slow down timers of hidden tabs, so catch up when the user returns.
addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
showPage(true);
keepFresh();
