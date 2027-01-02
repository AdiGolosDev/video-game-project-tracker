// The view of one topic: its picture, song or film, what was said about it, and the form to judge it. Used by app.js.
import { countMarks, showCheck } from "/check.js";
import { count, day, fillAgent, roundName, showBelongs, showHistory, showRename, showSplit, sideways, VERDICTS, wideZoom } from "/dialogs.js";
import { makeFilm } from "/film.js";
import { drawBadge } from "/icons.js";
import { mainOf, makeThumb } from "/library.js";
import { inPieces, isWide, setSize } from "/picture.js";
import { drawWave, now, pause, play, player, waveform } from "/player.js";

const SWIPE = 50; // This far to the side counts as a swipe
const SWIPE_EDGE = 24;
const LONG_COMMENT = 240; // Characters. Only its beginning is shown, until he wants all
const NEWER = "A newer version just arrived. Look at it, then decide.";
export const AREAS = { art: "Art", music: "Music", effects: "SFX" };

export const draftKey = (number, name) => `draft/${number}/${name}`;
export const used = item => ["finished-inuse", "in-game"].includes(item.folder);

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

// Shows a picture. show(item) is called on every refresh, seen() tells which state of the file is visible.
function makePicture(stage, setDetail, enlarge) {
  let source; // undefined until the first update
  let drawn; // What the stage really shows
  let shownState = null;
  let item = null;
  let picture = null; // The image on the stage
  let view = null; // The same, or a strip in pieces
  // Whole-number zoom keeps all pixels the same size. Big images shrink, very wide ones scroll sideways.
  function fit() {
    if (!picture || !stage.clientWidth) return;
    const { naturalWidth: width, naturalHeight: height } = picture;
    const room = isWide(picture) ? wideZoom(height, stage.clientHeight) : Math.min(stage.clientWidth / width || 1, stage.clientHeight / height);
    const zoom = room > 1 ? Math.floor(room) : room;
    setSize(view, width * zoom, height * zoom);
    view.classList.toggle("crisp", zoom >= 1);
  }
  new ResizeObserver(fit).observe(stage); // The same view is used in a row and on a page of its own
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
      picture = null;
      shownState = item.state;
      stage.textContent = "No preview: needs a PNG or GIF";
      return;
    }
    // The old picture stays until the new one is ready, so nothing flickers.
    const image = new Image();
    image.alt = item.name;
    image.onload = () => {
      if (newSource !== source) return;
      drawn = source;
      shownState = item.state;
      picture = image;
      view = inPieces(image, { width: image.naturalWidth, height: image.naturalHeight }, item.name);
      view.title = "Click to enlarge";
      view.onclick = () => enlarge(key);
      fit();
      setDetail(`${image.naturalWidth}x${image.naturalHeight}`);
      stage.replaceChildren(isWide(image) ? sideways(view) : view);
    };
    image.onerror = () => {
      if (newSource !== source) return;
      drawn = null;
      shownState = null;
      setDetail("");
      stage.textContent = "This image can't be opened";
    };
    const { key } = item; // The old picture stays up while another file loads
    image.src = source;
  };
  return { show, seen: () => shownState };
}

// Shows play button and waveform. A click in the waveform plays from there.
function makeSong(stage, setDetail, showError) {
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


/** The view of one topic: on its own page, or in an open row. The same element moves between them, so typed text stays.
 * update(topic, round) shows its newest state. */
export function makeTopic(area, tools) {
  const { act, drafts, draw, get, keepDraft, forget, load, looking, marks, marksOf, notes, openTopic, others, post, sendDraft, serverDraft, setServerDraft, showError, showUndo } = tools;
  const card = document.querySelector("#topic").content.cloneNode(true).firstElementChild;
  const find = selector => card.querySelector(selector);
  const box = find("textarea");
  const saved = find(".saved");
  const send = find(".send");
  const strip = find(".strip");
  const decide = find(".decide");
  const talk = find(".talk");
  const badge = find(".title .status");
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
  let embedded = false;
  let detail = "";
  let talking = null; // The round he wants to say something about, though nothing waits
  let check = null; // The dialog that compares marks
  const thumbs = []; // Of the rounds

  const showInfo = () => { find(".files").textContent = [detail, item.files.join(", ")].filter(Boolean).join(" · "); };
  const setDetail = text => { detail = text; showInfo(); };
  const song = area === "music" ? makeSong(find(".stage"), setDetail, showError) : null;
  const film = area === "effects" ? makeFilm(find(".stage"), {
    onversion: version => { find("[data-rating=approved] .word").textContent = `Approve ${version}`; },
    onplay: () => { if (player.playing) pause(); }, // Never a song and a film at once
    onerror: showError,
  }) : null;
  const { show, seen } = song ?? film ?? makePicture(find(".stage"), setDetail, key => tools.large().open(key));

  function drawSaved() {
    saved.textContent = drafts.has(boxKey) ? "Not saved yet" : box.value ? "Draft saved" : "";
    const { length } = unsentMarks();
    send.disabled = busy || !box.value.trim() && !length;
    send.hidden = send.disabled && !busy;
    send.textContent = `Send only ${[(box.value.trim() || !length) && "the comment", length && (length === 1 ? "1 mark" : `${length} marks`)].filter(Boolean).join(" and ")}`;
  }

  // The marks that go along with what he says now
  const unsentMarks = () => round ? marks.unsent(area, scope === "file" ? [item.name] : round.pieces.map(piece => piece.name)) : [];

  function drawMarks() {
    if (!round) return;
    const row = find(".marks");
    markSpot.hidden = !item.preview && !film;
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
    button.classList.toggle("waits", open.some(mark => mark.answer));
    row.hidden = !open.length && !mine.length;
    drawForm();
    drawSaved();
  }
  const markSpot = find(".mark-spot");
  if (area !== "art") markSpot.textContent = film ? "Mark a moment" : "Mark a part";
  markSpot.onclick = () => {
    if (area === "art") return tools.large().open(item.key, true);
    if (!film) return tools.part().open(topic.name, item);
    film.pause();
    if (player.playing) pause();
    if (film.watched()) tools.part().open(topic.name, item, film.watched());
  };
  find(".check-marks").onclick = () => {
    check = showCheck(topic, marksOf(topic), { post, load, openLarge: (key, frame) => tools.large().open(key, false, frame) });
  };

  // Deciding: only where a verdict waits, where he wants to say something, or where something of his isn't sent
  function drawForm() {
    const open = round.status === "review" || talking === round.id || Boolean(box.value) || unsentMarks().length > 0;
    decide.hidden = !open;
    talk.hidden = open;
  }
  talk.onclick = () => {
    talking = round.id;
    drawForm();
    box.focus();
  };

  box.oninput = () => {
    const entry = drafts.get(boxKey) ?? { ...target, base: before };
    entry.text = before = box.value;
    talking = round.id; // An emptied box stays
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
      talking = null;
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

  find(".to-topic").onclick = () => openTopic(topic.id);
  const more = Object.fromEntries([...card.querySelectorAll("[data-more]")].map(button => [button.dataset.more, button]));
  more.history.onclick = () => showHistory(topic, get);
  more.state.onclick = () => sort(more.state, "/api/state", { number: round.id, state: round.state === "open" ? "aside" : "open" });
  more.rename.onclick = () => showRename(topic, act);
  more.main.onclick = () => sort(more.main, "/api/main", { number: round.id, name: item.name });
  more.belongs.onclick = () => showBelongs(round, others(area).filter(other => other.id !== topic.id), act);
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
        if (button.firstChild !== button.thumb?.element) {
          button.thumb ??= makeThumb();
          button.replaceChildren(button.thumb.element);
        }
        button.thumb.show(area, piece);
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
    drawBadge(badge, round.status);
    find(".number").textContent = `${AREAS[area]} · ${roundName(round)}`;
  }

  // Every round with its picture. In a row there is only the one it is about
  function drawRounds() {
    const box = find(".rounds");
    box.hidden = embedded || topic.rounds.length < 2;
    if (box.hidden) return;
    const list = box.querySelector(".strip");
    while (list.children.length > topic.rounds.length) {
      list.lastChild.remove();
      thumbs.pop();
    }
    topic.rounds.forEach((other, index) => {
      if (!thumbs[index]) {
        const button = document.createElement("button");
        const name = document.createElement("b");
        const state = document.createElement("span");
        const thumb = makeThumb();
        button.type = "button";
        button.append(thumb.element, name, state);
        list.append(button);
        thumbs[index] = { button, name, state, thumb };
      }
      const { button, name, state, thumb } = thumbs[index];
      name.textContent = `Round ${other.number}`;
      drawBadge(state, other.status);
      thumb.show(area, mainOf(other));
      button.setAttribute("aria-pressed", other === round);
      button.onclick = () => {
        looking.set(topic.id, other.id);
        draw();
      };
    });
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
    const words = last.comment ?? "";
    const text = find(".last p");
    const whole = find(".all-words");
    if (text.textContent !== words) {
      text.textContent = words;
      const long = words.length > LONG_COMMENT || words.split("\n").length > 4;
      text.classList.toggle("short", long);
      whole.hidden = !long;
      whole.onclick = () => {
        text.classList.remove("short");
        whole.hidden = true;
      };
    }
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
    drawRounds();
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
    for (const button of scopeButtons) if (button.dataset.scope === "whole") button.textContent = `All ${count(round.pieces.length)}`;
    applies.hidden ||= !round.own && round.applies_to.length === round.pieces.length; // Says nothing new then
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
    find(".ratings").hidden = onlyUsed;
    find(".in-game").hidden = !onlyUsed;
    more.state.textContent = round.state === "open" ? "Put aside" : "Bring back";
    more.main.hidden = round.pieces.length < 2 || item.name === round.main;
    more.split.hidden = new Set(round.pieces.map(piece => piece.name)).size < 2;
    drawMarks();
    drawButtons();
    song?.redraw();
  }

  // inRow: shown in an open row, where the round is given
  function update(newTopic, picked, inRow = false) {
    topic = newTopic;
    embedded = inRow;
    card.classList.toggle("embedded", inRow);
    find(".more").hidden = inRow;
    find(".to-topic").hidden = !inRow;
    if (inRow) {
      round = picked;
      paint();
      return;
    }
    const same = id => topic.rounds.find(other => other.id === id);
    // While something is typed here, the card doesn't jump to another round.
    const held = round && (document.activeElement === box || drafts.has(boxKey)) ? same(round.id) : undefined;
    round = same(looking.get(topic.id)) ?? held ?? picked;
    paint();
  }
  return {
    element: card, update, drawSaved, drawMarks, redraw: song?.redraw,
    round: () => round,
    typing: () => document.activeElement === box,
    checking: () => check?.isOpen() && check.update(marksOf(topic)),
    turn: turnButtons.length ? direction => { if (round.pieces.length > 1) turn(direction); } : null,
    pick: key => {
      const piece = round?.pieces.find(other => other.key === key);
      if (piece && piece !== item) pick(piece);
    },
    plays: key => area === "music" && item?.key === key,
  };
}
