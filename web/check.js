// Comparing: each open mark of a topic with its old cut-out, beside the same place in the newest version.
// He says "Fixed" or "Still wrong". Nothing is ever drawn on the new picture as if he had marked it there.
import { byAgent, day, element, openSheet, sideways } from "/dialogs.js";
import { endOf, holdable, makeScreen, openFilm, pictureAt } from "/filmtime.js";
import { openPicture, spotOf } from "/marks.js";
import { canvasFor, inPieces, isStrip, setSize } from "/picture.js";
import { pause, play, waveform } from "/player.js";
import { clock, exact } from "/sound.js";

const SMALL = 480; // Up to this side a picture is enlarged with hard pixels

const plural = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`;

// What the "now" side shows, in words. cut: the same place could be cut out
function explain(mark, cut) {
  const { answer } = mark;
  if (!answer) return "";
  if (answer.missing) return `The agent says ${answer.missing} shows it. This file hasn't arrived yet.`;
  if (!answer.item) return "There is nothing new to see or hear here. What the agent changed may only show in the game.";
  if (cut) return "Now, the same place";
  return "Now. This is the whole picture, because nobody can tell where your spot is in it.";
}

// The same place can only be shown in a picture of the same size, and of a moving one the frame must be known
function frameFor({ frame, frames, width, height, answer }, picture) {
  const { length } = picture.delays;
  const fits = answer.same && picture.width === width && picture.height === height;
  if (!fits) return null;
  if (!length) return frames ? null : 0;
  if (answer.frame) return answer.frame <= length ? answer.frame : null;
  return length === frames ? frame : null;
}

// Where the part is in the new song: { from, to, note }, in seconds
function partFor({ box, width, answer }, duration) {
  const length = (box[2] - box[0]) / 1000;
  let from = box[0] / 1000;
  let note = "The same time now";
  if (answer.frame !== null) {
    from = answer.frame / 1000;
    note = "The agent says it is here";
  } else if (!answer.same || Math.abs(duration - width / 1000) > 0.05) {
    note = "The same time now, but the song has another length, so your part may have moved";
  }
  if (from >= duration) {
    from = 0;
    note = "The new song is shorter than where your part was, so this is its beginning";
  }
  return { from, to: Math.min(duration, from + length), note };
}

/** A dialog with the open marks of a topic. tools: { post, load, openLarge }. Returns { update(marks) }, called when there is new data. */
export function showCheck(topic, marks, { post, load, openLarge }) {
  const body = openSheet(`Marks on ${topic.name}`);
  const nothing = element("p", "Every mark is fixed.", "info");
  // The page's own undo bar is behind this dialog
  const done = element("div", "", "row");
  done.setAttribute("role", "status");
  done.hidden = true;
  const { element: list, update: updateList } = makeChecks({ post, load, openLarge, said: showDone });
  body.append(done, nothing, list);

  function showDone(text, id) {
    const undo = element("button", "Undo");
    undo.type = "button";
    undo.onclick = async () => {
      undo.disabled = true;
      try {
        await post("/api/mark/undo", { number: id });
        done.hidden = true;
        await load();
      } catch (problem) {
        done.replaceChildren(element("span", `Not undone: ${problem.message}`));
      }
    };
    done.replaceChildren(element("span", text), undo);
    done.hidden = false;
  }

  function update(newMarks) {
    updateList(newMarks);
    nothing.hidden = newMarks.length > 0;
  }
  update(marks);
  return { update, isOpen: () => body.isConnected && body.closest("dialog").open };
}

/** The marks themselves, each with what he marked beside how it is now. said(text, id): he decided, and id is for undo. */
export function makeChecks({ post, load, openLarge, said }) {
  const rows = new Map(); // mark id -> { element, text, field }
  const opened = new Map(); // address -> the opened picture
  const list = element("div", "", "checks");

  const openOnce = address => {
    if (!opened.has(address)) opened.set(address, openPicture(address));
    return opened.get(address);
  };

  function playButton(label, start) {
    const button = element("button", label);
    button.type = "button";
    button.onclick = () => start().catch(problem => { button.textContent = `Can't play it: ${problem.message}`; });
    return button;
  }

  async function drawSong(mark, place, note) {
    const { item } = mark.answer;
    const song = { key: `music/${item.folder}/${item.name}`, source: item.preview, small: item.small, state: item.token, name: item.name };
    const stop = element("button", "Stop");
    stop.type = "button";
    stop.onclick = pause;
    try {
      if (!item.wave) throw new Error("its waveform is still missing");
      const { duration } = await waveform(item.wave);
      const { from, to, note: words } = partFor(mark, duration);
      note.textContent = `${words}: ${clock(from)} to ${clock(to)}`;
      const row = element("div", "", "row");
      row.append(playButton("▶ Play now", () => play(song, from, [from, to])), playButton("▶ On from there", () => play(song, from)), stop);
      place.replaceChildren(row);
    } catch (problem) {
      note.textContent = `Can't find the part: ${problem.message}`;
      const row = element("div", "", "row");
      row.append(playButton("▶ Play the song", () => play(song, 0)), stop);
      place.replaceChildren(row);
    }
  }

  // The film the agent named, at the same time. He can go on by single pictures here, too
  async function drawFilm(mark, place, note) {
    const { film: { name, address }, frame: said } = mark.answer;
    const video = element("video");
    const steps = element("div", "", "steps");
    const back = element("button", "‹");
    const where = element("strong");
    const on = element("button", "›");
    video.playsInline = true;
    back.type = on.type = "button";
    back.setAttribute("aria-label", "One picture back");
    on.setAttribute("aria-label", "One picture on");
    try {
      const film = await openFilm(address);
      if (!place.isConnected) return;
      const from = Math.min((said ?? mark.box[0]) / 1000, film.starts.at(-1));
      const length = (mark.box[2] - mark.box[0]) / 1000;
      const screen = makeScreen(video, film, () => { where.textContent = `Picture ${screen.shown() + 1} · ${exact(film.starts[screen.shown()])}`; });
      const first = pictureAt(film, from);
      note.textContent = `${said === null ? "The same time now" : "The agent says it is here"}: ${exact(film.starts[first])} in ${name.replace(/\.mp4$/, "")}`;
      holdable(back, () => screen.show(screen.shown() - 1));
      holdable(on, () => screen.show(screen.shown() + 1));
      steps.append(back, where, on);
      place.replaceChildren(video, steps, playButton("▶ Play around it", () => screen.around({ from: film.starts[first], to: Math.max(endOf(film, first), from + length) })));
      await screen.show(first);
    } catch (problem) {
      note.textContent = `This film can't be opened: ${problem.message}`;
    }
  }

  async function drawNow(mark, place, note) {
    if (mark.area === "effects") {
      if (mark.answer?.film) await drawFilm(mark, place, note);
      return;
    }
    if (mark.area === "music") {
      if (mark.answer?.item) await drawSong(mark, place, note);
      return;
    }
    const { item, frame } = mark.answer ?? {};
    if (!item?.preview) return;
    const show = content => {
      const button = element("button", "", "enlarge");
      button.type = "button";
      button.title = "Enlarge";
      button.append(content);
      place.replaceChildren(button);
      return button;
    };
    const key = `art/${item.folder}/${item.name}`;
    try {
      const picture = await openOnce(item.preview);
      const same = frameFor(mark, picture);
      note.textContent = explain(mark, same !== null);
      const { canvas, context } = canvasFor(picture);
      const shown = same ?? frame ?? 0;
      picture.draw(context, Math.max(0, Math.min(shown, picture.delays.length || 1) - 1));
      let content = same === null ? canvas : spotOf(canvas, mark.box);
      // A whole one that moves plays, unless the agent named a frame
      if (same === null && picture.delays.length && !frame) {
        content = element("img");
        content.src = item.preview;
        content.alt = item.name;
      }
      const wide = same === null && isStrip(picture);
      if (wide) {
        const height = Math.min(picture.height, 160);
        content = inPieces(content, picture, item.name);
        setSize(content, picture.width * height / picture.height, height);
      } else if (same === null) {
        content.classList.add("whole");
        content.classList.toggle("crisp", Math.max(picture.width, picture.height) < SMALL);
      }
      const button = show(content);
      if (wide) place.replaceChildren(sideways(button));
      button.onclick = () => openLarge(key, shown);
    } catch (problem) {
      console.error(problem);
      place.textContent = "This picture can't be opened";
    }
  }

  function makeRow(mark) {
    const row = element("section", "", "check");
    const head = element("div", "", "check-head");
    const words = element("div");
    const isFilm = mark.area === "effects";
    const isSong = mark.area === "music" || isFilm; // Marked by time
    const where = isFilm ? `${mark.name}, ${mark.file.replace(/\.mp4$/, "")} · ${exact(mark.box[0] / 1000)} · picture ${mark.frame} of ${mark.frames} · sent ${day(mark.said)}` : [mark.name, isSong && `${clock(mark.box[0] / 1000)} to ${clock(mark.box[2] / 1000)}`, mark.frames && `frame ${mark.frame} of ${mark.frames}`, `sent ${day(mark.said)}`].filter(Boolean).join(" · ");
    words.append(element("p", mark.words || "(no words)"), element("div", where, "info"));
    head.append(element("span", mark.number, "badge"), words);
    row.append(head);
    for (const { who, at, kind, words: said, name, frame } of mark.log) {
      const about = name && kind === "fix" ? ` (${name}${isSong ? frame !== null ? `, from ${(isFilm ? exact : clock)(frame / 1000)}` : "" : frame ? `, frame ${frame}` : ""})` : "";
      row.append(element("div", `${day(at)} · ${who === "user" ? `You: still wrong${said ? `. ${said}` : ""}` : byAgent(who, said)}${about}`, who === "user" ? "check-line" : "check-line by-agent"));
    }

    const both = element("div", "", isFilm ? "compare films" : isSong ? "compare songs" : "compare");
    const old = element("figure");
    old.append(element("figcaption", "Before", "info"));
    if (mark.picture) {
      const image = element("img");
      image.src = mark.picture;
      image.alt = isFilm ? "The picture you marked, with the one before and after" : isSong ? "The song with your part" : "The spot, without and with your line";
      if (isSong) {
        old.append(image);
      } else {
        // The picture holds the spot twice. Only the one with his line is shown, so it is as big as the new one
        const shown = element("button", "", "enlarge half");
        shown.type = "button";
        shown.title = "Show it without the line, too";
        shown.onclick = () => shown.classList.toggle("half");
        image.onload = () => { image.style.aspectRatio = `${image.naturalWidth / 2} / ${image.naturalHeight}`; };
        shown.append(image);
        old.append(shown);
      }
    } else if (!isSong) {
      old.append(element("p", "There is no picture of it."));
    }
    if (isSong) {
      const clip = { key: `mark/${mark.id}`, source: mark.sound, small: null, state: null, name: `Mark ${mark.number}: ${mark.name}` };
      old.append(mark.sound ? playButton(isFilm ? "▶ Hear it with half a second around it" : "▶ Play what you marked", () => play(clip, 0)) : element("p", "There is no sound of it."));
    }
    both.append(old);
    if (mark.answer) {
      const now = element("figure");
      const note = element("figcaption", explain(mark, false), "info");
      const place = element("div", "", "now");
      now.append(note, place);
      if (mark.answer.item) {
        note.textContent = "Loading…";
        if (!isFilm) now.append(element("div", mark.answer.item.name, "info"));
      }
      both.append(now);
      drawNow(mark, place, note);
    } else {
      row.append(element("div", "Nothing new yet. It stays open.", "info"));
    }
    row.append(both);

    // ---------- His verdict ----------
    const form = element("form", "", "answering");
    const field = element("textarea");
    const save = element("button", "Save: still wrong", "primary");
    const problem = element("div", "", "updated");
    const buttons = element("div", "", "row");
    const fixed = element("button", mark.answer ? "Fixed" : "Close this mark", "primary");
    const wrong = element("button", "Still wrong");
    field.placeholder = "What is still wrong? You can leave this empty.";
    field.setAttribute("aria-label", "What is still wrong?");
    field.maxLength = 2000;
    form.hidden = problem.hidden = true;
    fixed.type = wrong.type = "button";
    form.append(field, save);
    buttons.append(...(mark.answer ? [wrong] : []), fixed);
    row.append(form, problem, buttons);

    async function say(verdict) {
      const all = [fixed, wrong, save];
      for (const button of all) button.disabled = true;
      problem.hidden = true;
      try {
        const item = mark.answer?.item;
        const data = { mark: mark.id, verdict, words: field.value };
        if (item) Object.assign(data, { name: item.name, version: item.token });
        const { id } = await post("/api/mark/judge", data);
        field.value = "";
        form.hidden = true;
        said(`Mark ${mark.number}: ${verdict === "fixed" ? "fixed" : "still wrong, it stays open"}.`, id);
        await load();
      } catch (error) {
        problem.textContent = `Not saved: ${error.message}`;
        problem.hidden = false;
      } finally {
        for (const button of all) button.disabled = false;
      }
    }
    fixed.onclick = () => say("fixed");
    wrong.onclick = () => {
      form.hidden = !form.hidden;
      if (!form.hidden) field.focus();
    };
    form.onsubmit = event => {
      event.preventDefault();
      say("wrong");
    };
    return { element: row, field };
  }

  function update(newMarks) {
    const mine = [...newMarks];
    // What can be compared comes first
    mine.sort((a, b) => Boolean(b.answer) - Boolean(a.answer) || b.said - a.said || a.number - b.number);
    for (const [id, row] of rows) {
      if (mine.some(mark => mark.id === id)) continue;
      row.element.remove();
      rows.delete(id);
    }
    mine.forEach((mark, index) => {
      const text = JSON.stringify(mark);
      let row = rows.get(mark.id);
      // Never under his fingers: a row with typed words stays as it is
      if (!row || row.text !== text && !row.field.value) {
        const fresh = { ...makeRow(mark), text };
        if (row) row.element.replaceWith(fresh.element);
        rows.set(mark.id, row = fresh);
      }
      if (list.children[index] !== row.element) list.insertBefore(row.element, list.children[index] ?? null);
    });
  }
  return { element: list, update, typing: () => [...rows.values()].some(row => row.field.value) };
}

// "2 open marks, 1 to check"
export function countMarks(marks) {
  const check = marks.filter(mark => mark.answer).length;
  return `${plural(marks.length, "open mark")}${check ? `, ${check} to check` : ""}`;
}
