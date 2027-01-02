// A row that says what to do. It is closed at first, one is open at a time, and what is in it opens in place.
// Used by app.js for rounds and marks, and by notes.js for tasks, questions and ideas.
import { icon } from "/icons.js";

const openRows = new Map(); // page -> the key of its open row
let page = "";
let redraw = () => {};
let count = 0;

/** draw: called after a row was opened or closed. */
export function onRows(draw) {
  redraw = draw;
}

/** Another page is shown. fresh: it was opened anew and not with Back, so nothing is open. */
export function showRows(name, fresh) {
  page = name;
  if (fresh) openRows.delete(name);
}

export const isOpen = key => openRows.get(page) === key;

export function openRow(key) {
  openRows.set(page, key);
  redraw();
}

/** A row. set() gives it its words, body is filled by who made it. tick: called when he ticks it off. */
export function makeRow(key, sign, tick) {
  const root = document.createElement("section");
  const line = document.createElement("div");
  const side = document.createElement(tick ? "button" : "span");
  const toggle = document.createElement("button");
  const words = document.createElement("span");
  const what = document.createElement("span");
  const label = document.createElement("b");
  const text = document.createElement("span");
  const sub = document.createElement("span");
  const chevron = document.createElement("span");
  const body = document.createElement("div");

  root.className = "todo";
  root.dataset.key = key;
  line.className = "todo-line";
  side.className = tick ? "tick" : "todo-sign";
  toggle.className = "toggle";
  words.className = "words";
  what.className = "what";
  sub.className = "info";
  chevron.className = "chevron";
  body.className = "todo-body";
  body.id = `row-${++count}`;
  body.hidden = true;
  toggle.type = "button";
  toggle.setAttribute("aria-controls", body.id);
  if (tick) {
    side.type = "button";
    side.title = "Done";
    side.append(document.createElement("i"));
    side.firstChild.textContent = "✓";
    side.firstChild.setAttribute("aria-hidden", "true");
    side.onclick = tick;
  } else {
    side.append(icon(sign));
  }
  what.append(label, " ", text);
  words.append(what, sub);
  toggle.append(words, chevron);
  line.append(side, toggle);
  root.append(line, body);

  function draw() {
    const open = isOpen(key);
    root.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", open);
    if (!open) for (const video of body.querySelectorAll("video")) video.pause(); // It would go on sounding
    body.hidden = !open;
    return open;
  }

  toggle.onclick = () => {
    const { top } = root.getBoundingClientRect();
    if (isOpen(key)) openRows.delete(page);
    else openRows.set(page, key);
    redraw();
    // What he tapped stays where it is, also if one above it closed
    if (root.isConnected) scrollBy(0, root.getBoundingClientRect().top - top);
  };

  return {
    root, body, side,
    /** Returns true if it is open, so the body is only filled then. */
    set(words) {
      label.textContent = words.label ?? "";
      label.hidden = !words.label;
      text.textContent = words.text;
      sub.textContent = words.sub ?? "";
      sub.hidden = !words.sub;
      if (tick) side.setAttribute("aria-label", `Done: ${words.text}`);
      return draw();
    },
  };
}
