#!/usr/bin/env python3
"""Makes the short film with two versions of a landing sound. Needs ffmpeg, so its result lies in files/ already.

    python3 demo_game/film.py
"""

import array
import json
import math
import random
import subprocess
import tempfile
import wave
from pathlib import Path

FILES = Path(__file__).resolve().parent / "files"
SLIME = FILES / "art/draft/creatures/slime_v1.png"
TARGET = FILES / "music/sfx/review/slime_landing_v1"
SIZE, WIDTH, HEIGHT, GROUND = 48, 384, 216, 178  # Size: of the sprite. Ground: where it lands
FPS, SECONDS, RATE = 30, 2.4, 44100
LANDS = (0.7, 1.4)  # Two landings, the second one softer
ABOUT = {"A": "Wet: a slap, then it sucks itself together", "B": "Bouncy: a short spring, hardly any water"}


def height(at):
    """How far above the ground the slime is."""
    first, second = LANDS
    if at < first:
        return 96 * (1 - (at / first) ** 2)
    if at < second:
        part = (at - first) / (second - first)
        return 62 * 4 * part * (1 - part)
    return 0


def squash(at):
    """Flat right after a landing, then back with a little swing."""
    since = [at - land for land in LANDS if at >= land]
    return 1 - 0.42 * math.exp(-9 * since[-1]) * math.cos(20 * since[-1]) if since else 1.06


def frame(slime, at):
    rows = [bytearray((38, 43, 68) * WIDTH if line < GROUND - 8 else (74, 62, 84) * WIDTH) for line in range(HEIGHT)]
    tall = squash(at)
    high, wide = round(3 * SIZE * tall), round(3 * SIZE / math.sqrt(tall))
    left, top = (WIDTH - wide) // 2, round(GROUND + 12 - height(at)) - high
    for line in range(max(0, top), min(HEIGHT, top + high)):
        source = (line - top) * SIZE // high * SIZE
        for column in range(max(0, left), min(WIDTH, left + wide)):
            pixel = 4 * (source + (column - left) * SIZE // wide)
            if slime[pixel + 3]:
                rows[line][3 * column:3 * column + 3] = slime[pixel:pixel + 3]
    return b"".join(rows)


def sound(version):
    chance, mixed = random.Random(7), [0.0] * round(SECONDS * RATE)
    for land, loud in zip(LANDS, (0.8, 0.5)):
        low = 0.0
        for place in range(round(0.5 * RATE)):
            at = place / RATE
            thud = math.sin(2 * math.pi * (70 * at + 3 * (1 - math.exp(-30 * at)))) * math.exp(-14 * at)
            if version == "A":
                low += (0.09 + 0.25 * math.exp(-25 * at)) * (chance.uniform(-1, 1) - low)
                back = math.sin(2 * math.pi * (160 * at + 500 * at * at)) * math.exp(-((at - 0.2) / 0.06) ** 2)
                value = 0.5 * thud + 1.5 * low * math.exp(-9 * at) + 0.35 * back
            else:
                spring = math.sin(2 * math.pi * (190 * at + 1.6 * math.sin(2 * math.pi * 13 * at))) * math.exp(-7 * at)
                value = 0.55 * thud + 0.5 * spring
            mixed[round(land * RATE) + place] += loud * value * min(1, place / 40)
    return array.array("h", (round(30000 * max(-1, min(1, value))) for value in mixed))


def main():
    slime = subprocess.run(["ffmpeg", "-v", "error", "-i", SLIME, "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    pictures = b"".join(frame(slime, number / FPS) for number in range(round(SECONDS * FPS)))
    TARGET.mkdir(parents=True, exist_ok=True)
    (TARGET / "about.json").write_text(json.dumps(ABOUT, indent=2) + "\n")
    with tempfile.TemporaryDirectory() as folder:
        for version in ABOUT:
            with wave.open(f"{folder}/sound.wav", "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(RATE)
                file.writeframes(sound(version).tobytes())
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
                            "-i", f"{folder}/sound.wav", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
                            "-movflags", "+faststart", "-fflags", "+bitexact", TARGET / f"{version}.mp4"], input=pictures, check=True)


if __name__ == "__main__":
    main()
