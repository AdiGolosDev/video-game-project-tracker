// Shows one sound effect: a film of the game and a button per version of the sound. Used by app.js.
// All versions have the same picture, so switching keeps the place in the film and only the sound changes.
const SPEEDS = { "Normal": 1, "Slow": 0.5, "Very slow": 0.25 };
let sounding = null; // Only one film plays at a time

// The whole film is loaded first: then switching is instant, and jumping in it works in every browser.
async function fetchFilm(address) {
  const response = await fetch(address);
  if (!response.ok) throw new Error("the file is gone");
  return URL.createObjectURL(await response.blob());
}

export function makeFilm(stage, { onversion, onplay, onerror }) {
  const video = document.createElement("video");
  const choices = document.createElement("div");
  const speeds = document.createElement("div");
  const about = document.createElement("div");
  video.controls = video.loop = video.playsInline = true;
  choices.className = speeds.className = "row";
  about.className = "about";
  stage.classList.add("film");
  stage.append(video, choices, about, speeds);

  let item = null;
  let loadedState = null; // The state of the files that is shown or being loaded
  let shownState = null;
  let near = false; // Films are big, so they load when their card comes into view
  let films = {}; // version -> address in memory
  let current = null;
  let speed = 1;
  let buttons = {};

  video.onplay = () => {
    if (sounding && sounding !== video) sounding.pause();
    sounding = video;
    onplay();
  };

  function addButton(parent, label, onclick) {
    const button = document.createElement("button");
    button.textContent = label;
    button.onclick = onclick;
    parent.append(button);
    return button;
  }

  function choose(name) {
    const time = video.currentTime;
    const playing = !video.paused;
    current = name;
    video.src = films[name];
    video.currentTime = time;
    video.playbackRate = video.defaultPlaybackRate = speed;
    if (playing) video.play().catch(() => {});
    for (const [version, button] of Object.entries(buttons)) button.setAttribute("aria-pressed", version === name);
    about.textContent = item.versions.find(version => version.name === name).about;
    onversion(name);
  }

  function drawChoices() {
    choices.replaceChildren();
    buttons = Object.fromEntries(item.versions.map(({ name }) => [name, addButton(choices, name, () => choose(name))]));
    speeds.replaceChildren();
    const choice = Object.entries(SPEEDS).map(([label, value]) => {
      const button = addButton(speeds, label, () => {
        speed = video.playbackRate = video.defaultPlaybackRate = value;
        for (const [other, otherValue] of choice) other.setAttribute("aria-pressed", otherValue === value);
      });
      button.setAttribute("aria-pressed", value === speed);
      return [button, value];
    });
  }

  new IntersectionObserver(entries => {
    near = entries.at(-1).isIntersecting;
    if (near && item) show(item);
  }, { rootMargin: "400px" }).observe(stage);

  async function show(newItem) {
    item = newItem;
    if (!near || item.state === loadedState) return;
    const wanted = loadedState = item.state;
    try {
      const loaded = await Promise.all(item.versions.map(async version => [version.name, await fetchFilm(version.address)]));
      if (wanted !== loadedState) return;
      Object.values(films).forEach(URL.revokeObjectURL);
      films = Object.fromEntries(loaded);
      drawChoices();
      choose(films[current] ? current : films[item.version] ? item.version : item.versions[0].name);
      shownState = wanted;
    } catch (problem) {
      if (wanted !== loadedState) return;
      loadedState = null; // The next refresh tries again
      onerror(`Can't load ${item.name}: ${problem.message}`);
    }
  }
  return {
    show, version: () => current, seen: () => shownState, pause: () => video.pause(),
    watched: () => item?.versions.find(({ name }) => name === current), // { name, address }
  };
}
