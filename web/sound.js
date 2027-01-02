// Waveforms and cut-outs of decoded songs. Used by part.js and marks.js.
import { colour } from "/icons.js";

const PER_SECOND = 50; // How finely the loudness is measured

export const clock = seconds => {
  const tenths = Math.round(seconds * 10);
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths % 600 / 10)).padStart(2, "0")}.${tenths % 10}`;
};

// To the millisecond, for films
export const exact = seconds => {
  const all = Math.round(seconds * 1000);
  return `${Math.floor(all / 60000)}:${String(Math.floor(all % 60000 / 1000)).padStart(2, "0")}.${String(all % 1000).padStart(3, "0")}`;
};

// The loudness of the first channel, so many times a second, from 0 to 1
export function loudness(buffer, perSecond = PER_SECOND) {
  const samples = buffer.getChannelData(0);
  const size = buffer.sampleRate / perSecond;
  const bars = new Float32Array(Math.ceil(samples.length / size));
  let loudest = 0.001;
  for (let bar = 0; bar < bars.length; bar++) {
    const from = Math.floor(bar * size);
    const to = Math.min(samples.length, Math.floor(from + size));
    let sum = 0;
    for (let at = from; at < to; at++) sum += samples[at] * samples[at];
    bars[bar] = Math.sqrt(sum / Math.max(1, to - from));
    loudest = Math.max(loudest, bars[bar]);
  }
  return bars.map(bar => bar / loudest);
}

// Draws the time from..to. parts: [{ from, to, number, strong }], now: the place that sounds, or null. lines: where pictures of a film begin
export function drawSound(context, { width, height, bars, from, to, parts = [], now = null, perSecond = PER_SECOND, lines = [] }) {
  const at = time => (time - from) / (to - from) * width;
  context.clearRect(0, 0, width, height);
  for (const part of parts) {
    context.globalAlpha = part.strong ? 0.3 : 0.14;
    context.fillStyle = colour("mark");
    context.fillRect(at(part.from), 0, Math.max(2, at(part.to) - at(part.from)), height);
  }
  context.globalAlpha = 1;
  context.fillStyle = colour("rule");
  for (const line of lines) context.fillRect(Math.round(at(line)), 0, 1, height);
  const step = Math.max(3, width / ((to - from) * perSecond));
  for (let x = 0; x < width; x += step) {
    const first = Math.floor((from + x / width * (to - from)) * perSecond);
    const last = Math.max(first + 1, Math.floor((from + (x + step) / width * (to - from)) * perSecond));
    let loud = 0;
    for (let bar = first; bar < last; bar++) loud = Math.max(loud, bars[bar] ?? 0);
    const size = Math.max(2, loud * (height - 8));
    const time = from + (x + step / 2) / width * (to - from);
    context.fillStyle = parts.some(part => part.strong && time >= part.from && time <= part.to) ? colour("mark") : now !== null && time <= now ? colour("main") : colour("quiet");
    context.fillRect(x, (height - size) / 2, step * 0.66, size);
  }
  for (const part of parts) {
    context.fillStyle = colour("mark");
    for (const edge of [part.from, part.to]) context.fillRect(Math.min(width - 2, Math.max(0, at(edge) - 1)), 0, 2, height);
    if (!part.number) continue;
    const x = Math.min(width - 11, Math.max(11, at((part.from + part.to) / 2)));
    context.beginPath();
    context.arc(x, 12, 10, 0, 7);
    context.fill();
    context.fillStyle = colour("on-mark");
    context.font = "700 12px system-ui, sans-serif";
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.fillText(part.number, x, 12.5);
  }
  if (now !== null && now >= from && now <= to) {
    context.fillStyle = colour("text");
    context.fillRect(at(now) - 1, 0, 2, height);
  }
}

// A picture of the whole song with one part marked, for the agents
export function pictureOf(buffer, part) {
  const canvas = document.createElement("canvas");
  canvas.width = 1200;
  canvas.height = 200;
  const context = canvas.getContext("2d");
  drawSound(context, { width: 1200, height: 200, bars: loudness(buffer), from: 0, to: buffer.duration, parts: [{ ...part, strong: true }] });
  context.globalCompositeOperation = "destination-over";
  context.fillStyle = colour("page");
  context.fillRect(0, 0, 1200, 200);
  return canvas;
}

// Cuts out the sound from..to (seconds) as a WAV file
export function wavOf(buffer, from, to) {
  const channels = Math.min(2, buffer.numberOfChannels);
  const first = Math.max(0, Math.round(from * buffer.sampleRate));
  const length = Math.min(buffer.length, Math.round(to * buffer.sampleRate)) - first;
  const size = length * channels * 2;
  const view = new DataView(new ArrayBuffer(44 + size));
  const text = (at, letters) => [...letters].forEach((letter, index) => view.setUint8(at + index, letter.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + size, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, channels, true);
  view.setUint32(24, buffer.sampleRate, true);
  view.setUint32(28, buffer.sampleRate * channels * 2, true);
  view.setUint16(32, channels * 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, size, true);
  for (let channel = 0; channel < channels; channel++) {
    const samples = buffer.getChannelData(channel);
    for (let index = 0; index < length; index++) {
      const value = Math.max(-1, Math.min(1, samples[first + index]));
      view.setInt16(44 + (index * channels + channel) * 2, value * 32767, true);
    }
  }
  return new Blob([view], { type: "audio/wav" });
}

// The content of a file as text, without its beginning "data:...,"
export const asText = blob => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.split(",")[1]);
  reader.onerror = () => reject(reader.error);
  reader.readAsDataURL(blob);
});
