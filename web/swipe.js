// Puts something at the bottom of the screen away with a swipe down. Used by app.js for the player.
const SURE = 8; // Pixels. Before that a finger only trembles
const ENOUGH = 0.6; // This much of its height, or
const FLICK = 40; // a short one of at least so many pixels
const FAST = 0.6; // and so many pixels in a millisecond

/** away(): it was swiped off. A short swipe, a sideways one or a second finger changes nothing, and sliders keep their finger. */
export function swipeDown(box, away) {
  let finger = null; // { id, x, y, at, sure }

  function settle() {
    finger = null;
    box.classList.remove("moving");
    box.style.transform = "";
  }

  box.addEventListener("pointerdown", event => {
    if (finger) return settle();
    if (!event.isPrimary || event.pointerType === "mouse" || event.target.closest("input[type=range]")) return;
    finger = { id: event.pointerId, x: event.clientX, y: event.clientY, at: event.timeStamp, sure: false };
  });
  box.addEventListener("pointermove", event => {
    if (event.pointerId !== finger?.id) return;
    const down = event.clientY - finger.y;
    const aside = Math.abs(event.clientX - finger.x);
    if (!finger.sure) {
      if (Math.max(Math.abs(down), aside) < SURE) return;
      if (down <= aside) return settle();
      finger.sure = true;
      box.setPointerCapture(finger.id);
      box.classList.add("moving");
    }
    box.style.transform = `translateY(${Math.max(0, down)}px)`;
  });
  box.addEventListener("pointerup", event => {
    if (event.pointerId !== finger?.id) return;
    const down = event.clientY - finger.y;
    const fast = down >= FLICK && down / Math.max(1, event.timeStamp - finger.at) >= FAST;
    const gone = finger.sure && (fast || down >= box.offsetHeight * ENOUGH);
    settle();
    if (gone) away();
  });
  box.addEventListener("pointercancel", event => { if (event.pointerId === finger?.id) settle(); });
}
