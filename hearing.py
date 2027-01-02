"""Finds where a sound starts, in the short cut-outs of marks on films.

It gives a number only for a clear start: out of silence and at once, like a click. Wind or paper begin softly, and where
such a sound "starts" is a matter of taste. Then it says so, because a wrong number is worse than none.
"""

import array
import sys

NEAR = 500  # Milliseconds around a mark that are looked at
CALM = 120  # Before a clear start it is silent for so many milliseconds
SILENT = 0.03  # Compared to the sound that follows (30 dB softer)
ECHO = 0.1  # An echo may be louder (20 dB softer),
FADE = 60  # if it was louder still before the last so many milliseconds
RISE = 5  # Within so many milliseconds
AT_ONCE = 0.4  # it reaches so much of its full strength,
FULL = 60  # which is the loudest moment of so many milliseconds
JUMP = 3  # So much louder than just before: something begins here
AUDIBLE = 0.05  # Of the loudest moment around the mark. Softer things don't count
REST = 0.6  # Of the loudness of the sound before
HEARD = 100  # Of 32768. Below it there is no sound at all
SAME = 20  # Milliseconds. So little difference in distance is "about equally near"


def loudness(wav):
    """The loudest sample of each millisecond, for a cut-out as marks.clean_wav leaves it."""
    channels, rate = int.from_bytes(wav[22:24], "little"), int.from_bytes(wav[24:28], "little")
    samples = array.array("h")
    samples.frombytes(wav[44:])
    if sys.byteorder == "big":
        samples.byteswap()
    size = rate // 1000 * channels
    return [max(map(abs, samples[at:at + size])) for at in range(0, len(samples) - size + 1, size)]


def starts(levels):
    """[(millisecond, is it clear?)] of everything that begins."""
    least = max(HEARD, max(levels, default=0) * AUDIBLE)
    found, last = [], None  # last: where it was loud enough before
    for at, level in enumerate(levels):
        if level < least:
            continue
        before = levels[max(0, at - CALM):at]
        if last is None or at - last > CALM or level > JUMP * max(before[-3:], default=0):
            full = max(levels[at:at + FULL])
            # Silent before, or only the echo of an older sound, which fades. What grows is the soft beginning of this one
            old = before[:-RISE]  # Without its own first milliseconds
            calm = len(before) == CALM and (max(old) <= SILENT * full or max(old) <= ECHO * full and max(old[-FADE:]) <= max(old[:-FADE]))
            clear = calm and max(levels[at:at + RISE]) >= AT_ONCE * full
            # A softer noise right after a clear start is the rest of that sound, like a key that comes up again. A louder one could
            # be another sound. And while something swells, one unclear start is enough
            parent = next((start for start in reversed(found) if start[1]), None)
            if parent and at - parent[0] <= 3 * RISE:
                last = at
                continue  # Still getting loud
            rest = parent and at - parent[0] <= CALM and full < REST * max(levels[parent[0]:parent[0] + FULL])
            first = at
            while clear and at - first < 2 * RISE and levels[first - 1] > 1.5 * max(levels[at - CALM:at - 2 * RISE]) and levels[first - 1] > HEARD / 2:
                first -= 1  # Back to where it really begins
            if not rest and (clear or not found or at - found[-1][0] > RISE):
                found.append((first, clear))
        last = at
    return found


def nearest(levels, mark):
    """("clear", [milliseconds from the mark to the start, minus: before it]), ("unsure", []) or ("none", []).
    Two numbers if two sounds are about equally near. levels: the sound around the mark, mark: its millisecond in there."""
    known = sorted(starts(levels), key=lambda start: abs(start[0] - mark))
    if not known:
        return "none", []
    close = [start for start in known if abs(start[0] - mark) <= abs(known[0][0] - mark) + SAME]
    return ("clear", sorted(at - mark for at, _ in close[:2])) if all(clear for _, clear in close) else ("unsure", [])
