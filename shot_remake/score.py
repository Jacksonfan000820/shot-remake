"""A tiny, offline cue composer. All sounds start with oscillators, no sample files."""

import sys
import wave
from array import array
from functools import lru_cache
from math import exp, sin, sqrt, tanh, tau
from pathlib import Path
from tempfile import NamedTemporaryFile

from .core import FPS, LIMIT, MAX_SHOTS, check

# Generate a band-limited arrangement at half rate, then interpolate to 48 kHz.
_RATE = 24000
# Each chord contains a bass, a soft upper triad and three melody notes.
_CHORDS = (
    (48, (55, 62, 64), (67, 72, 74)),  # Cadd9
    (41, (52, 57, 60), (69, 67, 72)),  # Fmaj7
    (45, (55, 60, 64), (72, 76, 69)),  # Am7
    (43, (53, 59, 62), (71, 69, 67)),  # G9
    (38, (53, 57, 60), (65, 69, 72)),  # Dm7
    (40, (55, 59, 62), (67, 71, 74)),  # Em7
)
# Fractional beat, melodic index, velocity. Rests are part of each phrase.
_WARM = (
    ((0.24, 0, 0.86), (1.04, 1, 1.0), (2.55, 2, 0.67)),
    ((0.0, 0, 0.85), (1.55, 1, 0.7), (2.04, 2, 0.95)),
    ((0.06, 1, 0.95), (1.04, 0, 0.83), (2.02, 2, 0.62)),
    ((0.10, 0, 0.88), (1.00, 2, 0.74)),
)
_PLAYFUL = (
    ((0.0, 0, 0.95), (0.57, 1, 0.65), (1.5, 2, 0.9), (2.07, 1, 0.79)),
    ((0.0, 2, 1.0), (1.03, 0, 0.8), (2.06, 1, 0.73), (2.55, 0, 0.6)),
    ((0.5, 0, 0.76), (1.08, 1, 0.87), (2.0, 2, 0.8), (3.04, 0, 0.7)),
    ((0.0, 0, 0.9), (1.58, 1, 0.63), (2.05, 2, 0.83)),
)


def _bars(frames, lively):
    """Hit cuts on the beat, with gentle tempo adjustments within each shot."""
    beat = 0.5 if lively else 0.68
    start = 0
    for size in frames:
        duration = size / FPS
        count = max(1, round(duration / beat))
        step = duration / count
        groups = (count + 3) // 4
        for i in range(groups):
            pulse = round(i * count / groups)
            end = round((i + 1) * count / groups)
            yield start / FPS + pulse * step, step, end - pulse
        start += size


@lru_cache(maxsize=48)
def _voice(instrument, pitch):
    """Damped partials, with higher harmonics decaying first."""
    attack, decay, brightness = {
        "felt": (0.018, 2.65, 0.26),
        "pluck": (0.007, 5.8, 0.39),
        "bass": (0.029, 2.7, 0.41),
        "pad": (0.18, 1.14, 0.15),
    }[instrument]
    size = int(min(3.9, 6 / decay) * _RATE)
    phase = tau * (440 / _RATE) * 2 ** ((pitch - 69) / 12)
    note = array("f")
    for i in range(size):
        t = i / _RATE
        x = i * phase
        env = (1 - exp(-3 * t / attack)) * exp(-decay * t)
        env *= min(1, (size - i) / (0.12 * _RATE))
        tone = sin(x) + brightness * sin(2.002 * x) * exp(-3 * t)
        tone += 0.09 * sin(3.005 * x) * exp(-6 * t)
        if instrument in ("felt", "pad"):
            tone = 0.74 * tone + 0.26 * sin(0.998 * x)
        note.append(env * tone)
    return note


def _arrange(frames, lively):
    size = sum(frames) * _RATE // FPS
    left = array("f", [0]) * size
    right = array("f", [0]) * size

    def play(at, voice, pitch, velocity, pan):
        first = round(at * _RATE)
        if first >= size:
            return
        note = _voice(voice, pitch)
        a = velocity * sqrt(1 - pan)
        b = velocity * sqrt(1 + pan)
        for j in range(min(len(note), size - first)):
            left[first + j] += note[j] * a
            right[first + j] += note[j] * b

    bars = list(_bars(frames, lively))
    progression = (0, 1, 2, 3, 5, 2, 4, 3) if lively else (0, 2, 1, 3, 5, 2, 4, 3)
    phrases = _PLAYFUL if lively else _WARM
    for i, (start, beat, pulses) in enumerate(bars):
        final = i == len(bars) - 1
        index = 0 if final else progression[i % len(progression)]
        if len(bars) == 2 and not final:
            index = 1  # A short IV–I cadence for two-shot cues.
        bass, harmony, melody = _CHORDS[index]
        play(start, "bass", bass, 0.38, 0.0)
        for j, pitch in enumerate(harmony):
            offset = (0.045 if lively else 0.09) * j
            pan = (-0.54, 0.38, -0.13)[j]
            play(start + offset, "felt" if lively else "pad", pitch, 0.18, pan)
        if pulses >= 3:
            play(start + 1.54 * beat, "pluck" if lively else "felt", harmony[1], 0.19, 0.42)
            play(start + 2 * beat, "bass", bass + 7, 0.20, -0.08)
        if pulses == 4 and not final:
            play(start + 3.05 * beat, "felt", harmony[2], 0.18, -0.32)
        # Change the response on returning to the same harmony in longer films.
        phrase = phrases[(i + i // len(progression)) % len(phrases)]
        if final:
            phrase = ((0.02, 0, 0.76), (1.0, 1, 1.0)) if pulses > 1 else ((0.0, 1, 0.88),)
        for off, degree, strength in phrase:
            if off < pulses - 0.32:
                play(
                    start + beat * off,
                    "pluck" if lively else "felt",
                    melody[degree],
                    strength * 0.43,
                    0.10,
                )
    return left, right


def compose(path: Path, frames: list[int], style: str) -> None:
    """Write a stereo PCM16 WAV of exactly sum(frames) / FPS seconds."""
    check(style in ("warm", "playful"), "配乐风格请选择 warm 或 playful")
    check(
        0 < len(frames) <= MAX_SHOTS
        and all(type(n) is int and n > 0 for n in frames)
        and sum(frames) <= LIMIT * FPS,
        "配乐时间线无效或过长",
    )
    check(not path.is_symlink() and not path.parent.is_symlink(), "配乐输出不支持符号链接")
    path.parent.mkdir(parents=True, exist_ok=True)
    left, right = _arrange(frames, style == "playful")
    size = len(left)
    fade = min(size // 3, int(0.38 * _RATE))
    delay_a, delay_b = int(0.053 * _RATE), int(0.079 * _RATE)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
    try:
        with wave.open(str(temp), "wb") as output:
            output.setparams((2, 2, 2 * _RATE, 0, "NONE", "NONE"))
            block = array("h")
            prev_l = prev_r = 0
            for i in range(size):
                l = left[i] + (0.11 * right[i - delay_a] if i >= delay_a else 0)
                r = right[i] + (0.10 * left[i - delay_b] if i >= delay_b else 0)
                envelope = min(1, i / 720, (size - 1 - i) / fade)
                gain = 29100 * envelope * envelope * (3 - 2 * envelope)
                a, b = round(gain * tanh(1.48 * l)), round(gain * tanh(1.48 * r))
                block.extend(((a + prev_l) // 2, (b + prev_r) // 2, a, b))
                prev_l, prev_r = a, b
                if len(block) >= 8192 or i == size - 1:
                    if sys.byteorder == "big":
                        block.byteswap()
                    output.writeframesraw(block.tobytes())
                    block = array("h")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
