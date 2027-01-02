#!/usr/bin/env python3
"""Makes the short films with a landing slime, one folder per round. Needs ffmpeg, so the results lie in files/ already.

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
SIZE, WIDTH, HEIGHT, GROUND = 48, 384, 216, 178  # Size: of the sprite. Ground: where it lands
FPS, SECONDS, RATE = 30, 2.4, 44100
LANDS = (0.7, 1.4)  # Two landings, the second one softer
# loud: of the two landings
ROUNDS = {
    "slime_landing_v1": {"slime": "slime_v1", "loud": (0.8, 0.5), "versions": {
        "A": "Wet: a slap, then it sucks itself together", "B": "Bouncy: a short spring, hardly any water"}},
    "slime_landing_v2": {"slime": "slime_v2", "loud": (0.34, 0.15), "versions": {
        "A": "Wet, but softer: a small plop from a few metres, the second one is softer still"}},
    "slime_landing_v3": {"slime": "slime_v3", "loud": (0.34, 0.15), "versions": {
        "A": "The same sound as in round 2, with the new slime"}},
}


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


def sound(version, loud_ones, soft):
    chance, mixed = random.Random(7), [0.0] * round(SECONDS * RATE)
    for land, loud in zip(LANDS, loud_ones):
        low = 0.0
        for place in range(round(0.5 * RATE)):
            at = place / RATE
            thud = math.sin(2 * math.pi * (70 * at + 3 * (1 - math.exp(-30 * at)))) * math.exp(-14 * at)
            if soft:
                # No deep blow: a small low "plop", a short wet slap, and the sucking sound stays
                plop = math.sin(2 * math.pi * (150 * at + 2.2 * (1 - math.exp(-28 * at)))) * math.exp(-26 * at)
                low += (0.07 + 0.12 * math.exp(-30 * at)) * (chance.uniform(-1, 1) - low)
                back = math.sin(2 * math.pi * (190 * at + 520 * at * at)) * math.exp(-((at - 0.17) / 0.05) ** 2)
                value = 0.45 * plop + 1.5 * low * math.exp(-13 * at) + 0.3 * back
            elif version == "A":
                low += (0.09 + 0.25 * math.exp(-25 * at)) * (chance.uniform(-1, 1) - low)
                back = math.sin(2 * math.pi * (160 * at + 500 * at * at)) * math.exp(-((at - 0.2) / 0.06) ** 2)
                value = 0.5 * thud + 1.5 * low * math.exp(-9 * at) + 0.35 * back
            else:
                spring = math.sin(2 * math.pi * (190 * at + 1.6 * math.sin(2 * math.pi * 13 * at))) * math.exp(-7 * at)
                value = 0.55 * thud + 0.5 * spring
            mixed[round(land * RATE) + place] += loud * value * min(1, place / 40)
    return array.array("h", (round(30000 * max(-1, min(1, value))) for value in mixed))


def make(name, made):
    slime = subprocess.run(["ffmpeg", "-v", "error", "-i", next((FILES / "art").glob(f"*/creatures/{made['slime']}.png")), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                           capture_output=True, check=True).stdout
    pictures = b"".join(frame(slime, number / FPS) for number in range(round(SECONDS * FPS)))
    target = FILES / "music/sfx/review" / name
    target.mkdir(parents=True, exist_ok=True)
    (target / "about.json").write_text(json.dumps(made["versions"], indent=2) + "\n")
    with tempfile.TemporaryDirectory() as folder:
        for version in made["versions"]:
            with wave.open(f"{folder}/sound.wav", "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(RATE)
                file.writeframes(sound(version, made["loud"], name != "slime_landing_v1").tobytes())
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
                            "-i", f"{folder}/sound.wav", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
                            "-movflags", "+faststart", "-fflags", "+bitexact", target / f"{version}.mp4"], input=pictures, check=True)


def main():
    for name, made in ROUNDS.items():
        make(name, made)


if __name__ == "__main__":
    main()
