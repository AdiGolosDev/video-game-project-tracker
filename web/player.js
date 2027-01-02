// Plays one song at a time and draws its waveform. Used by app.js.
// It uses Web Audio instead of an <audio> element, because only that repeats a loop without a gap.
// It plays a small copy, because the originals are big. The original is one click away for judging loops.
import { colour } from "/icons.js";

const RATE = 48000;
const KEPT = 4; // Decoded songs are big, so only the last few stay in memory

const decoded = new Map(); // address -> promise of the decoded song
const peaks = new Map(); // address -> promise of { bars, duration }, small, so always kept
let context = null;
let volume = null;
let node = null; // What is sounding right now
let startedAt = 0;
let order = 0; // Counts play requests: a slow download never starts over a newer song

export const player = {
  key: null, source: null, small: null, state: null, name: "", duration: 0, position: 0,
  playing: false,
  part: null, // [from, to] in seconds: only this part, again and again
  loop: localStorage.loop !== "off",
  original: localStorage.original === "on",
  volume: Number(localStorage.volume ?? 0.8),
  onchange: () => {},
};

function decode(source) {
  if (!decoded.has(source)) {
    const loading = fetch(source).then(async response => {
      if (!response.ok) throw new Error("The file is gone");
      return new OfflineAudioContext(2, 1, RATE).decodeAudioData(await response.arrayBuffer());
    });
    loading.catch(() => decoded.delete(source));
    decoded.set(source, loading);
    if (decoded.size > KEPT) decoded.delete(decoded.keys().next().value);
  }
  return decoded.get(source);
}

// The sync calculated the bars already, so nothing big is loaded to draw them.
export function waveform(address) {
  if (!peaks.has(address)) {
    const loading = fetch(address).then(response => {
      if (!response.ok) throw new Error("The waveform is gone");
      return response.json();
    });
    loading.catch(() => peaks.delete(address));
    peaks.set(address, loading);
  }
  return peaks.get(address);
}

// An older browser may not know the format of the small copy.
export function openSong(song) {
  if (player.original || !song.small) return decode(song.source);
  return decode(song.small).catch(() => decode(song.source));
}

function silence() {
  if (!node) return;
  node.onended = null;
  node.stop();
  node.disconnect();
  node = null;
}

export function now() {
  if (!player.playing || !node) return player.position;
  const at = context.currentTime - startedAt;
  const { part } = player;
  return part ? part[0] + (at - part[0]) % (part[1] - part[0]) : at % player.duration;
}

export async function play(song, from, part = null) {
  const request = ++order;
  // Browsers only allow sound after a click, so the context is made here
  context ??= new AudioContext({ sampleRate: RATE });
  if (!volume) {
    volume = context.createGain();
    volume.gain.value = player.volume;
    volume.connect(context.destination);
  }
  const wake = context.resume();
  const buffer = await openSong(song);
  await wake;
  if (request !== order) return;
  silence();
  const start = from ?? (player.source === song.source ? player.position : 0);
  node = context.createBufferSource();
  node.buffer = buffer;
  node.loop = player.loop || Boolean(part);
  if (part) [node.loopStart, node.loopEnd] = part;
  node.connect(volume);
  node.onended = () => {
    node = null;
    Object.assign(player, { playing: false, position: 0 });
    player.onchange();
  };
  node.start(0, start);
  startedAt = context.currentTime - start;
  Object.assign(player, { key: song.key, source: song.source, small: song.small, state: song.state, name: song.name, duration: buffer.duration, position: start, playing: true, part });
  player.onchange();
}

export function pause() {
  order++;
  player.position = now();
  player.playing = false;
  silence();
  player.onchange();
}

/** Ends it and forgets the song. One that is still loading doesn't start any more. */
export function stop() {
  order++;
  silence();
  Object.assign(player, { key: null, source: null, small: null, state: null, name: "", duration: 0, position: 0, playing: false, part: null });
  player.onchange();
}

export function seek(share) {
  const position = Math.min(share, 0.9999) * player.duration;
  if (player.playing) return play(player, position);
  player.position = position;
  player.onchange();
}

export function setLoop(on) {
  player.loop = on;
  localStorage.loop = on ? "on" : "off";
  if (node) node.loop = on || Boolean(player.part);
}

// Goes on at the same place with the other file.
export function setOriginal(on) {
  player.original = on;
  localStorage.original = on ? "on" : "off";
  if (player.playing) return play(player, now(), player.part);
}

export function setVolume(value) {
  player.volume = localStorage.volume = value;
  if (volume) volume.gain.value = value;
}

export function drawWave(canvas, shape, share, rest = "quiet") {
  const width = canvas.width = canvas.clientWidth * devicePixelRatio;
  const height = canvas.height = canvas.clientHeight * devicePixelRatio;
  const pen = canvas.getContext("2d");
  const step = width / shape.bars.length;
  shape.bars.forEach((bar, index) => {
    const size = Math.max(2, bar * height);
    pen.fillStyle = (index + 0.5) / shape.bars.length <= share ? colour("main") : colour(rest);
    pen.fillRect(index * step, (height - size) / 2, Math.max(1, step * 0.65), size);
  });
}
