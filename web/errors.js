// Loaded before everything else: if a script of the page stops, he reads that instead of seeing an empty page.
// A plain script on its own, so it still works when the others don't.
function say(problem) {
  const box = document.querySelector("#error");
  box.textContent = `Something on this page stopped working. Reload it. If that doesn't help, show this to your agent: ${problem}`;
  box.hidden = false;
}
// true: also hears about files that can't be loaded
addEventListener("error", event => {
  if (event.target instanceof HTMLScriptElement) say(`${new URL(event.target.src).pathname} can't be loaded`);
  else if (event.error) say(`${event.message} (${new URL(event.filename || location.href).pathname}, line ${event.lineno})`);
}, true);
addEventListener("unhandledrejection", event => say(event.reason?.message ?? event.reason));
