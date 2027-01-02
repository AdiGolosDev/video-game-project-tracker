// The dialogs of a card: history, rename, move to another topic and take files out. Used by app.js,
// the history also by home.js.
import { clock } from "/sound.js";

const $ = selector => document.querySelector(selector);
const SMALL = 120; // The height of an old picture until it is tapped
const LEAST = 80; // A very wide picture is enlarged until it is about this high

export const VERDICTS = { "approved": "Approved", "keep-working": "Keep working", "discard": "Discarded" };
export const day = at => new Date(at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
export const count = number => `${number} ${number === 1 ? "file" : "files"}`;
export const roundName = round => `Round ${round.number}${{ replaced: ", replaced", aside: ", put aside" }[round.state] ?? ""}`;
export const byAgent = (who, text) => `${who[0].toUpperCase()}${who.slice(1)}: ${text}`;

// ---------- Very wide pictures, like animation strips ----------

export const isWide = image => image.naturalWidth > 3 * image.naturalHeight;
// Whole steps up to about 80 px, never higher than `most`. Shrunk only if the height itself doesn't fit.
export const wideZoom = (height, most) => height > most ? most / height
  : Math.max(1, Math.min(Math.ceil(LEAST / height), Math.floor(most / height)));

// A small square preview. Of a very wide picture it shows the left end at full height.
export function fitThumb(image, sign) {
  const wide = isWide(image);
  image.classList.toggle("long", wide);
  sign.hidden = !wide;
  image.classList.toggle("crisp", wide ? image.naturalHeight < image.clientHeight
    : Math.max(image.naturalWidth, image.naturalHeight) < image.clientWidth);
}

// Says that there is more to the right
export function cutSign() {
  const sign = element("span", "…", "cut");
  sign.setAttribute("aria-hidden", "true");
  return sign;
}

// Puts the content into a box that scrolls sideways, with the sign as long as there is more to see
export function sideways(content) {
  const frame = element("div", "", "sideways");
  const box = element("div");
  const sign = cutSign();
  const look = () => { sign.hidden = box.scrollLeft + box.clientWidth >= box.scrollWidth - 1; };
  box.onscroll = look;
  const resized = new ResizeObserver(look);
  resized.observe(box);
  resized.observe(content);
  box.append(content);
  frame.append(box, sign);
  return frame;
}

// ---------- What an agent said ----------

// box: holds two empty paragraphs
export function fillAgent(box, { who, changed, look }) {
  const [done, check] = box.children;
  done.textContent = byAgent(who, changed);
  check.textContent = `Look at: ${look}`;
  check.hidden = !look;
}

const sheet = $("#sheet");
sheet.querySelector(".head button").onclick = () => sheet.close();

export function element(tag, text = "", kind = "") {
  const made = document.createElement(tag);
  made.textContent = text;
  made.className = kind;
  return made;
}

function showProblem(text) {
  const problem = sheet.querySelector(".problem");
  problem.textContent = text;
  problem.hidden = !text;
}

// Opens the dialog and returns its empty body. Every opening gets a new one, so a late answer can't fill the wrong dialog.
export function openSheet(title) {
  sheet.querySelector("h2").textContent = title;
  showProblem("");
  const body = element("div", "", "body");
  sheet.querySelector(".body").replaceWith(body);
  if (!sheet.open) sheet.showModal();
  return body;
}

// The button is disabled while its request runs. The dialog closes once it worked.
async function run(button, body, action) {
  button.disabled = true;
  try {
    await action();
    if (body.isConnected) sheet.close();
  } catch (problem) {
    if (body.isConnected) showProblem(problem.message);
  } finally {
    button.disabled = false;
  }
}

export async function showHistory(topic, get) {
  const body = openSheet(`History of ${topic.name}`);
  body.textContent = "Loading…";
  try {
    const { area, rounds, kept_since: since } = await get(`/api/history?topic=${topic.id}`);
    body.replaceChildren();
    // Said once, where the lines from before the pictures begin
    let told = area !== "art" || since === null;
    for (const round of rounds) {
      body.append(element("h3", roundName(round)));
      if (!round.lines.length) body.append(element("div", "Nothing yet.", "info"));
      for (const line of round.lines) {
        if (!told && line.kind === "said" && !line.pictures.length && (line.at === null || line.at < since)) {
          body.append(element("div", `No pictures were kept from before ${day(since)}.`, "info line"));
          told = true;
        }
        const made = historyLine(line, body);
        if (made) body.append(made);
      }
    }
  } catch (problem) {
    body.textContent = "";
    if (body.isConnected) showProblem(problem.message);
  }
}

// A picture as he saw it: small, bigger after a tap. Enlarged in whole steps, so pixels stay sharp.
function oldPicture({ file, address }, body) {
  const place = element("div", "", "place");
  const frame = element("button");
  const image = element("img");
  let big = false;
  const fit = () => {
    const { naturalWidth: width, naturalHeight: height } = image;
    if (!width || !height) return;
    let room;
    if (isWide(image)) {
      room = wideZoom(height, SMALL);
      if (big) room = Math.max(room, Math.min(room * 2, innerHeight * 0.6 / height));
    } else {
      room = Math.min((body.clientWidth - 2) / width, (big ? innerHeight * 0.6 : SMALL) / height);
    }
    const zoom = room > 1 ? Math.floor(room) : room;
    image.width = width * zoom;
    image.height = height * zoom;
    image.classList.toggle("crisp", zoom >= 1);
  };
  frame.type = "button";
  frame.setAttribute("aria-pressed", big);
  frame.onclick = () => {
    big = !big;
    frame.setAttribute("aria-pressed", big);
    fit();
  };
  image.loading = "lazy";
  image.alt = file;
  image.onload = () => {
    fit();
    if (isWide(image)) place.replaceChildren(sideways(frame));
  };
  image.src = address;
  frame.append(image);
  place.append(frame);
  return place;
}

// The files he saw, each name with its pictures and the downloads below
function oldPictures(pictures, body) {
  const box = element("div", "", "old");
  let images = 0;
  for (const { files } of pictures) {
    const seen = element("div", "", "seen");
    const shown = element("div", "", "row");
    const links = element("div", "", "row");
    for (const old of files) {
      if (old.shows) {
        shown.append(oldPicture(old, body));
        images++;
      }
      const link = element("a", old.file);
      link.href = `${old.address}&download=1`;
      link.setAttribute("download", "");
      links.append(link);
    }
    seen.append(shown, links);
    box.append(seen);
  }
  if (pictures.length <= 3) return box;
  const fold = element("details");
  fold.append(element("summary", `Show ${images} pictures`), box);
  return fold;
}

const time = at => new Date(at * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

// null for a kind of line this page doesn't know
function historyLine(entry, body) {
  const { at, kind, names, rating, comment, version, pictures, marks = [] } = entry;
  const line = element("div", "", "line");
  const today = at && new Date(at * 1000).toDateString() === new Date().toDateString();
  const when = today ? `Today ${time(at)}` : at ? day(at) : "before the tracker";
  if (kind === "changed") {
    line.append(element("div", `${when} · ${names.join(", ")} was changed`, "info"));
    return line;
  }
  if (kind === "agent") {
    const box = element("div", "", "agent");
    box.append(element("p"), element("p"));
    fillAgent(box, entry);
    line.append(element("div", when, "info"), box);
    return line;
  }
  if (kind !== "said") return null;
  const verdict = rating && [VERDICTS[rating], version].filter(Boolean).join(" ");
  const about = names.length > 3 ? count(names.length) : names.join(", ");
  line.append(element("div", [when, verdict, about].filter(Boolean).join(" · "), "info"));
  if (comment) line.append(element("p", comment));
  if (marks.length) line.append(markList(marks));
  if (pictures.length) line.append(oldPictures(pictures, body));
  return line;
}

// What he marked: the number, his words, the cut-out and what happened to it
function markList(marks) {
  const list = element("div", "", "mark-list");
  for (const { number, name, frame, frames, words, picture, sound, points, log } of marks) {
    const row = element("div");
    const text = element("div");
    text.append(element("p", words || "(no words)"), element("div", [name, points && `${clock(points[0][0] / 1000)} to ${clock(points[1][0] / 1000)}`, frames && `frame ${frame} of ${frames}`].filter(Boolean).join(" · "), "info"));
    for (const { at, who, kind, words: said } of log) {
      const verdict = { fixed: "You: fixed", wrong: "You: still wrong" }[kind];
      text.append(element("div", `${day(at)} · ${verdict ? [verdict, said].filter(Boolean).join(". ") : byAgent(who, said)}`, "check-line"));
    }
    row.append(element("span", number, "badge"), text);
    if (picture) {
      const image = element("img");
      image.src = picture;
      image.alt = `Mark ${number}: ${points ? "the song with the part" : "the spot without and with the line"}`;
      image.loading = "lazy";
      row.append(image);
    }
    if (sound) {
      const audio = element("audio");
      audio.src = sound;
      audio.controls = true;
      audio.preload = "none";
      row.append(audio);
    }
    list.append(row);
  }
  return list;
}

// True if the text reached the clipboard. The page runs on plain http, where navigator.clipboard doesn't exist.
// root: where the hidden field goes. With a dialog open it must be inside the dialog.
export async function copyText(text, root) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text).then(() => true, () => false);
  const focus = document.activeElement;
  const field = element("textarea", "", "offscreen");
  field.value = text;
  field.readOnly = true;
  root.append(field);
  field.focus({ preventScroll: true });
  field.select();
  const copied = document.execCommand("copy");
  field.remove();
  focus?.focus({ preventScroll: true });
  return copied;
}

// For a browser that didn't allow copying: the text to copy by hand, or with another tap
export function showCopy(text, done) {
  const body = openSheet("Copy for agent");
  const field = element("textarea", "", "copy-text");
  const button = element("button", "Copy");
  field.value = text;
  field.readOnly = true;
  field.rows = 10;
  field.setAttribute("aria-label", "Text for your agent");
  button.onclick = async () => {
    if (await copyText(text, body)) {
      sheet.close();
      done();
    } else {
      field.select();
    }
  };
  body.append(element("p", "Copy this text."), field, button);
  field.focus();
  field.select();
}

export function showRename(topic, act) {
  const body = openSheet("Rename");
  const form = element("form");
  const field = element("input");
  const button = element("button", "Rename");
  field.value = topic.name;
  field.maxLength = 80;
  field.required = true;
  field.setAttribute("aria-label", "New name");
  form.append(field, button);
  form.onsubmit = event => {
    event.preventDefault();
    run(button, body, () => act("/api/rename", { topic: topic.id, name: field.value }));
  };
  body.append(form);
  field.select();
}

export function showBelongs(round, others, act) {
  const body = openSheet("Belongs to another topic");
  const search = element("input");
  const list = element("div", "", "choices");
  search.type = "search";
  search.placeholder = "Search topics";
  search.setAttribute("aria-label", "Search topics");

  const ask = other => {
    const yes = element("button", "Yes");
    const back = element("button", "Back");
    const row = element("div", "", "row");
    yes.onclick = () => run(yes, body, () => act("/api/join", { numbers: [round.id], topic: other.id }));
    back.onclick = () => {
      showProblem("");
      body.replaceChildren(search, list);
    };
    row.append(yes, back);
    body.replaceChildren(element("p", `Make it the newest round of ${other.name}?`), row);
  };
  const fill = () => {
    const words = search.value.trim().toLowerCase();
    list.replaceChildren(...others.filter(other => other.name.toLowerCase().includes(words)).map(other => {
      const button = element("button", other.name);
      button.onclick = () => ask(other);
      return button;
    }));
    if (!list.children.length) list.append(element("div", "No other topic found.", "info"));
  };
  search.oninput = fill;
  fill();
  body.append(search, list);
}

export function showSplit(round, act) {
  const body = openSheet("Take files out");
  const form = element("form");
  const list = element("div", "", "choices");
  const field = element("input");
  const button = element("button", "Take out");
  // One name can be in a round twice, in different folders. Both go together.
  const items = new Map(round.pieces.map(item => [item.name, item]));
  for (const [name, item] of items) {
    const label = element("label");
    const box = element("input");
    box.type = "checkbox";
    box.value = name;
    label.append(box);
    if (item.preview && item.key.startsWith("art/")) {
      const thumb = element("span", "", "thumb");
      const image = element("img");
      const sign = cutSign();
      sign.hidden = true;
      image.loading = "lazy";
      image.alt = "";
      image.onload = () => fitThumb(image, sign);
      image.src = item.preview;
      thumb.append(image, sign);
      label.append(thumb);
    }
    label.append(name);
    list.append(label);
  }
  field.placeholder = "Name (optional)";
  field.maxLength = 80;
  field.setAttribute("aria-label", "Name of the new topic");
  form.append(list, field, button);
  form.onsubmit = event => {
    event.preventDefault();
    const names = [...list.querySelectorAll("input:checked")].map(box => box.value);
    run(button, body, () => act("/api/split", { number: round.id, names, name: field.value.trim() }));
  };
  body.append(form);
}
