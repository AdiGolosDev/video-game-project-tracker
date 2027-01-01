// Opens a GIF frame by frame, so it can be paused and every frame has the number it has in the file.
// Browsers only play them. Frames are decoded when they are needed, because a long GIF would fill the memory.
const KEPT_BYTES = 48e6; // For whole frames that are kept to jump to
const LONGEST_SIDE = 4096;

// Returns { width, height, delays, draw(context, index) }. delays are in milliseconds.
export function openGif(buffer) {
  const data = new Uint8Array(buffer);
  const word = at => data[at] | data[at + 1] << 8;
  if (data[0] !== 0x47 || data[1] !== 0x49 || data[2] !== 0x46) throw new Error("Not a GIF");
  const width = word(6);
  const height = word(8);
  if (!width || !height || width > LONGEST_SIDE || height > LONGEST_SIDE) throw new Error("Too big");

  // Colours as one number per pixel, in the order of bytes that a canvas wants
  function palette(at, size) {
    const colours = new Uint32Array(256);
    for (let index = 0; index < size; index++, at += 3) colours[index] = (0xff000000 | data[at + 2] << 16 | data[at + 1] << 8 | data[at]) >>> 0;
    return colours;
  }
  function skip(at) {
    while (data[at]) at += data[at] + 1;
    return at + 1;
  }

  const frames = [];
  let at = 13;
  let common = null;
  if (data[10] & 128) {
    common = palette(at, 2 << (data[10] & 7));
    at += 3 * (2 << (data[10] & 7));
  }
  let control = {};
  while (at < data.length && data[at] !== 0x3b) {
    if (data[at] === 0x21) {
      if (data[at + 1] === 0xf9) {
        const flags = data[at + 3];
        control = { disposal: flags >> 2 & 7, delay: word(at + 4) * 10, clear: flags & 1 ? data[at + 6] : -1 };
      }
      at = skip(at + 2);
    } else if (data[at] === 0x2c) {
      const flags = data[at + 9];
      const frame = { x: word(at + 1), y: word(at + 3), width: word(at + 5), height: word(at + 7), interlaced: Boolean(flags & 64), colours: common, disposal: 0, delay: 0, clear: -1, ...control };
      at += 10;
      if (flags & 128) {
        frame.colours = palette(at, 2 << (flags & 7));
        at += 3 * (2 << (flags & 7));
      }
      frame.at = at;
      at = skip(at + 1);
      // A file that was cut off still shows what is there
      if (at <= data.length && frame.colours && frame.x + frame.width <= width && frame.y + frame.height <= height) frames.push(frame);
      control = {};
    } else {
      break;
    }
  }
  if (!frames.length) throw new Error("No picture in this GIF");

  const indices = new Uint8Array(Math.max(...frames.map(frame => frame.width * frame.height)));
  const before = new Uint16Array(4096);
  const last = new Uint8Array(4096);
  const stack = new Uint8Array(4097);

  // Unpacks the colour numbers of one frame (LZW). Returns how many there were.
  function unpack(frame) {
    const size = frame.width * frame.height;
    const least = data[frame.at];
    const reset = 1 << least;
    let at = frame.at + 1;
    let block = data[at++];
    let bits = 0;
    let held = 0;
    let wide = least + 1;
    let next = reset + 2;
    let old = -1;
    let first = 0;
    let done = 0;
    for (let code = 0; code < reset; code++) last[code] = code;
    while (done < size) {
      while (held < wide) {
        if (!block) {
          block = data[at++];
          if (!block) return done;
        }
        bits |= data[at++] << held;
        held += 8;
        block--;
      }
      let code = bits & (1 << wide) - 1;
      bits >>>= wide;
      held -= wide;
      if (code === reset) {
        wide = least + 1;
        next = reset + 2;
        old = -1;
        continue;
      }
      if (code === reset + 1 || code > next) return done;
      if (old < 0) {
        indices[done++] = first = code;
        old = code;
        continue;
      }
      const whole = code;
      let depth = 0;
      if (code === next) {
        stack[depth++] = first;
        code = old;
      }
      while (code >= reset) {
        stack[depth++] = last[code];
        code = before[code];
      }
      first = code;
      indices[done++] = first;
      while (depth && done < size) indices[done++] = stack[--depth];
      if (next < 4096) {
        before[next] = old;
        last[next++] = first;
        if (next === 1 << wide && wide < 12) wide++;
      }
      old = whole;
    }
    return done;
  }

  const pixels = new ImageData(width, height);
  const canvas = new Uint32Array(pixels.data.buffer);
  const every = Math.max(8, Math.ceil(frames.length * width * height * 4 / KEPT_BYTES));
  const kept = new Map(); // index -> the canvas before this frame is painted
  let shown = -1;
  let under = null; // What was there before a frame that has to be taken away again

  function paint(index) {
    const old = frames[index - 1];
    if (old?.disposal === 2) {
      for (let y = old.y; y < old.y + old.height; y++) canvas.fill(0, y * width + old.x, y * width + old.x + old.width);
    } else if (old?.disposal === 3 && under) {
      canvas.set(under);
    }
    if (index % every === 0 && !kept.has(index)) kept.set(index, canvas.slice());
    const frame = frames[index];
    under = frame.disposal === 3 ? canvas.slice() : null;
    const count = unpack(frame);
    const rows = frame.interlaced ? [[0, 8], [4, 8], [2, 4], [1, 2]].flatMap(([start, step]) =>
      Array.from({ length: Math.max(0, Math.ceil((frame.height - start) / step)) }, (_, row) => start + row * step)) : null;
    for (let row = 0, from = 0; row < frame.height; row++) {
      let to = (frame.y + (rows ? rows[row] : row)) * width + frame.x;
      for (let x = 0; x < frame.width && from < count; x++, from++, to++) {
        if (indices[from] !== frame.clear) canvas[to] = frame.colours[indices[from]];
      }
    }
    shown = index;
  }

  return {
    width, height,
    // Browsers play frames without a useful delay slowly, too
    delays: frames.map(({ delay }) => delay < 20 ? 100 : delay),
    draw(context, index) {
      if (index < shown || index - shown > every) {
        const start = Math.max(...[...kept.keys()].filter(known => known <= index), -1);
        if (start > shown || index < shown) {
          if (start >= 0) canvas.set(kept.get(start));
          else canvas.fill(0);
          // The kept canvas is already without the frame before it
          shown = Math.max(start, 0) - 1;
          const frame = frames[shown];
          if (frame) paintAgain(shown + 1);
          else paint(0);
        }
      }
      while (shown < index) paint(shown + 1);
      context.putImageData(pixels, 0, 0);
    },
  };

  // Continues from a kept canvas, where the frame before is already taken away
  function paintAgain(index) {
    const old = frames[index - 1];
    const { disposal } = old;
    old.disposal = 0;
    try {
      paint(index);
    } finally {
      old.disposal = disposal;
    }
  }
}
