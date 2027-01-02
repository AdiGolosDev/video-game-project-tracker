// The tasks and ideas pages, the "+" dialog, the edit dialog and the notes of a review card. Used by app.js,
// which does the loading and the requests. New notes go through outbox.js. home.js uses the small helpers too.
import { day, openSheet } from "/dialogs.js";
import { addNote, dropNote, waitingNotes } from "/outbox.js";

const $ = selector => document.querySelector(selector);
const PHOTO_SIDE = 1600; // The longest side of a saved photo
const PHOTO_QUALITY = 0.85;
const TEXT_KEY = "new-note"; // What was typed in the "+" dialog and not saved
const AREA_KEY = "note-area";
const PRIORITIES = { now: "Now", next: "Next", later: "Later" };
export const STATES = { todo: "to do" };
const KINDS = { task: "Task", idea: "Idea", question: "Question", decision: "Decision", milestone: "Milestone", phase: "Phase" };
const RANK = Object.keys(PRIORITIES);

export const toReviewText = number => `${number} ${number === 1 ? "thing" : "things"} to review`;
export const byPosition = (a, b) => (a.position ?? Infinity) - (b.position ?? Infinity);
const byPriority = (a, b) => RANK.indexOf(a.priority) - RANK.indexOf(b.priority) || byPosition(a, b) || b.created - a.created;
const byAge = (a, b) => b.created - a.created || byPosition(a, b);
const byFinish = (a, b) => b.finished - a.finished;

export const signedOff = title => confirm(`Is ${title} finished? This is your sign-off.`);

const isWaiting = note => ["task", "phase"].includes(note.kind) && note.state === "waiting"
  || note.kind === "milestone" && (note.state === "waiting" || note.state === "next" && Boolean(note.need))
  || note.kind === "question" && note.state === "open" && note.priority === "now";
const isOpen = note => note.kind === "task" ? !["done", "dropped"].includes(note.state)
  : ["idea", "question"].includes(note.kind) && note.state === "open";
const who = name => ({ user: "you", import: "your old notes" })[name] ?? name;

function whatHappened(note, { kind, state }) {
  if (kind === "task") return "Now a task";
  if (state === "open") return note.state === "proposed" ? "Accepted" : "Back";
  if (note.kind === "phase" && state === "doing") return "Sent back";
  return {
    done: "Done", doing: "Started", todo: "Back to to-do", dropped: "Dropped", answered: "Answered",
    now: "Started", planned: "Back to planned", replaced: "No longer true",
  }[state] ?? "Saved";
}

export function element(tag, text = "", kind = "") {
  const made = document.createElement(tag);
  made.textContent = text;
  made.className = kind;
  return made;
}

export function button(label, onclick, kind = "") {
  const made = element("button", label, kind);
  made.type = "button";
  made.onclick = onclick;
  return made;
}

// Puts exactly these elements into the parent. What is already in place isn't touched.
export function arrange(parent, elements) {
  const keep = new Set(elements);
  for (const child of [...parent.children]) if (!keep.has(child)) child.remove();
  elements.forEach((child, index) => {
    if (parent.children[index] !== child) parent.insertBefore(child, parent.children[index] ?? null);
  });
}

// A row of chips to pick from. options: [[value, label]]. The buttons are only made again when they change.
export function drawChips(parent, options, chosen, pick) {
  const names = JSON.stringify(options);
  if (parent.dataset.names !== names) {
    parent.dataset.names = names;
    parent.replaceChildren(...options.map(() => element("button")));
  }
  options.forEach(([value, label], index) => {
    const chip = parent.children[index];
    chip.type = "button";
    chip.textContent = label;
    chip.setAttribute("aria-pressed", value === chosen);
    chip.onclick = () => pick(value);
  });
}

function showProblem(dialog, text) {
  const problem = dialog.querySelector(".problem");
  problem.textContent = text;
  problem.hidden = !text;
}

// A photo from a phone is far too big to send and keep
async function shrink(file) {
  const picture = await createImageBitmap(file);
  const scale = Math.min(1, PHOTO_SIDE / Math.max(picture.width, picture.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(picture.width * scale));
  canvas.height = Math.max(1, Math.round(picture.height * scale));
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff"; // JPEG has no transparency
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return new Promise((resolve, reject) => canvas.toBlob(
    blob => blob ? resolve(blob) : reject(new Error("No picture")), "image/jpeg", PHOTO_QUALITY));
}

// The previews, "Add photo" and the remove buttons of a dialog. photos: [{ address, name? , blob? }]
// `changed` is called when photos are added or removed, and when shrinking starts or ends.
function makePhotos(root, photos, say, changed) {
  const box = root.querySelector(".photos");
  const input = root.querySelector("input[type=file]");
  let pending = 0;

  function draw() {
    box.replaceChildren(...photos.map(photo => {
      const tile = element("div", "", "photo");
      const link = element("a");
      const image = element("img");
      image.src = link.href = photo.address;
      image.alt = "Photo";
      link.target = "_blank";
      link.rel = "noopener";
      link.append(image);
      tile.append(link, button("Remove", () => {
        photos.splice(photos.indexOf(photo), 1);
        draw();
        changed();
      }));
      return tile;
    }));
  }

  root.querySelector(".add-photo").onclick = () => input.click();
  input.onchange = async () => {
    const files = [...input.files];
    input.value = "";
    const failed = [];
    say("");
    pending++;
    changed();
    for (const file of files) {
      try {
        const blob = await shrink(file);
        photos.push({ blob, address: URL.createObjectURL(blob) });
        draw();
      } catch {
        failed.push(file.name);
      }
    }
    pending--;
    if (failed.length) say(`Can't open ${failed.join(", ")}.`);
    changed();
  };
  draw();
  return { busy: () => pending > 0 };
}

const release = photos => { for (const photo of photos) if (photo.blob) URL.revokeObjectURL(photo.address); };

// tools: what app.js does for the pages
export function makeNotes({ get, post, upload, load, sendWaiting, showError, showUndo, showMessage, topicName, placeOf, showTopic, showReview, showMarks }) {
  let notes = [];
  let areas = [];
  let belongs = {}; // note id -> what belongs to it, and how it was closed
  const cards = new Map(); // note id -> card
  const titleOf = id => notes.find(note => note.id === id)?.title;

  async function change(note, changes, after) {
    const { unseen = [], cleans = [0, 0] } = belongs[note.id] ?? {};
    const closes = changes.state === "done" && note.state !== "done";
    if (closes && unseen.length && !confirm(`You haven't judged this yet:\n${unseen.map(text => `- ${text}`).join("\n")}\n\nClose “${note.title}” anyway? You can open it again later.`)) return;
    const { id } = await post("/api/note/change", { number: note.id, changes });
    after?.();
    showError("");
    const cleaned = closes ? [cleans[0] && `${cleans[0]} ${cleans[0] === 1 ? "round" : "rounds"} put aside`, cleans[1] && `${cleans[1]} ${cleans[1] === 1 ? "mark" : "marks"} closed`].filter(Boolean) : [];
    showUndo([`${whatHappened(note, changes)}: ${changes.title ?? note.title}`, ...cleaned].join(" · "), id, "/api/note/undo");
    await load();
  }

  /** Opens a task or phase again, with everything its closing changed. */
  async function reopen(id) {
    try {
      await post("/api/note/reopen", { number: id });
      showError("");
      showMessage(`Open again: ${titleOf(id)}`);
    } catch (problem) {
      showError(`Not saved: ${problem.message}`);
    }
    await load();
  }

  // What an agent says he wrote, and what he hadn't judged. Null if he closed it himself without anything left
  function closedText(id) {
    const closed = belongs[id]?.closed;
    if (!closed) return null;
    const place = closed.place?.replace(/^his /, "your ").replace("what he wrote", "what you wrote");
    return [
      closed.words && `${closed.who[0].toUpperCase()}${closed.who.slice(1)} closed this and says you wrote: “${closed.words}” (${place ? `found in ${place}` : "not found in the tracker"})`,
      closed.unseen.length && `Not judged when it closed: ${closed.unseen.join("; ")}`,
    ].filter(Boolean).join("\n") || null;
  }

  // ---------- One entry ----------

  // Cards are kept and updated, not rebuilt, so a refresh never eats a typed answer.
  function makeCard() {
    const card = element("article", "", "card note");
    const opener = button("", () => openNote(note.id), "open");
    const title = element("span", "", "name");
    const meta = element("span", "", "info");
    const text = element("span", "", "excerpt");
    const need = element("div", "", "need");
    const said = element("div", "", "said");
    const form = element("form", "", "answering");
    const field = element("textarea");
    const save = element("button", "Save", "primary");
    const actions = element("div", "", "row");
    let note = null;
    let shown = null; // Which buttons were made
    let place = null; // The list the card is in
    let busy = false;

    opener.append(title, meta, text);
    field.maxLength = 20000;
    form.hidden = true;
    form.append(field, save);
    card.append(opener, need, said, form, actions);

    // Only a question needs words: "Send back" may be saved with an empty box
    function drawBusy() {
      for (const other of actions.children) other.disabled = busy;
      save.disabled = busy || note.kind === "question" && !field.value.trim();
    }

    function toggleForm(start) {
      form.hidden = !form.hidden;
      if (form.hidden) return;
      if (!field.value) field.value = start;
      drawBusy();
      field.focus();
    }

    function closeForm() {
      form.hidden = true;
      field.value = "";
    }

    async function act(changes, after) {
      if (busy) return;
      busy = true;
      drawBusy();
      try {
        await change(note, changes, after);
      } catch (problem) {
        showError(`Not done: ${problem.message}`);
      } finally {
        busy = false;
        drawBusy();
      }
    }

    field.oninput = drawBusy;
    form.onsubmit = event => {
      event.preventDefault();
      const written = field.value.trim() ? { answer: field.value } : null;
      if (note.kind !== "question") act({ ...written, state: note.kind === "phase" ? "doing" : "todo" }, closeForm);
      else if (written) act({ ...written, state: "answered" }, closeForm);
    };

    const to = (label, changes) => button(label, () => act(changes));
    function makeActions(place) {
      const { kind } = note;
      if ((place === "waiting" || place === "questions") && kind === "question") {
        // It starts with what was saved while the question stayed open
        return [button("Answer", () => toggleForm(note.answer ?? ""))];
      }
      if (kind === "milestone") return [];
      if (place === "waiting") {
        return [button("Done", () => {
          const written = field.value.trim() ? { answer: field.value } : null;
          if (kind !== "phase" || signedOff(note.title)) act({ ...written, state: "done" }, closeForm);
        }), button("Send back", () => toggleForm(""))];
      }
      if (place === "doing") return [to("Done", { state: "done" }), to("Back to to-do", { state: "todo" })];
      if (RANK.includes(place)) return [to("Start", { state: "doing" }), to("Done", { state: "done" })];
      if (place === "proposed") return [to("Yes", { state: "open" }), to("Make it a task", { kind: "task" }), to("No", { state: "dropped" })];
      if (place === "open") return [to("Make it a task", { kind: "task" }), to("Drop", { state: "dropped" })];
      if (place === "done" && kind === "task") return [button("Open again", () => reopen(note.id))];
      if (place === "dropped") return [to("Bring back", { state: kind === "task" ? "todo" : "open" })];
      return [];
    }

    function update(newNote, newPlace) {
      note = newNote;
      place = newPlace;
      const finished = (place === "done" || place === "dropped") && note.finished;
      title.textContent = note.title;
      meta.textContent = [
        note.area,
        note.kind === "task" && PRIORITIES[note.priority],
        note.kind === "question" && "question",
        note.kind === "milestone" && "milestone",
        note.kind === "phase" && "phase",
        note.milestone !== null && titleOf(note.milestone),
        note.idea_of && (note.idea_of === "user" ? "your idea" : "idea of an agent"),
        finished && day(note.finished),
        finished && note.finished_by && (note.finished_by === "import" ? "from your old notes" : `by ${who(note.finished_by)}`),
      ].filter(Boolean).join(" · ");
      text.textContent = note.text;
      text.hidden = !note.text;
      need.textContent = note.need ?? "";
      need.hidden = place !== "waiting" || !note.need;
      const answer = note.answer && `${["task", "phase"].includes(note.kind) ? "You said" : "Answer"}: ${note.answer}`;
      said.textContent = [answer, place === "done" && closedText(note.id)].filter(Boolean).join("\n");
      said.hidden = !said.textContent;
      const wanted = `${place} ${note.kind}`;
      if (shown !== wanted) {
        shown = wanted;
        const label = note.kind === "question" ? "Your answer" : "What should they know?";
        field.placeholder = label;
        field.setAttribute("aria-label", label);
        // "What should they know?" belongs to a waiting card only
        if (note.kind !== "question" && place !== "waiting") form.hidden = true;
        actions.replaceChildren(...makeActions(place));
      }
      drawBusy();
    }

    return {
      element: card, update,
      place: () => place,
      typing: () => !form.hidden && (document.activeElement === field || field.value !== ""),
    };
  }

  // ---------- The two pages ----------

  const pages = {};

  function makePage(root, sections) {
    const unsent = element("div", "", "unsent");
    const chips = element("div", "", "chips");
    const search = element("input");
    const empty = element("p", "", "empty");
    const page = { root, unsent, chips, search, empty, area: null, parts: {} };

    chips.setAttribute("aria-label", "Area");
    search.type = "search";
    search.placeholder = "Search";
    search.setAttribute("aria-label", "Search");
    search.oninput = () => draw(page.name, page.toReview);
    root.append(unsent, chips, search);
    for (const { key, title, fold, groups } of sections) {
      const box = element(fold ? "details" : "section");
      const count = element("span", "", "count");
      const heading = element(fold ? "summary" : "h2", title);
      heading.append(count);
      // This one shows its number in brackets
      const number = key === "questions" ? size => `(${size})` : size => size || "";
      box.append(heading);
      const lists = (groups ?? [[key]]).map(([place, label]) => {
        const group = element("div");
        const list = element("div", "", "entries");
        if (label) group.append(element("h3", label));
        group.append(list);
        box.append(group);
        return { place, group, list };
      });
      page.parts[key] = { box, count, number, lists };
      root.append(box);
    }
    root.append(empty);

    // The box for what only this device has
    const heading = element("strong");
    const list = element("div", "", "entries");
    const again = button("Try again", async () => {
      again.disabled = true;
      try {
        await sendWaiting();
      } finally {
        again.disabled = false;
      }
    });
    unsent.append(heading, list, again);
    page.drawUnsent = () => {
      const waiting = waitingNotes();
      unsent.hidden = !waiting.length;
      heading.textContent = waiting.length === 1
        ? "1 note is not sent yet. It is only on this device."
        : `${waiting.length} notes are not sent yet. They are only on this device.`;
      const known = new Map([...list.children].map(row => [row.dataset.key, row]));
      arrange(list, waiting.map(entry => {
        let row = known.get(entry.key);
        if (!row) {
          row = element("div", "", "waiting-note");
          row.dataset.key = entry.key;
          row.append(element("span", entry.text.trim().split("\n")[0]), button("Throw away", () => {
            if (confirm("Really throw it away?")) dropNote(entry.key);
          }), element("div", "", "updated"));
        }
        row.lastChild.textContent = entry.problem ?? "";
        row.lastChild.hidden = !entry.problem;
        return row;
      }));
    };
    return page;
  }

  pages.tasks = makePage($("#page-tasks"), [
    { key: "waiting", title: "Waiting for you" },
    { key: "doing", title: "Doing" },
    { key: "todo", title: "To do", groups: Object.entries(PRIORITIES) },
    { key: "questions", title: "Open questions", fold: true },
    { key: "done", title: "Done", fold: true },
    { key: "dropped", title: "Dropped", fold: true },
  ]);
  pages.ideas = makePage($("#page-ideas"), [
    { key: "proposed", title: "Proposed by agents" },
    { key: "open", title: "Open" },
    { key: "dropped", title: "Dropped", fold: true },
  ]);
  const reviewLine = button("", showReview, "review-line");
  pages.tasks.parts.waiting.box.append(reviewLine);

  // What waits for him, in the order the tasks page and Home show it
  const waiting = () => notes.filter(isWaiting).sort((a, b) => (a.kind === "question") - (b.kind === "question") || byPriority(a, b));

  // Which notes belong where, in their order
  function sorted(name) {
    const of = (test, order) => notes.filter(test).sort(order);
    if (name === "ideas") {
      return {
        proposed: of(note => note.kind === "idea" && note.state === "proposed", byAge),
        open: of(note => note.kind === "idea" && note.state === "open", byAge),
        dropped: of(note => note.kind === "idea" && note.state === "dropped", byFinish),
      };
    }
    const task = state => note => note.kind === "task" && note.state === state;
    const todo = of(task("todo"), byPriority);
    return {
      waiting: waiting(),
      doing: of(task("doing"), byPriority),
      ...Object.fromEntries(RANK.map(priority => [priority, todo.filter(note => note.priority === priority)])),
      questions: of(note => note.kind === "question" && note.state === "open" && !isWaiting(note), byPriority),
      done: of(note => task("done")(note) || note.kind === "question" && note.state === "answered", byFinish),
      dropped: of(note => ["task", "question"].includes(note.kind) && note.state === "dropped", byFinish),
    };
  }

  // Draws "tasks" or "ideas". toReview: how many topics wait for a verdict.
  function draw(name, toReview) {
    const page = pages[name];
    if (!page) return;
    Object.assign(page, { name, toReview });
    const { root, search } = page;

    const focus = root.contains(document.activeElement) ? document.activeElement : null;
    const selection = focus?.matches("textarea") && [focus.selectionStart, focus.selectionEnd];
    // What the user looks at stays where it is on the screen
    const top = $("header").offsetHeight;
    const anchors = (scrollY > 0 || focus?.matches("textarea") ? [...root.querySelectorAll(".card")] : [])
      .map(card => ({ card, parent: card.parentNode, box: card.getBoundingClientRect() }))
      .filter(({ box }) => box.bottom > top)
      .sort((a, b) => b.card.contains(focus) - a.card.contains(focus));

    page.drawUnsent();
    drawChips(page.chips, [[null, "All"], ...areas.map(area => [area, area])], page.area, area => {
      page.area = area;
      draw(name, page.toReview);
    });

    const existing = new Set(notes.map(note => note.id));
    for (const id of cards.keys()) if (!existing.has(id)) cards.delete(id);
    const words = search.value.trim().toLowerCase();
    const wanted = note => (page.area === null || note.area === page.area)
      && (!words || [note.title, note.text, note.need, note.answer].join("\n").toLowerCase().includes(words));
    const lists = sorted(name);
    // A card with a half typed answer stays where it is, even if the question was changed meanwhile
    const held = name === "tasks" ? notes.filter(note => cards.get(note.id)?.typing()) : [];
    for (const note of held) {
      const place = cards.get(note.id).place();
      if (lists[place].includes(note)) continue;
      for (const key of Object.keys(lists)) lists[key] = lists[key].filter(other => other !== note);
      lists[place].push(note);
    }

    let shown = 0;
    for (const [key, part] of Object.entries(page.parts)) {
      let size = 0;
      for (const { place, group, list } of part.lists) {
        const entries = lists[place].filter(note => held.includes(note) || wanted(note));
        arrange(list, entries.map(note => {
          let card = cards.get(note.id);
          if (!card) cards.set(note.id, card = makeCard());
          card.update(note, place);
          return card.element;
        }));
        group.hidden = !entries.length;
        size += entries.length;
      }
      const line = key === "waiting" && toReview > 0;
      part.count.textContent = part.number(size);
      part.box.hidden = !size && !line;
      shown += size + line;
    }
    reviewLine.hidden = !toReview;
    reviewLine.textContent = toReviewText(toReview);
    page.empty.hidden = shown > 0;
    page.empty.textContent = words || page.area !== null ? "Nothing here matches." : "Nothing here.";

    if (focus?.isConnected && document.activeElement !== focus) {
      focus.focus({ preventScroll: true });
      if (selection) focus.setSelectionRange(...selection);
    }
    const anchor = anchors.find(({ card, parent }) => card.parentNode === parent);
    if (anchor) scrollBy(0, anchor.card.getBoundingClientRect().top - anchor.box.top);
  }

  // The open notes about one review topic, for its card
  function fillTopic(box, topic, rounds) {
    const madeFor = note => belongs[note.id]?.rounds.some(round => rounds.includes(round)) && !["done", "dropped"].includes(note.state);
    const about = notes.filter(note => note.topic === topic && isOpen(note) || madeFor(note)).sort(byPriority);
    const known = new Map([...box.children].map(link => [link.dataset.id, link]));
    arrange(box, about.map(note => {
      let link = known.get(String(note.id));
      if (!link) {
        link = button("", () => openNote(note.id));
        link.dataset.id = note.id;
      }
      link.textContent = note.title;
      return link;
    }));
    box.hidden = !about.length;
  }

  /** Says which open task or phase a round was made for. */
  function showTasks(round, name) {
    const body = element("div", "", "choices");
    openSheet(`What was ${name} made for?`).append(body);
    const draw = () => {
      const open = notes.filter(note => ["task", "phase"].includes(note.kind) && !["done", "dropped"].includes(note.state)).sort((a, b) => (a.kind === "phase") - (b.kind === "phase") || byPriority(a, b));
      body.replaceChildren(...open.length ? open.map(note => {
        const linked = belongs[note.id]?.rounds.includes(round) ?? false;
        const row = button(note.title, async () => {
          row.disabled = true;
          try {
            await post(linked ? "/api/unlink" : "/api/link", linked ? { note: note.id, kind: "round", target: round } : { note: note.id, rounds: [round] });
            await load();
            draw();
          } catch (problem) {
            row.disabled = false;
            showError(`Not saved: ${problem.message}`);
          }
        });
        row.setAttribute("aria-pressed", linked);
        return row;
      }) : [element("p", "There is no open task.")]);
    };
    draw();
  }

  // ---------- The "+" dialog ----------

  const add = $("#add");
  const field = add.querySelector("textarea");
  const addSave = add.querySelector("[data-save]");
  const addCancel = add.querySelector("[data-cancel]");
  const kinds = [...add.querySelectorAll("[data-kind]")];
  const priorities = [...add.querySelectorAll("[data-priority]")];
  let entry = null; // { topic, kind, area, priority, photos, picker, saving }

  function drawAdd() {
    for (const other of kinds) other.setAttribute("aria-pressed", other.dataset.kind === entry.kind);
    for (const other of priorities) other.setAttribute("aria-pressed", other.dataset.priority === entry.priority);
    add.querySelector(".priority").hidden = entry.kind !== "task";
    drawChips(add.querySelector(".chips"), areas.map(area => [area, area]), entry.area, area => {
      entry.area = entry.area === area ? null : area;
      if (entry.area) localStorage.setItem(AREA_KEY, entry.area);
      else localStorage.removeItem(AREA_KEY);
      drawAdd();
    });
    addSave.disabled = entry.saving || entry.picker.busy() || !field.value.trim();
    addCancel.disabled = entry.saving;
  }

  function openAdd(topic) {
    if (add.open) return;
    const area = localStorage.getItem(AREA_KEY);
    const opened = entry = { topic: topic?.id, kind: "idea", area: areas.includes(area) ? area : null, priority: "next", photos: [], saving: false };
    // A new input every time: photos still being shrunk for an earlier opening go nowhere
    const picking = add.querySelector(".picking");
    const fresh = picking.cloneNode(true);
    picking.replaceWith(fresh);
    entry.picker = makePhotos(fresh, entry.photos, text => { if (entry === opened) showProblem(add, text); }, () => { if (entry === opened) drawAdd(); });
    field.value = localStorage.getItem(TEXT_KEY) ?? "";
    add.querySelector(".about").textContent = topic ? `About ${topic.name}` : "";
    add.querySelector(".about").hidden = !topic;
    showProblem(add, "");
    drawAdd();
    add.showModal();
    field.focus();
  }

  function keepText() {
    if (field.value) localStorage.setItem(TEXT_KEY, field.value);
    else localStorage.removeItem(TEXT_KEY);
  }

  async function saveNew() {
    if (addSave.disabled) return;
    const saving = entry;
    const { topic, kind, area, priority, photos } = saving;
    saving.saving = true;
    showProblem(add, "");
    drawAdd();
    // Gone before sending: closing the page meanwhile must not offer it a second time
    localStorage.removeItem(TEXT_KEY);
    let sent;
    try {
      sent = await addNote({ text: field.value, kind, area, priority: kind === "task" ? priority : undefined, topic },
        photos.map(photo => photo.blob));
    } catch (problem) {
      keepText();
      saving.saving = false;
      showProblem(add, `Not saved: ${problem.message}`);
      drawAdd();
      return;
    }
    // Not a dialog that was opened again meanwhile
    if (entry === saving) {
      field.value = "";
      add.close();
    }
    showMessage(sent ? "Saved" : "Saved on this device. It is sent when the connection is back.");
    await load();
  }

  field.oninput = () => {
    keepText();
    drawAdd();
  };
  for (const other of kinds) other.onclick = () => { entry.kind = other.dataset.kind; drawAdd(); };
  for (const other of priorities) other.onclick = () => { entry.priority = other.dataset.priority; drawAdd(); };
  addSave.onclick = saveNew;
  addCancel.onclick = () => add.close();
  add.oncancel = event => { if (entry.saving) event.preventDefault(); };
  add.onclose = () => release(entry.photos);
  add.onkeydown = event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      saveNew();
    }
  };
  // A tap next to the dialog closes it. Selecting text and letting go outside doesn't.
  const outside = event => {
    const box = add.getBoundingClientRect();
    return event.target === add && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom);
  };
  let pressedOutside = false;
  add.onpointerdown = event => { pressedOutside = outside(event); };
  add.onclick = event => { if (pressedOutside && outside(event) && !entry.saving) add.close(); };

  // ---------- The edit dialog ----------

  const edit = $("#edit");
  const editSave = edit.querySelector("[data-save]");
  const editDrop = edit.querySelector("[data-drop]");
  let editing = null; // { save(extra), drawButtons(), photos }

  function openNote(id) {
    const note = notes.find(other => other.id === id);
    if (!note) return;
    const form = $("#note-form").content.cloneNode(true).firstElementChild;
    const find = selector => form.querySelector(selector);
    const { title, text, kind, area, priority, need, answer } = form.elements;
    const decision = note.kind === "decision";
    // These keep their kind
    const fixed = decision || ["milestone", "phase"].includes(note.kind);
    const photos = note.photos.map(name => ({ name, address: `/photo/${name}` }));
    let busy = false;

    title.value = note.title;
    text.value = note.text;
    if (fixed) kind.add(new Option(KINDS[note.kind], note.kind));
    kind.value = note.kind;
    find(".kind").hidden = fixed;
    priority.closest("label").hidden = decision || note.kind === "phase";
    const names = note.area && !areas.includes(note.area) ? [...areas, note.area] : areas;
    area.replaceChildren(new Option("None", ""), ...names.map(name => new Option(name, name)));
    area.value = note.area ?? "";
    priority.value = note.priority;
    need.value = note.need ?? "";
    answer.value = note.answer ?? "";

    function showFields() {
      find(".need").hidden = !["task", "milestone", "phase"].includes(kind.value);
      find(".answer").hidden = kind.value !== "question";
      drawButtons();
    }
    // As the fields show it at first, so only what was changed is sent
    const read = () => ({ title: title.value, text: text.value, kind: kind.value, area: area.value, priority: priority.value, need: need.value, answer: answer.value });
    const before = read();
    const answers = () => note.state === "open" && kind.value === "question" && answer.value.trim() && answer.value !== before.answer;

    const drawButtons = () => {
      if (editing !== own) return;
      editSave.textContent = answers() ? "Save answer" : "Save";
      editSave.disabled = editDrop.disabled = busy || picker.busy();
    };

    async function save(extra) {
      if (busy || picker.busy() || !form.reportValidity()) return;
      busy = true;
      drawButtons();
      showProblem(edit, "");
      try {
        const now = read();
        const changes = { ...Object.fromEntries(Object.entries(now).filter(([name, value]) => value !== before[name])), ...extra };
        if (!["task", "milestone", "phase"].includes(now.kind)) delete changes.need;
        if (now.kind !== "question") delete changes.answer;
        if (answers()) changes.state ??= "answered";
        if (changes.area === "") changes.area = null;
        for (const photo of photos) photo.name ??= (await upload(photo.blob)).name;
        const kept = photos.map(photo => photo.name);
        if (kept.join() !== note.photos.join()) changes.photos = kept;
        const close = () => { if (editing === own) edit.close(); };
        if (Object.keys(changes).length) await change(note, changes, close);
        else close();
      } catch (problem) {
        if (editing === own) showProblem(edit, `Not saved: ${problem.message}`);
        else showError(`Not saved: ${problem.message}`);
      } finally {
        busy = false;
        drawButtons();
      }
    }
    const own = {
      save, drawButtons, photos,
      drop: { state: decision ? "replaced" : "dropped" },
      changed: () => JSON.stringify(read()) !== JSON.stringify(before) || photos.map(photo => photo.name).join() !== note.photos.join(),
    };
    form.onsubmit = event => {
      event.preventDefault();
      save();
    };
    kind.onchange = showFields;
    answer.oninput = drawButtons;

    const topic = note.topic === null ? null : topicName(note.topic);
    find(".topic").hidden = !topic;
    find(".topic").textContent = `Review: ${topic}`;
    find(".topic").onclick = () => {
      if (!mayClose()) return;
      edit.close();
      showTopic(note.topic);
    };

    const closed = find(".closed");
    const told = note.state === "done" && ["task", "phase"].includes(note.kind) ? closedText(note.id) : null;
    closed.hidden = note.state !== "done" || !belongs[note.id]?.closed;
    closed.replaceChildren(...told ? [element("p", told)] : [], button("Open again", () => {
      if (!mayClose()) return;
      edit.close();
      reopen(note.id);
    }));
    function drawBelongs() {
      const { rounds = [], marks = [] } = belongs[note.id] ?? {};
      const row = (label, open, kind, target) => {
        const line = element("div", "", "row");
        line.append(button(label, () => { if (mayClose()) { edit.close(); open(); } }, "grow"), button("Remove", async () => {
          try {
            await post("/api/unlink", { note: note.id, kind, target });
            await load();
            drawBelongs();
          } catch (problem) {
            showProblem(edit, `Not saved: ${problem.message}`);
          }
        }));
        return line;
      };
      const known = rounds.map(id => [id, placeOf(id)]).filter(([, place]) => place);
      const box = find(".belongs");
      box.hidden = !known.length && !marks.length;
      box.replaceChildren(element("h3", "Belongs to it"), ...known.map(([id, { topic, text }]) => row(text, () => showTopic(topic), "round", id)),
        ...marks.map(id => row(`Mark ${id}`, () => showMarks(), "mark", id)));
    }
    drawBelongs();

    const history = find("details");
    history.ontoggle = async () => {
      if (!history.open) return;
      const log = find(".log");
      try {
        const lines = await get(`/api/note/log?number=${note.id}`);
        log.replaceChildren(...lines.map(historyLine));
      } catch (problem) {
        log.textContent = `Can't load it: ${problem.message}`;
      }
    };

    if (editing) release(editing.photos);
    editing = own;
    const picker = makePhotos(form, photos, message => { if (editing === own) showProblem(edit, message); }, drawButtons);
    edit.querySelector("h2").textContent = KINDS[note.kind] ?? "Note";
    editDrop.textContent = decision ? "No longer true" : "Drop";
    editDrop.hidden = note.state === own.drop.state;
    showProblem(edit, "");
    edit.querySelector(".body").replaceWith(form);
    showFields();
    if (!edit.open) edit.showModal();
  }

  function historyLine({ at, who: name, new: written, changed }) {
    const line = element("div", "", "line");
    line.append(element("div", `${day(at)} · ${who(name)}${written ? " · written" : ""}`, "info"));
    if (!written) {
      for (const [field, value] of Object.entries(changed)) line.append(element("p", `${field}: ${STATES[value] ?? value ?? "(empty)"}`));
    }
    return line;
  }

  editSave.onclick = () => editing.save();
  editDrop.onclick = () => editing.save(editing.drop);
  const mayClose = () => !editing.changed() || confirm("Throw away what you changed?");
  edit.querySelector("[data-close]").onclick = () => { if (mayClose()) edit.close(); };
  edit.oncancel = event => { if (!mayClose()) event.preventDefault(); };

  return {
    // The newest data from the server
    set(all) {
      notes = all.notes;
      belongs = all.belongs;
      areas = all.areas;
    },
    draw,
    waiting,
    change,
    fillTopic,
    showTasks,
    reopen,
    openAdd,
    openNote,
  };
}
