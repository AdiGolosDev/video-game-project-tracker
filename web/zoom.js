// Zoom and drag for one enlarged picture, with the mouse or with one and two fingers. Used by large.js.
// Zoom steps are whole numbers from 1 up, so all pixels of pixel art stay equally big.
const STEPS = [0.1, 0.25, 0.5, 0.75, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64];
const LONGEST = 30000; // Browsers struggle with even bigger pictures
const WHEEL_STEP = 40; // How far to scroll for one zoom step
const WIDE = 3; // A strip that is this much wider than high would be tiny as a whole, so it starts at its left end
const MARGIN = 60; // This much of the picture always stays in the window
const TAP = 5; // A finger never stays perfectly still

// onZoom(value or null), onPlace(): the picture moved. onTap(x, y): a tap on the picture, in the window's pixels.
// pen() returns what draws with one pointer instead of moving the picture, or null: { down(x, y), move(x, y), up(), cancel() }
// sides(): how much of the width the buttons at the left and right need
export function makeZoom(frame, { onZoom, onPlace, onTap, pen, sides }) {
  let shown = null; // A canvas, or a strip in pieces
  let width = 0;
  let height = 0;
  let zoom = 1;
  let x = 0;
  let y = 0;
  let fitted = true; // Follows the window size until the user zooms
  let scrolled = 0;

  function place() {
    if (!shown) return;
    x = Math.min(frame.clientWidth - MARGIN, Math.max(MARGIN - width * zoom, x));
    y = Math.min(frame.clientHeight - MARGIN, Math.max(MARGIN - height * zoom, y));
    shown.style.width = `${width * zoom}px`;
    shown.style.height = `${height * zoom}px`;
    shown.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    // Shrunk pictures look better smoothed, enlarged ones must stay sharp
    shown.classList.toggle("crisp", zoom >= 1);
    onZoom(zoom);
    onPlace();
  }

  function center() {
    x = (frame.clientWidth - width * zoom) / 2;
    y = (frame.clientHeight - height * zoom) / 2;
    place();
  }

  function fit() {
    if (!shown) return;
    const wide = (frame.clientWidth - sides()) / width;
    const high = (frame.clientHeight - 20) / height;
    const strip = width > WIDE * height && wide < 1;
    const room = strip ? Math.max(wide, high / 2) : Math.min(wide, high);
    zoom = room > 1 ? Math.floor(room) : room;
    fitted = true;
    x = strip ? sides() / 2 : (frame.clientWidth - width * zoom) / 2;
    y = (frame.clientHeight - height * zoom) / 2;
    place();
  }

  // Zooms so that the point under (px, py) stays where it is
  function set(value, px = frame.clientWidth / 2, py = frame.clientHeight / 2) {
    if (!shown) return;
    x = px - (px - x) * value / zoom;
    y = py - (py - y) * value / zoom;
    zoom = value;
    fitted = false;
    place();
  }

  function steps() {
    const most = LONGEST / Math.max(width, height);
    return STEPS.filter(value => value <= Math.max(1, most));
  }

  function step(direction, px, py) {
    if (!shown) return;
    const next = direction > 0 ? steps().find(value => value > zoom + 0.001) : steps().findLast(value => value < zoom - 0.001);
    if (next) set(next, px, py);
  }

  const inside = event => {
    const box = frame.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  };

  frame.addEventListener("wheel", event => {
    event.preventDefault();
    if (shown && !event.ctrlKey && Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
      x -= event.deltaX;
      fitted = false;
      place();
      return;
    }
    // A pinch on the trackpad arrives as very small wheel moves with ctrlKey
    const moved = event.deltaY * (event.ctrlKey ? 8 : 1) * (event.deltaMode === 1 ? WHEEL_STEP : 1);
    if (moved * scrolled < 0) scrolled = 0;
    scrolled += moved;
    if (Math.abs(scrolled) < WHEEL_STEP) return;
    step(scrolled < 0 ? 1 : -1, ...inside(event));
    scrolled = 0;
  }, { passive: false });

  // ---------- Fingers and the mouse ----------

  const fingers = new Map(); // pointer id -> [x, y]
  let doing = null; // "pen", "drag", "pinch", or "done" until every finger is up
  let start = null;
  let drawing = null;

  const between = ([[ax, ay], [bx, by]]) => ({ far: Math.hypot(ax - bx, ay - by), px: (ax + bx) / 2, py: (ay + by) / 2 });

  frame.addEventListener("pointerdown", event => {
    if (!shown || event.button !== 0 || fingers.size === 2) return;
    // The picture itself catches the mouse, so letting go never counts as a click next to it
    event.target.setPointerCapture(event.pointerId);
    fingers.set(event.pointerId, inside(event));
    if (fingers.size === 2) {
      if (doing === "pen") drawing.cancel();
      const { far, px, py } = between([...fingers.values()]);
      doing = "pinch";
      start = { far: Math.max(far, 1), zoom, at: [(px - x) / zoom, (py - y) / zoom] };
      return;
    }
    drawing = pen();
    if (drawing) {
      doing = "pen";
      drawing.down(...inside(event));
    } else if (event.target === shown) {
      const [px, py] = inside(event);
      doing = "drag";
      start = { px, py, from: [px - x, py - y], moved: false };
      frame.classList.add("dragging");
    }
  });

  frame.addEventListener("pointermove", event => {
    if (!fingers.has(event.pointerId)) return;
    const [px, py] = inside(event);
    fingers.set(event.pointerId, [px, py]);
    if (doing === "pen") {
      // A fast mouse moves further than one event tells
      for (const part of event.getCoalescedEvents?.() ?? []) drawing.move(...inside(part));
      drawing.move(px, py);
    } else if (doing === "drag") {
      start.moved ||= Math.hypot(px - start.px, py - start.py) > TAP;
      if (!start.moved) return;
      x = px - start.from[0];
      y = py - start.from[1];
      fitted = false;
      place();
    } else if (doing === "pinch") {
      const now = between([...fingers.values()]);
      const all = steps();
      zoom = Math.min(all.at(-1), Math.max(all[0], start.zoom * now.far / start.far));
      x = now.px - start.at[0] * zoom;
      y = now.py - start.at[1] * zoom;
      fitted = false;
      place();
    }
  });

  function release(event) {
    if (!fingers.has(event.pointerId)) return;
    const [px, py] = fingers.get(event.pointerId);
    fingers.delete(event.pointerId);
    if (doing === "pen") {
      drawing.up();
    } else if (doing === "drag") {
      frame.classList.remove("dragging");
      if (!start.moved && event.type === "pointerup") onTap(px, py);
    } else if (doing === "pinch" && zoom > 1) {
      // Back to a whole number, so the pixels are equally big again
      set(steps().reduce((best, value) => value >= 1 && Math.abs(value - zoom) < Math.abs(best - zoom) ? value : best, 1), px, py);
    }
    doing = fingers.size ? "done" : null;
  }
  for (const kind of ["pointerup", "pointercancel"]) frame.addEventListener(kind, release);

  const refit = () => { if (fitted) fit(); else place(); };
  new ResizeObserver(refit).observe(frame);

  return {
    step, fit, refit,
    one: () => { if (shown) { zoom = 1; fitted = false; center(); } },
    // Where the picture is: a point of it stands at x + point * zoom
    where: () => ({ x, y, zoom }),
    // keepView: the same picture, only redrawn by an agent. Zoom and place stay.
    show(element, newWidth, newHeight, keepView) {
      const same = keepView && shown && width === newWidth && height === newHeight;
      shown = element;
      width = newWidth;
      height = newHeight;
      shown.draggable = false;
      frame.replaceChildren(shown);
      if (same && !fitted) place(); else fit();
    },
    clear(text = "") {
      shown = null;
      frame.textContent = text;
      onZoom(null);
      onPlace();
    },
  };
}
