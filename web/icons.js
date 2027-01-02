// The few drawn signs of the page, and the colours for what is drawn on a canvas.
const SHAPES = {
  home: "M3 11 12 4l9 7v9h-6v-6H9v6H3z",
  tasks: "M4 6l2 2 3-3M4 13l2 2 3-3M12 7h8M12 14h8M5 20h15",
  library: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  ideas: "M9 18h6M10 21h4M8 14a6 6 0 1 1 8 0l-1 2H9z",
  project: "M5 21V4M5 5h13l-3 4 3 4H5",
  add: "M12 5v14M5 12h14",
  rate: "M4 5h16v11H4zM8 20h8M10 8l4 2.500-4 2.500z",
  mark: "M12 21s-6-5.500-6-11a6 6 0 1 1 12 0c0 5.500-6 11-6 11zM12 10h.01",
  question: "M8.500 9a3.500 3.500 0 1 1 5 3.200c-1.100.600-1.500 1.200-1.500 2.300M12 18h.01",
};

export function icon(name) {
  const drawing = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  drawing.setAttribute("viewBox", "0 0 24 24");
  drawing.setAttribute("aria-hidden", "true");
  drawing.classList.add("icon");
  path.setAttribute("d", SHAPES[name]);
  drawing.append(path);
  return drawing;
}

const colours = new Map();

/** A colour of the theme by its name in style.css, for example colour("mark"). */
export function colour(name) {
  if (!colours.has(name)) colours.set(name, getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim());
  return colours.get(name);
}

// Every verdict has a sign and a word, never only a colour
export const STATUS = {
  "review": ["●", "To review"], "keep-working": ["↻", "Keep working"], "approved": ["✓", "Approved"], "discard": ["✕", "Discarded"],
  "used": ["▣", "In the game"], "aside": ["–", "Put aside"], "replaced": ["–", "Replaced"],
};

/** Shows a verdict or state in this element. */
export function drawBadge(badge, status, text = STATUS[status][1]) {
  const wanted = `${status} ${text}`;
  if (badge.dataset.shows === wanted) return;
  badge.dataset.shows = wanted;
  badge.className = `status ${status}`;
  const sign = document.createElement("span");
  sign.textContent = STATUS[status]?.[0] ?? "●";
  sign.setAttribute("aria-hidden", "true");
  badge.replaceChildren(sign, ` ${text}`);
}
