"""The songs of the demo in all their rounds, composed and played by this file. Nothing is downloaded."""

import array
import json
import math
import os
import sys
import wave

from game_tracker import library
import sync

RATE = 22050
NOTES = {name: number for number, name in enumerate(("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"))}

# One word per step: a note with its octave, "-" holds the one before, "." is silence.
# made: a fixed time, so the same song is the same file everywhere
SONGS = {
    "slime_bounce_v1": {"made": 1_798_800_000, "step": 0.16, "voices": [
        ("square", 0.16, "G4 . B4 . D5 . B4 . A4 . C5 . E5 - . . G4 . B4 . D5 . G5 . F#5 . D5 . A4 - . . "
                         "C5 . E5 . G5 . E5 . B4 . D5 . G5 - . . A4 . C5 . F#4 . A4 . G4 - . G4 G4 - . ."),
        ("triangle", 0.34, "G2 - . D3 . . G2 . A2 - . E3 . . A2 . G2 - . D3 . . G2 . D3 - . A2 . . D3 . "
                           "C3 - . G2 . . C3 . G2 - . D3 . . G2 . D3 - . A2 . . D3 . G2 - . D3 G2 - . ."),
        ("noise", 0.10, ". . x . " * 16)]},
    "dragon_teatime_v1": {"made": 1_798_800_000, "step": 0.26, "voices": [
        ("square", 0.13, "D4 - - F4 A4 - G4 - F4 - E4 - D4 - - . C4 - - E4 G4 - F4 - E4 - C4 - D4 - - . "
                         "A4 - - C5 D5 - C5 - A4 - G4 - F4 - - . G4 - F4 - E4 - C4 - D4 - - - . . . ."),
        ("triangle", 0.34, "D2 - - - A2 - - - D2 - - - A2 - - - C2 - - - G2 - - - A2 - - - D2 - - - "
                           "D2 - - - F2 - - - G2 - - - D2 - - - C2 - - - A1 - - - D2 - - - A2 - - -")]},
    "slime_bounce_v2": {"made": 1_798_891_200, "step": 0.16, "voices": [
        # The old tune with a new end, a darker middle part, and the tune again from above
        ("square", 0.16, "G4 . B4 . D5 . B4 . A4 . C5 . E5 - . . G4 . B4 . D5 . G5 . F#5 . D5 . A4 - . . "
                         "C5 . E5 . G5 . E5 . B4 . D5 . G5 - . . A4 . C5 . F#4 . A4 . G4 . D5 C5 B4 . A4 F#4 "
                         "E4 - . G4 . B4 - . A4 - . F#4 . D4 - . C5 - . B4 . A4 - . B4 . D#5 . F#5 - . . "
                         "G5 . D5 . B4 . D5 . E5 . C5 . A4 . C5 E5 D5 F#5 A5 . F#5 . D5 . B5 - G5 . D5 . F#4 A4"),
        ("square", 0.07, ". . . . . . . . " * 4 + ". . C4 . . . C4 . . . B3 . . . B3 . . . F#4 . . . F#4 . . . B3 . . . D4 . "
                         "B3 - - - - - - . F#3 - - - - - - . E4 - - - - - - . D#4 - - - - - - . "
                         "B4 . G4 . D4 . G4 . C5 . G4 . E4 . G4 . A4 . D5 . A4 . F#4 . D5 - B4 . G4 . D4 ."),
        ("triangle", 0.34, "G2 - . D3 . . G2 . A2 - . E3 . . A2 . G2 - . D3 . . G2 . D3 - . A2 . . D3 . "
                           "C3 - . G2 . . C3 . G2 - . D3 . . G2 . D3 - . A2 . . D3 . G2 - B2 . D3 - F#2 . "
                           "E2 - - . E3 . B2 . D2 - - . D3 . A2 . A2 - - . E3 . A2 . B2 - - . F#3 . D#3 . "
                           "G2 . G3 . D3 . G3 . C3 . G3 . E3 . C3 . D3 . A3 . F#3 . D3 . G2 - D3 . G2 . A2 F#2"),
        ("noise", 0.10, ". . x . " * 14 + ". . x . x x x . " + ". . . . x . . . " * 3 + "x . x . x x x x " + ". . x . . . x x " * 4)]},
    "dragon_fury_v2": {"made": 1_798_891_200, "step": 0.125, "voices": [
        # A low riff that never rests, with the tritone D - G#. The tune comes after four bars, and again an octave higher
        ("saw", 0.22, "D2 D2 . D2 D#2 . D2 . D2 D2 . D2 G#2 - G2 - D2 D2 . D2 F2 . D2 . C2 C2 . C2 C#2 - - . " * 4
                      + "A#1 A#1 . A#1 F2 . A#1 . A#1 A#1 . A#1 E2 - F2 - C2 C2 . C2 G2 . C2 . C2 C2 . C2 F#2 - G2 - "
                        "G1 G1 . G1 D2 . G1 . G1 G1 . G1 C#2 - D2 - A1 A1 . A1 E2 . A1 . A1 - A#1 - B1 - C#2 - "
                      + "D2 D2 . D2 D#2 . D2 . D2 D2 . D2 G#2 - G2 - D2 D2 . D2 F2 . D2 . C2 C2 . C2 C#2 - - . " * 2),
        ("organ", 0.13, ". " * 32 + "D3 - - - - - - - - - - - G#3 - G3 - F3 - - - - - - - E3 - - - C#3 - - - " * 3
                        + "D3 - - - - - - - F3 - - - - - - - E3 - - - - - - - G3 - - - - - - - "
                          "D3 - - - - - - - G3 - - - - - - - C#3 - - - - - - - E3 - - - G3 - - - "
                        + "A3 - - - - - - - - - - - G#3 - G3 - A3 - - - - - - - G3 - - - E3 - - - " * 2),
        ("square", 0.12, ". " * 64 + "D4 - - - F4 - E4 D4 G#4 - - - G4 - F4 - E4 - - - F4 - E4 C#4 D4 - - - - - . . "
                         "D4 - - - F4 - G4 A4 A#4 - - - A4 - G#4 - A4 - - - G4 F4 E4 C#4 D4 - - - - - . . "
                         "A#4 - - A4 A#4 - D5 - C5 - A#4 - A4 - F4 - G4 - - F#4 G4 - C5 - A#4 - G4 - E4 - C4 - "
                         "A#4 - - A4 G4 - D5 - C#5 - A#4 - G4 - D4 - C#4 - E4 - G4 - A#4 - C#5 - E5 - G5 - E5 C#5 "
                         "D5 - - - F5 - E5 D5 G#5 - - - G5 - F5 - E5 - - - F5 - E5 C#5 D5 - - - - - A4 - "
                         "D5 - - - F5 - G5 A5 A#5 - - - A5 - G#5 - A5 - G5 F5 E5 D5 C#5 A#4 A4 - G#4 - G4 - C#4 -"),
        ("kick", 0.5, "x . . x . . x . x . . x . . . . " * 15 + "x . x . x . x . x x x x x . . . "),
        ("noise", 0.16, ". " * 32 + ". . . . x . . . . . . . x . . x " * 13 + ". . x . . . x . x . x . x x x x ")]},
}
# How much a sound fades over its length
FADE = {"square": 2.2, "triangle": 2.2, "noise": 2.2, "saw": 1.6, "organ": 0.5, "kick": 0}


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
            turn = 0 if kind in ("noise", "kick") else frequency(note) / RATE
            count = max(count, round(0.18 * RATE)) if kind == "kick" else count
            for place in range(count):
                fade = min(1, place / 90, (count - place) / 400) * math.exp(-FADE[kind] * place / count)
                if kind == "noise":
                    value = (value * 1103515245 + 12345) & 0x7FFFFFFF  # Always the same noise
                    sound = (value >> 15 & 0xFF) / 128 - 1
                    fade *= math.exp(-place / 300)
                elif kind == "kick":
                    at_second = place / RATE
                    sound = math.sin(2 * math.pi * (48 * at_second + 4 * (1 - math.exp(-35 * at_second)))) * math.exp(-16 * at_second)
                else:
                    phase = place * turn % 1
                    if kind == "square":
                        sound = 1 if phase < 0.25 else -1 / 3
                    elif kind == "saw":
                        sound = 0.6 * (2 * phase - 1) + 0.4 * (2 * (place * turn * 1.006 % 1) - 1)  # Two, a little out of tune
                    elif kind == "organ":
                        sound = math.sin(2 * math.pi * phase) + 0.5 * math.sin(4 * math.pi * phase) + 0.25 * math.sin(6 * math.pi * place * turn * 1.003)
                    else:
                        sound = 4 * abs(phase - 0.5) - 1
                mixed[(at * step + place) % length] += loud * fade * sound
    return array.array("h", (round(32767 * max(-1, min(1, value))) for value in mixed))


def make(folder, small, files, names=tuple(SONGS)):
    """The songs, and what the page needs to draw them without loading them."""
    folder.mkdir(parents=True, exist_ok=True)
    small.mkdir(exist_ok=True)
    for name in names:
        song, file = SONGS[name], folder / f"{name}.wav"
        samples = play(song)
        shape = sync.loudness(samples, RATE)
        if sys.byteorder == "big":
            samples.byteswap()
        with wave.open(str(file), "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(RATE)
            target.writeframes(samples.tobytes())
        os.utime(file, (song["made"], song["made"]))
        key = library.small_id(file.relative_to(files).as_posix(), library.signature(file))
        (small / f"{key}.json").write_text(json.dumps(shape))
