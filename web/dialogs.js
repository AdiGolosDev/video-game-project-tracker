// The dialogs of a card: history, rename, move to another topic and take files out. Used by app.js,
// the history also by home.js.
const $ = selector => document.querySelector(selector);
const SMALL = 120; // The height of an old picture until it is tapped

export const VERDICTS = { "approved": "Approved", "keep-working": "Keep working", "discard": "Discarded" };
export const day = at => new Date(at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
export const count = number => `${number} ${number === 1 ? "file" : "files"}`;
export const roundName = round => `Round ${round.number}${{ replaced: ", replaced", aside: ", put aside" }[round.state] ?? ""}`;

const sheet = $("#sheet");
sheet.querySelector(".head button").onclick = () => sheet.close();

function element(tag, text = "", kind = "") {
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
function open(title) {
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
  const body = open(`History of ${topic.name}`);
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
        body.append(historyLine(line, body));
      }
    }
  } catch (problem) {
    body.textContent = "";
    if (body.isConnected) showProblem(problem.message);
  }
}

// A picture as he saw it: small, bigger after a tap. Enlarged in whole steps, so pixels stay sharp.
function oldPicture({ file, address }, body) {
  const frame = element("button");
  const image = element("img");
  let big = false;
  const fit = () => {
    const { naturalWidth: width, naturalHeight: height } = image;
    if (!width || !height) return;
    const room = Math.min((body.clientWidth - 2) / width, (big ? innerHeight * 0.6 : SMALL) / height);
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
  image.onload = fit;
  image.src = address;
  frame.append(image);
  return frame;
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

function historyLine({ at, kind, names, rating, comment, version, pictures }, body) {
  const line = element("div", "", "line");
  const today = at && new Date(at * 1000).toDateString() === new Date().toDateString();
  const when = today ? `Today ${time(at)}` : at ? day(at) : "before the tracker";
  if (kind === "changed") {
    line.append(element("div", `${when} · ${names.join(", ")} was changed`, "info"));
    return line;
  }
  const verdict = rating && [VERDICTS[rating], version].filter(Boolean).join(" ");
  const about = names.length > 3 ? count(names.length) : names.join(", ");
  line.append(element("div", [when, verdict, about].filter(Boolean).join(" · "), "info"));
  if (comment) line.append(element("p", comment));
  if (pictures.length) line.append(oldPictures(pictures, body));
  return line;
}

export function showRename(topic, act) {
  const body = open("Rename");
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
  const body = open("Belongs to another topic");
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
  const body = open("Take files out");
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
      const image = element("img");
      image.loading = "lazy";
      image.alt = "";
      image.onload = () => image.classList.toggle("crisp", Math.max(image.naturalWidth, image.naturalHeight) < image.clientWidth);
      image.src = item.preview;
      label.append(image);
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
