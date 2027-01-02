// Small pictures, and strips of frames that are too wide for a graphics chip in one piece.
// A whole strip can have 13,000 pixels. Many phones show nothing at all from 4,096 on, so it is never given to them as a whole.
const SIDE = 360; // Of a small picture, in real pixels
const PIECE = 2048; // The widest single piece of a strip
const PLAIN = { willReadFrequently: true }; // Drawn by the processor, which has no such limit

export const isStrip = ({ width, height }) => width > 3 * height;
export const isWide = image => isStrip({ width: image.naturalWidth, height: image.naturalHeight });

// Says that there is more to the right
export function cutSign() {
  const sign = document.createElement("span");
  sign.className = "cut";
  sign.textContent = "…";
  sign.setAttribute("aria-hidden", "true");
  return sign;
}

/** A canvas for a whole picture. Use this one's context, the first choice counts for good. */
export function canvasFor({ width, height }) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return { canvas, context: canvas.getContext("2d", width > PIECE ? PLAIN : undefined) };
}

/** What goes on the screen for an image or canvas: itself, or the strip in pieces side by side. */
export function inPieces(source, { width, height }, name = "") {
  if (width <= PIECE || !isStrip({ width, height })) return source;
  const whole = document.createElement("span");
  whole.className = "pieces";
  whole.setAttribute("role", "img");
  whole.setAttribute("aria-label", name);
  for (let x = 0; x < width; x += PIECE) {
    const { canvas, context } = canvasFor({ width: Math.min(PIECE, width - x), height });
    context.drawImage(source, x, 0, canvas.width, height, 0, 0, canvas.width, height);
    canvas.style.width = `${canvas.width / width * 100}%`;
    whole.append(canvas);
  }
  return whole;
}

/** How big it is on the page */
export function setSize(shown, width, height) {
  if (shown.tagName === "IMG") [shown.width, shown.height] = [width, height];
  else [shown.style.width, shown.style.height] = [`${width}px`, `${height}px`];
}

const drawn = new Map(); // address -> a promise of the small picture

/** { small: a canvas, strip }. Of a strip it is the square at its beginning. */
export function shrink(address) {
  if (!drawn.has(address)) {
    const making = new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => {
        const { naturalWidth: width, naturalHeight: height } = image;
        const strip = isWide(image);
        const part = strip ? height : width;
        const scale = Math.min(1, SIDE / Math.max(part, height));
        const small = document.createElement("canvas");
        small.width = Math.max(1, Math.round(part * scale));
        small.height = Math.max(1, Math.round(height * scale));
        small.getContext("2d", PLAIN).drawImage(image, 0, 0, part, height, 0, 0, small.width, small.height);
        resolve({ small, strip });
      };
      image.onerror = () => reject(new Error("no picture"));
      image.src = address;
    });
    drawn.set(address, making);
    making.catch(() => drawn.delete(address)); // The next one tries again
  }
  return drawn.get(address);
}
