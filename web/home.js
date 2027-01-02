// The Home, Project and Timeline pages. Used by app.js, which does the loading and the requests.
// Notes are opened and changed through notes.js. A refresh keeps what is on screen and only changes what differs.
import { byAgent, copyText, day, showCopy, showHistory, VERDICTS } from "/dialogs.js";
import { arrange, button, byPosition, drawChips, element, signedOff, STATES, toReviewText } from "/notes.js";

const $ = selector => document.querySelector(selector);
const HOME_WAITING = 4;
const HOME_PHASES = 6;
const HOME_LINES = 4; // Besides the reports
const DAY_LINES = 12; // A busier day shows its most important lines, the others after a tap
const WEIGHT = ["code", "note", "session", "idea", "review"]; // The most important kind of line first
const PHASE_STATES = { planned: "planned", doing: "in work", waiting: "waiting for you", built: "built", done: "done" };
const RUNNING = ["now", "waiting", "next"]; // The first of them is the next milestone on Home
const ACTIONS = { // The buttons of a milestone: [label, new state]
  planned: [["Start", "now"]],
  next: [["Start", "now"], ["Back to planned", "planned"]],
  now: [["Done", "done"], ["Back to planned", "planned"]],
  waiting: [["Start", "now"], ["Done", "done"], ["Back to planned", "planned"]],
  done: [["Back to planned", "planned"]],
};
const FILTERS = [["all", "All"], ["art", "Art"], ["music", "Music"], ["tasks", "Tasks"], ["code", "Code"]];
const FITS = {
  all: () => true,
  art: line => line.area === "art",
  music: line => line.area === "music" || line.area === "effects",
  tasks: line => ["note", "session", "idea"].includes(line.kind),
  code: line => line.kind === "code",
};
// A newer server can send kinds this page doesn't know
const known = line => WEIGHT.includes(line.kind);

const byPlan = (a, b) => byPosition(a, b) || a.created - b.created;
// A phase is also finished when it is built and there is nothing to test
const finished = part => part.state === "done" || part.state === "built";
const plural = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`;

// ---------- Days. The timeline names them "2027-01-01". ----------

function dayName(back = 0) {
  const date = new Date();
  date.setDate(date.getDate() - back);
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(part => String(part).padStart(2, "0")).join("-");
}

function dateOf(name) {
  const [year, month, date] = name.split("-").map(Number);
  return new Date(year, month - 1, date);
}

const near = name => name === dayName() ? "Today" : name === dayName(1) ? "Yesterday" : null;
const shortDay = name => near(name) ?? day(dateOf(name) / 1000);

function longDay(name) {
  if (near(name)) return near(name);
  const date = dateOf(name);
  const year = date.getFullYear() === new Date().getFullYear() ? "" : ` ${date.getFullYear()}`;
  return `${date.toLocaleDateString("en-GB", { weekday: "short" })} ${day(date / 1000)}${year}`;
}

// ---------- Timeline lines in plain words ----------

function noteWords({ type, state, added }) {
  if (state === "dropped") return "Dropped";
  if (type === "phase") {
    return { doing: "Phase started", waiting: "Waiting for you", built: "Phase built", done: "Phase done" }[state]
      ?? (added ? "Phase added" : "Phase back to planned");
  }
  if (state === "waiting") return "Waiting for you";
  if (type === "task") return { doing: "Task started", done: "Task done" }[state] ?? (added ? "Task added" : "Task back to to-do");
  if (type === "question") return state === "answered" ? "Question answered" : added ? "Question added" : "Question open again";
  if (type === "decision") return state === "replaced" ? "No longer true" : added ? "Decided" : "Decision back";
  return { done: "Milestone done", now: "Milestone started" }[state]
    ?? (added ? "Milestone added" : state === "next" ? "Milestone next" : "Milestone back to planned");
}

function reviewWords({ title, verdicts, comments, marks, fixed, wrong, arrived, changed }) {
  const parts = verdicts.map(({ round, rating, version, others }) => {
    const more = [version, others && `${plural(others, "file")} judged differently`].filter(Boolean).join(", ");
    return `round ${round} ${VERDICTS[rating].toLowerCase()}${more ? ` (${more})` : ""}`;
  });
  if (comments) parts.push(plural(comments, "comment"));
  if (marks) parts.push(plural(marks, "mark"));
  if (fixed) parts.push(`${plural(fixed, "mark")} fixed`);
  if (wrong) parts.push(`${plural(wrong, "mark")} still wrong`);
  if (arrived) parts.push(plural(arrived, "new file"));
  if (changed) parts.push(`${plural(changed, "file")} reworked`);
  return `${title}: ${parts.join(", ")}`;
}

function words(line) {
  if (line.kind === "review") return reviewWords(line);
  if (line.kind === "note") return `${noteWords(line)}: ${line.title}${line.who === "user" ? "" : ` · by ${line.who}`}${line.words ? `, who says you wrote: “${line.words}”` : ""}`;
  if (line.kind === "session") return byAgent(line.who, line.did);
  if (line.kind === "idea") return line.ideas.length === 1 ? `1 new idea: ${line.ideas[0].title}` : `${line.ideas.length} new ideas`;
  return line.title === null ? `${plural(line.commits, "commit")} on the main branch` : `Merged: ${line.title} (${plural(line.commits, "commit")})`;
}

// What stays the same line after a refresh
function lineKey(line, name) {
  const which = { review: line.topic, note: line.note, session: line.id, idea: line.ideas?.length > 1, code: line.commit }[line.kind];
  return `${line.kind} ${which} ${name}`;
}

// ---------- Drawing ----------

function write(target, text) {
  if (target.textContent !== text) target.textContent = text;
}

// "Label: value", or nothing at all without a value
function labelled(target, label, value) {
  write(target, value ? `${label}: ${value}` : "");
  target.hidden = !value;
}

// Rows are kept by their key, so a refresh doesn't take the focus or close a fold
function keyed(parent, entries, keyOf, make, update) {
  const known = new Map([...parent.children].map(child => [child.dataset.key, child]));
  arrange(parent, entries.map(entry => {
    const key = String(keyOf(entry));
    let made = known.get(key);
    if (!made) {
      made = make(entry);
      made.dataset.key = key;
    }
    update(made, entry);
    return made;
  }));
}

// An element with one empty span for each class
function holder(tag, kind, ...spans) {
  const made = element(tag, "", kind);
  if (tag === "button") made.type = "button";
  made.append(...spans.map(span => element("span", "", span)));
  return made;
}

// What the user looks at stays where it is on the screen
function steady(root, draw) {
  const top = $("header").offsetHeight;
  const anchors = (scrollY > 0 ? [...root.querySelectorAll(".held")] : [])
    .map(row => ({ row, box: row.getBoundingClientRect() }))
    .filter(({ box }) => box.bottom > top);
  draw();
  const anchor = anchors.find(({ row }) => row.isConnected);
  if (anchor) scrollBy(0, anchor.row.getBoundingClientRect().top - anchor.box.top);
}

// tools: what app.js does for the pages. notes: what makeNotes returned.
export function makeHome({ get, notes, showError, showMessage, showReview, showMarks, openPage }) {
  let data = null; // /api/all
  let seen = null; // Its lists and notes as text, to know when the timeline can have changed
  let timeline = null; // { days, more }
  let problem = ""; // Why the timeline couldn't be loaded
  let page = null;
  let toReview = 0;
  let filter = "all";
  const unfolded = new Set(); // Busy days that are shown completely
  const busy = new Set(); // Milestones with a request on its way

  function link(label, hash, kind = "") {
    const made = element("a", label, `link ${kind}`);
    made.href = `#${hash}`;
    made.onclick = event => {
      event.preventDefault();
      openPage(hash);
    };
    return made;
  }

  // A heading with a link beside it, and the rows below
  function block(root, kind, title, more) {
    const box = element("section", "", kind);
    const heading = element("div", "", "heading");
    const rows = element("div", "", "rows");
    heading.append(element("h2", title), more);
    box.append(heading, rows);
    root.append(box);
    return { box, rows };
  }

  // ---------- Home ----------

  const allWaiting = link("", "tasks");
  allWaiting.hidden = true;
  const waiting = block($("#page-home"), "waiting", "Waiting for you", allWaiting);
  const nothing = element("p", "Nothing waits for you.", "info");
  nothing.hidden = true;
  waiting.box.append(nothing);
  const milestone = block($("#page-home"), "milestone", "Next milestone", link("Project", "project"));
  const homePhases = element("div", "", "rows");
  milestone.box.append(homePhases);
  const happened = block($("#page-home"), "happened", "What happened last", link("Timeline", "timeline"));
  const unreported = element("div", "", "info");
  unreported.hidden = true;
  happened.box.insertBefore(unreported, happened.rows);

  const brief = element("div", "", "row brief");
  const copy = button("Copy for agent", copyBrief);
  brief.append(copy);
  happened.box.append(brief);

  const copied = () => showMessage("Copied. Paste it into the chat with your agent.");

  async function copyBrief() {
    copy.disabled = true;
    try {
      const { text } = await get("/api/brief");
      showError("");
      // Some browsers only copy right after a tap, and the server took a while
      if (await copyText(text, document.body)) copied();
      else showCopy(text, copied);
    } catch (error) {
      showError(`Not copied: ${error.message}`);
    } finally {
      copy.disabled = false;
    }
  }

  const milestones = () => data.notes.filter(note => note.kind === "milestone").sort(byPlan);
  const tasksOf = id => data.notes.filter(note => note.kind === "task" && note.milestone === id && note.state !== "dropped");

  const phasesOf = id => data.notes.filter(note => note.kind === "phase" && note.milestone === id && note.state !== "dropped").sort(byPlan);
  // The phase that is worked on, in a milestone that is running or next
  const currentPhase = (note, phases) => RUNNING.includes(note.state) ? phases.find(phase => !finished(phase)) : undefined;

  // Counts the phases, or the tasks of a milestone without phases
  function progress(id) {
    const phases = phasesOf(id);
    const parts = phases.length ? phases : tasksOf(id);
    const word = phases.length ? "phase" : "task";
    return parts.length ? `${parts.filter(finished).length} of ${plural(parts.length, word)} done` : "";
  }

  const makePhase = kind => holder("button", "item split held", kind, "info");

  function updatePhase(made, phase, current) {
    write(made.firstChild, phase.title);
    write(made.lastChild, PHASE_STATES[phase.state] ?? phase.state);
    made.classList.toggle("finished", finished(phase));
    made.classList.toggle("current", phase === current);
    made.onclick = () => notes.openNote(phase.id);
  }

  function drawHome() {
    const list = notes.waiting();
    const rows = list.slice(0, HOME_WAITING).map(note => ({
      key: note.id, title: note.title, small: note.need,
      open: note.kind === "question" ? () => openPage("tasks") : () => notes.openNote(note.id),
    }));
    const check = data.open_marks.filter(mark => mark.answer).length;
    if (check) rows.unshift({ key: "marks", title: `${plural(check, "mark")} to check`, small: "Compare what you marked with the new version", open: showMarks });
    if (toReview) rows.unshift({ key: "review", title: toReviewText(toReview), open: () => showReview() });
    keyed(waiting.rows, rows, row => row.key, () => holder("button", "item held", "one-line", "info one-line"), (made, { title, small, open }) => {
      write(made.firstChild, title);
      write(made.lastChild, small ?? "");
      made.lastChild.hidden = !small;
      made.onclick = open;
    });
    nothing.hidden = rows.length > 0;
    allWaiting.hidden = list.length <= HOME_WAITING;
    write(allWaiting, `All ${list.length}`);

    const all = milestones();
    const current = RUNNING.map(state => all.find(note => note.state === state)).find(Boolean);
    keyed(milestone.rows, [current ?? null], note => note?.id, () => holder("div", "item held", "name", "info"), (made, note) => {
      write(made.firstChild, note?.title ?? "No milestone is running or next.");
      const done = note ? progress(note.id) : "";
      write(made.lastChild, done);
      made.lastChild.hidden = !done;
    });
    drawHomePhases(current);
    drawHappened();
  }

  // With too many phases the finished ones are one line, and the last ones are left to the Project page
  function drawHomePhases(note) {
    const phases = note ? phasesOf(note.id) : [];
    const next = note && currentPhase(note, phases);
    const summed = phases.length > HOME_PHASES ? phases.filter(finished).length : 0;
    const listed = summed ? phases.filter(phase => !finished(phase)) : phases;
    const shown = listed.slice(0, summed ? HOME_PHASES - 1 : HOME_PHASES);
    const rest = listed.length - shown.length;
    keyed(homePhases, [summed && "done", ...shown, rest && "more"].filter(Boolean), entry => entry.id ?? entry,
      entry => entry === "done" ? element("div", "", "item info") : entry === "more" ? link("", "project") : makePhase("one-line"),
      (made, entry) => {
        if (entry === "done") write(made, `${summed} done`);
        else if (entry === "more") write(made, `${rest} more`);
        else updatePhase(made, entry, next);
      });
  }

  // An agent closed it with his words: he reads them in full, and one tap opens it again
  function closedLine() {
    const made = holder("div", "short held", "info", "whole");
    made.append(button("Open again", null));
    return made;
  }

  function drawHappened() {
    const missing = timeline?.unreported;
    write(unreported, missing ? `${plural(missing.count, "newer commit")} without a report. Newest: ${missing.newest}` : "");
    unreported.hidden = !missing;

    const reports = (timeline?.reports ?? []).map(report => ({ report }));
    const lines = (timeline?.days ?? [])
      .flatMap(({ day: name, lines }) => lines.filter(line => known(line) && line.kind !== "session").map(line => ({ name, line })))
      .slice(0, HOME_LINES);
    const entries = [...reports, ...lines];
    if (!entries.length) entries.push({ text: timeline ? "Nothing yet." : problem ? `Can't load it: ${problem}` : "Loading…" });
    keyed(happened.rows, entries,
      ({ report, line, name }) => report ? `report ${report.id}` : line ? `${lineKey(line, name)}${line.words ? " closed" : ""}` : "empty",
      ({ report, line }) => report
        ? holder("div", "item held", "info", "excerpt", "info excerpt", "info excerpt")
        : line?.words ? closedLine() : holder("div", "short held", "info", "one-line"),
      (made, { report, line, name, text }) => {
        if (report) {
          const [date, did, problems, next] = made.children;
          write(date, day(report.at));
          write(did, byAgent(report.who, report.did));
          labelled(problems, "Problems", report.problems);
          labelled(next, "Next", report.next);
          return;
        }
        write(made.firstChild, line ? shortDay(name) : "");
        made.firstChild.hidden = !line;
        write(made.children[1], line ? words(line) : text);
        if (made.children[2]) made.children[2].onclick = () => notes.reopen(line.note);
      });
  }

  // ---------- Project ----------

  const project = $("#page-project");

  function part(title, fold) {
    const box = element(fold ? "details" : "section");
    const heading = element(fold ? "summary" : "h3", title);
    const count = element("span", "", "count");
    const list = element("div", "", "entries");
    heading.append(count);
    box.append(heading, list);
    return { box, count, list };
  }

  const running = element("div", "", "entries");
  const planned = part("Planned");
  const later = part("Later", true);
  const done = part("Done", true);
  const noMilestones = element("p", "No milestones yet.", "info");
  noMilestones.hidden = true;
  const decisions = element("section");
  const groups = element("div");
  const replaced = part("No longer true", true);
  const copies = element("div", "Copies to look at. The originals are in the project's own rule files.", "info");
  decisions.append(element("h2", "Decisions"), copies, groups, replaced.box);
  decisions.hidden = true;
  const questions = button("", () => openPage("tasks"), "review-line");
  questions.hidden = true;
  project.append(link("Home", "home", "back"), element("h2", "Milestones"), running, planned.box, later.box, done.box, noMilestones, decisions, questions);

  async function setState(note, state) {
    if (busy.has(note.id)) return;
    if (state === "done" && !signedOff(note.title)) return;
    busy.add(note.id);
    draw(page, toReview);
    try {
      await notes.change(note, { state });
    } catch (error) {
      showError(`Not done: ${error.message}`);
    } finally {
      busy.delete(note.id);
      draw(page, toReview);
    }
  }

  function makeMilestone(fold) {
    const card = element(fold ? "details" : "article", "", fold ? "card fold" : "card");
    const head = holder(fold ? "summary" : "div", "head held", "name", "info");
    const parts = ["said", "need", "rows", "rows", "row"].map(kind => element("div", "", kind));
    card.append(head, ...parts);
    return card;
  }

  function updateMilestone(card, note) {
    const [head, text, need, steps, items, actions] = card.children;
    write(head.firstChild, note.title);
    write(head.lastChild, [{ now: "running", waiting: "waiting for you", next: "next" }[note.state], progress(note.id)].filter(Boolean).join(" · "));
    write(text, note.text);
    text.hidden = !note.text;
    write(need, note.need ?? "");
    need.hidden = !note.need || note.state === "done";
    const phases = phasesOf(note.id);
    const next = currentPhase(note, phases);
    keyed(steps, phases, phase => phase.id, () => makePhase(""), (made, phase) => updatePhase(made, phase, next));
    const open = data.notes.filter(other => other.kind === "question" && other.milestone === note.id && other.state === "open");
    keyed(items, [...tasksOf(note.id).sort(byPlan), ...open.sort(byPlan)], other => other.id,
      () => holder("button", "item split held", "", "info"), (made, other) => {
        write(made.firstChild, other.title);
        write(made.lastChild, other.kind === "question" ? "question" : other.state === "waiting" ? "waiting for you" : STATES[other.state] ?? other.state);
        made.onclick = () => notes.openNote(other.id);
      });
    keyed(actions, ACTIONS[note.state], ([label]) => label, () => button(""), (made, [label, state]) => {
      write(made, label);
      made.disabled = busy.has(note.id);
      made.onclick = () => setState(note, state);
    });
  }

  function decisionRows(parent, list) {
    keyed(parent, list, note => note.id, () => holder("button", "item held", "name", "said", "info"), (made, note) => {
      const [title, text, source] = made.children;
      write(title, note.title);
      write(text, note.text);
      text.hidden = !note.text;
      write(source, note.source ?? "");
      source.hidden = !note.source;
      made.onclick = () => notes.openNote(note.id);
    });
  }

  function drawProject() {
    const all = milestones();
    const waits = note => note.state === "planned" && note.priority === "later";
    keyed(running, all.filter(note => RUNNING.includes(note.state)), note => note.id, () => makeMilestone(false), updateMilestone);
    for (const [{ box, count, list }, test] of [
      [planned, note => note.state === "planned" && !waits(note)],
      [later, waits],
      [done, note => note.state === "done"],
    ]) {
      const entries = all.filter(test);
      keyed(list, entries, note => note.id, () => makeMilestone(true), updateMilestone);
      write(count, String(entries.length));
      box.hidden = !entries.length;
    }
    noMilestones.hidden = all.some(note => note.state !== "dropped");

    const decided = data.notes.filter(note => note.kind === "decision").sort((a, b) => b.created - a.created);
    const standing = decided.filter(note => note.state === "stands");
    // In the order of the project's areas, what has none at the end
    const areas = [...new Set([...data.areas, ...standing.map(note => note.area).filter(Boolean), null])]
      .filter(area => standing.some(note => note.area === area));
    keyed(groups, areas, area => area ?? "", () => {
      const group = element("div");
      group.append(element("h3"), element("div", "", "rows"));
      return group;
    }, (group, area) => {
      write(group.firstChild, area ?? "General");
      decisionRows(group.lastChild, standing.filter(note => note.area === area));
    });
    const old = decided.filter(note => note.state === "replaced");
    decisionRows(replaced.list, old);
    write(replaced.count, String(old.length));
    replaced.box.hidden = !old.length;
    decisions.hidden = !decided.length;

    const open = data.notes.filter(note => note.kind === "question" && note.state === "open").length;
    questions.hidden = !open;
    write(questions, plural(open, "open question"));
  }

  // ---------- Timeline ----------

  const chips = element("div", "", "chips");
  chips.setAttribute("aria-label", "Show");
  const days = element("div");
  const empty = element("p", "", "empty");
  const more = button("Show more", showOlder);
  more.hidden = true;
  $("#page-timeline").append(link("Home", "home", "back"), chips, days, empty, more);

  function makeLine(line) {
    if (line.kind === "idea" && line.ideas.length > 1) {
      const fold = element("details", "", "fold held");
      fold.append(element("summary"), element("div", "", "rows"));
      return fold;
    }
    if (line.kind === "session") return holder("div", "item held", "", "info", "info", "info", "info");
    return line.kind === "code" ? element("div", "", "item held") : button("", null, "item held");
  }

  function updateLine(made, line) {
    if (made.tagName === "DETAILS") {
      write(made.firstChild, words(line));
      keyed(made.lastChild, line.ideas, idea => idea.note, () => button("", null, "item held"), (row, idea) => {
        write(row, idea.title);
        row.onclick = () => notes.openNote(idea.note);
      });
      return;
    }
    if (line.kind === "session") {
      const [did, phase, problems, next, test] = made.children;
      write(did, words(line));
      labelled(phase, "Phase", line.phase);
      labelled(problems, "Problems", line.problems);
      labelled(next, "Next", line.next);
      labelled(test, "For you to test", line.test);
      return;
    }
    write(made, words(line));
    if (line.kind === "review") made.onclick = () => showHistory({ id: line.topic, name: line.title }, get);
    else if (line.kind !== "code") made.onclick = () => notes.openNote(line.note ?? line.ideas[0].note);
  }

  function drawTimeline() {
    drawChips(chips, FILTERS, filter, value => {
      filter = value;
      draw(page, toReview);
    });
    const shown = (timeline?.days ?? [])
      .map(({ day: name, lines }) => ({ name, lines: lines.filter(line => known(line) && FITS[filter](line)) }))
      .filter(({ lines }) => lines.length);
    keyed(days, shown, ({ name }) => name, () => {
      const box = element("section");
      box.append(element("h2"), element("div", "", "rows"), button("", null, "review-line"));
      return box;
    }, (box, { name, lines }) => {
      const [heading, rows, rest] = box.children;
      const busyDay = lines.length > DAY_LINES + 3 && !unfolded.has(name);
      if (busyDay) lines = [...lines].sort((a, b) => WEIGHT.indexOf(a.kind) - WEIGHT.indexOf(b.kind) || b.at - a.at);
      write(rest, `${lines.length - DAY_LINES} more`);
      rest.hidden = !busyDay;
      rest.onclick = () => {
        unfolded.add(name);
        draw(page, toReview);
      };
      if (busyDay) lines = lines.slice(0, DAY_LINES);
      write(heading, longDay(name));
      keyed(rows, lines, line => lineKey(line, name), makeLine, updateLine);
    });
    empty.hidden = shown.length > 0;
    write(empty, timeline ? "Nothing here." : problem ? `Can't load it: ${problem}` : "Loading…");
    more.hidden = !timeline?.more;
  }

  // ---------- Loading ----------

  const showsTimeline = () => page === "home" || page === "timeline";

  // The newest days again. Older ones that were loaded stay.
  async function refresh() {
    try {
      const fresh = await get("/api/timeline");
      const oldest = fresh.days.at(-1)?.day;
      const kept = fresh.more && timeline?.days[0]?.day >= oldest ? timeline.days.filter(other => other.day < oldest) : [];
      timeline = { ...fresh, days: [...fresh.days, ...kept], more: kept.length ? timeline.more : fresh.more };
      problem = "";
    } catch (error) {
      problem = error.message; // The next refresh of the data tries again
    }
    draw(page, toReview);
  }

  async function showOlder() {
    more.disabled = true;
    try {
      const older = await get(`/api/timeline?before=${timeline.more}`);
      const oldest = timeline.days.at(-1).day;
      timeline = { ...timeline, days: [...timeline.days, ...older.days.filter(other => other.day < oldest)], more: older.more };
      showError("");
    } catch (error) {
      showError(`Can't load older days: ${error.message}`);
    } finally {
      more.disabled = false;
    }
    draw(page, toReview);
  }

  // Draws "home", "project" or "timeline". review: how many topics wait for a verdict.
  function draw(name, review) {
    page = name;
    toReview = review;
    const drawPage = { home: drawHome, project: drawProject, timeline: drawTimeline }[name];
    if (drawPage && data) steady($(`#page-${name}`), drawPage);
  }

  return {
    // The newest data from the server
    set(all) {
      data = all;
      const text = JSON.stringify([all.lists, all.notes, all.sessions]);
      const changed = seen !== null && text !== seen;
      seen = text;
      if ((changed || problem) && showsTimeline()) refresh();
    },
    draw,
    // A page was opened
    open() {
      if (showsTimeline()) refresh();
    },
  };
}
