"""Two short loops for the demo, composed and played by this file. Nothing is downloaded."""

import array
import json
import math
import os
import sys
import wave

import library
import sync

RATE = 22050
MADE = 1_798_800_000  # A fixed time, so the same song is the same file everywhere
NOTES = {name: number for number, name in enumerate(("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"))}

# One word per step: a note with its octave, "-" holds the one before, "." is silence
SONGS = {
    "slime_bounce_v1": {"step": 0.16, "voices": [
        ("square", 0.16, "G4 . B4 . D5 . B4 . A4 . C5 . E5 - . . G4 . B4 . D5 . G5 . F#5 . D5 . A4 - . . "
                         "C5 . E5 . G5 . E5 . B4 . D5 . G5 - . . A4 . C5 . F#4 . A4 . G4 - . G4 G4 - . ."),
        ("triangle", 0.34, "G2 - . D3 . . G2 . A2 - . E3 . . A2 . G2 - . D3 . . G2 . D3 - . A2 . . D3 . "
                           "C3 - . G2 . . C3 . G2 - . D3 . . G2 . D3 - . A2 . . D3 . G2 - . D3 G2 - . ."),
        ("noise", 0.10, ". . x . " * 16)]},
    "dragon_teatime_v1": {"step": 0.26, "voices": [
        ("square", 0.13, "D4 - - F4 A4 - G4 - F4 - E4 - D4 - - . C4 - - E4 G4 - F4 - E4 - C4 - D4 - - . "
                         "A4 - - C5 D5 - C5 - A4 - G4 - F4 - - . G4 - F4 - E4 - C4 - D4 - - - . . . ."),
        ("triangle", 0.34, "D2 - - - A2 - - - D2 - - - A2 - - - C2 - - - G2 - - - A2 - - - D2 - - - "
                           "D2 - - - F2 - - - G2 - - - D2 - - - C2 - - - A1 - - - D2 - - - A2 - - -")]},
}


def frequency(note):
    return 440 * 2 ** ((NOTES[note[:-1]] - 9) / 12 + int(note[-1]) - 4)


def sounds(line):
    """Yields (first step, steps, note) of a line."""
    steps = line.split()
    for at, word in enumerate(steps):
        if word not in "-.":
            end = at + 1
            while end < len(steps) and steps[end] == "-":
                end += 1
            yield at, end - at, word


def play(song):
    step = round(song["step"] * RATE)
    length = step * len(song["voices"][0][2].split())
    mixed = [0.0] * length
    for kind, loud, line in song["voices"]:
        for at, steps, note in sounds(line):
            count, value = steps * step, 1
            turn = 0 if kind == "noise" else frequency(note) / RATE
            for place in range(count):
                fade = min(1, place / 90, (count - place) / 400) * math.exp(-2.2 * place / count)
                if kind == "noise":
                    value = (value * 1103515245 + 12345) & 0x7FFFFFFF  # Always the same noise
                    sound = (value >> 15 & 0xFF) / 128 - 1
                    fade *= math.exp(-place / 300)
                else:
                    phase = place * turn % 1
                    sound = (1 if phase < 0.25 else -1 / 3) if kind == "square" else 4 * abs(phase - 0.5) - 1
                mixed[at * step + place] += loud * fade * sound
    return array.array("h", (round(32767 * max(-1, min(1, value))) for value in mixed))


def make(folder, small, files):
    """The songs, and what the page needs to draw them without loading them."""
    folder.mkdir(parents=True)
    small.mkdir(exist_ok=True)
    for name, song in SONGS.items():
        samples, file = play(song), folder / f"{name}.wav"
        shape = sync.loudness(samples, RATE)
        if sys.byteorder == "big":
            samples.byteswap()
        with wave.open(str(file), "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(RATE)
            target.writeframes(samples.tobytes())
        os.utime(file, (MADE, MADE))
        key = library.small_id(file.relative_to(files).as_posix(), library.signature(file))
        (small / f"{key}.json").write_text(json.dumps(shape))
