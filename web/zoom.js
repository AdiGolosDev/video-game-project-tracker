// Zoom and drag for one enlarged picture. Used by app.js.
// Zoom steps are whole numbers from 1 up, so all pixels of pixel art stay equally big.
const STEPS = [0.1, 0.25, 0.5, 0.75, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64];
const LONGEST = 30000; // Browsers struggle with even bigger pictures
const WHEEL_STEP = 40; // How far to scroll for one zoom step
const MARGIN = 60; // This much of the picture always stays in the window

export function makeZoom(frame, onZoom) {
  let image = null;
  let zoom = 1;
  let x = 0;
  let y = 0;
  let fitted = true; // Follows the window size until the user zooms
  let scrolled = 0;

  function place() {
    if (!image) return;
    const width = image.naturalWidth * zoom;
    const height = image.naturalHeight * zoom;
    x = Math.min(frame.clientWidth - MARGIN, Math.max(MARGIN - width, x));
    y = Math.min(frame.clientHeight - MARGIN, Math.max(MARGIN - height, y));
    image.style.width = `${width}px`;
    image.style.height = `${height}px`;
    image.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    // Shrunk pictures look better smoothed, enlarged ones must stay sharp
    image.classList.toggle("crisp", zoom >= 1);
    onZoom(zoom);
  }

  function center() {
    x = (frame.clientWidth - image.naturalWidth * zoom) / 2;
    y = (frame.clientHeight - image.naturalHeight * zoom) / 2;
    place();
  }

  function fit() {
    if (!image) return;
    const room = Math.min((frame.clientWidth - 130) / image.naturalWidth, (frame.clientHeight - 20) / image.naturalHeight);
    zoom = room > 1 ? Math.floor(room) : room;
    fitted = true;
    center();
  }

  // Zooms so that the point under (px, py) stays where it is
  function set(value, px = frame.clientWidth / 2, py = frame.clientHeight / 2) {
    if (!image) return;
    x = px - (px - x) * value / zoom;
    y = py - (py - y) * value / zoom;
    zoom = value;
    fitted = false;
    place();
  }

  function step(direction, px, py) {
    if (!image) return;
    const most = LONGEST / Math.max(image.naturalWidth, image.naturalHeight);
    const steps = STEPS.filter(value => value <= Math.max(1, most));
    const next = direction > 0 ? steps.find(value => value > zoom + 0.001) : steps.findLast(value => value < zoom - 0.001);
    if (next) set(next, px, py);
  }

  frame.addEventListener("wheel", event => {
    event.preventDefault();
    // A pinch on the trackpad arrives as very small wheel moves with ctrlKey
    const moved = event.deltaY * (event.ctrlKey ? 8 : 1) * (event.deltaMode === 1 ? WHEEL_STEP : 1);
    if (moved * scrolled < 0) scrolled = 0;
    scrolled += moved;
    if (Math.abs(scrolled) < WHEEL_STEP) return;
    const box = frame.getBoundingClientRect();
    step(scrolled < 0 ? 1 : -1, event.clientX - box.left, event.clientY - box.top);
    scrolled = 0;
  }, { passive: false });

  frame.addEventListener("pointerdown", event => {
    if (!image || event.button !== 0 || event.target !== image) return;
    const from = [event.clientX - x, event.clientY - y];
    // The picture itself catches the mouse, so letting go never counts as a click next to it
    image.setPointerCapture(event.pointerId);
    frame.classList.add("dragging");
    const move = next => {
      if (!(next.buttons & 1)) return stop();
      x = next.clientX - from[0];
      y = next.clientY - from[1];
      fitted = false;
      place();
    };
    const stop = () => {
      frame.classList.remove("dragging");
      frame.removeEventListener("pointermove", move);
    };
    frame.addEventListener("pointermove", move);
    frame.addEventListener("lostpointercapture", stop, { once: true });
  });

  new ResizeObserver(() => { if (fitted) fit(); else place(); }).observe(frame);

  return {
    step, fit,
    one: () => { if (image) { zoom = 1; fitted = false; center(); } },
    // keepView: the same picture, only redrawn by an agent. Zoom and place stay.
    show(newImage, keepView) {
      const same = keepView && image?.naturalWidth === newImage.naturalWidth && image?.naturalHeight === newImage.naturalHeight;
      image = newImage;
      image.draggable = false;
      frame.replaceChildren(image);
      if (same && !fitted) place(); else fit();
    },
    clear(text = "") {
      image = null;
      frame.textContent = text;
      onZoom(null);
    },
  };
}
