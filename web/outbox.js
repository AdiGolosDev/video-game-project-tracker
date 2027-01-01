// New notes wait here until the server has them. They are kept on this device, so closing the page or a
// lost connection doesn't lose them. Used by notes.js and app.js.
// Every note gets its key here: if only the answer got lost, sending it again doesn't make a second one.
const START = "outbox/";
let sending = null;
let listener = () => {};

export const onOutbox = callback => { listener = callback; };

// The notes that aren't on the server yet, oldest first: [{ key, text, kind, area, ..., photos, problem }]
export function waitingNotes() {
  return Object.keys(localStorage).filter(name => name.startsWith(START))
    .map(name => JSON.parse(localStorage.getItem(name))).sort((a, b) => a.at - b.at);
}

// note: { text, kind, area, priority, topic }, photos: [Blob]. Throws if this device has no room for it.
export async function addNote(note, photos = []) {
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
  const entry = { ...note, key, at: Date.now(), photos: await Promise.all(photos.map(asText)) };
  localStorage.setItem(START + key, JSON.stringify(entry));
  listener();
  return sendNotes();
}

export function dropNote(key) {
  localStorage.removeItem(START + key);
  listener();
}

function asText(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

async function ask(address, type, body) {
  const response = await fetch(address, { method: "POST", headers: { "Content-Type": type }, body, signal: AbortSignal.timeout(60000) });
  const answer = await response.json().catch(() => ({}));
  if (response.ok) return answer;
  const problem = new Error(answer.error ?? response.statusText);
  // The server understood it and said no: trying again every few seconds won't help.
  problem.refused = [400, 409, 413].includes(response.status);
  throw problem;
}

async function send({ key, at, problem, photos, ...note }) {
  const names = [];
  for (const [index, photo] of photos.entries()) {
    if (photo.startsWith("data:")) {
      const data = Uint8Array.from(atob(photo.slice(photo.indexOf(",") + 1)), letter => letter.charCodeAt(0));
      const { name } = await ask("/api/photo", "image/jpeg", data);
      photos[index] = name; // Not sent a second time if the note itself fails
      keep({ ...note, key, at, photos });
    }
    names.push(photos[index]);
  }
  await ask("/api/note", "application/json", JSON.stringify({ ...note, key, photos: names }));
  localStorage.removeItem(START + key);
}

// Only if he didn't throw it away meanwhile
function keep(entry) {
  if (localStorage.getItem(START + entry.key) !== null) localStorage.setItem(START + entry.key, JSON.stringify(entry));
}

// Sends everything that waits, one after another. Returns true if nothing is left.
export function sendNotes() {
  sending ??= (async () => {
    for (const entry of waitingNotes()) {
      try {
        await send(entry);
      } catch (problem) {
        keep({ ...JSON.parse(localStorage.getItem(START + entry.key) ?? "{}"), ...entry, problem: problem.refused ? problem.message : null });
        if (!problem.refused) break; // No connection, so the others wouldn't arrive either
      }
      listener();
    }
    return waitingNotes().length === 0;
  })().finally(() => {
    sending = null;
    listener();
  });
  return sending;
}
