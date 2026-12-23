"""Offline score regression tests, requiring only the Python standard library."""

import sys
import wave
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from shot_remake.core import FPS, LIMIT, MAX_SHOTS, Problem
from shot_remake.score import compose


class ScoreTests(TestCase):
    def test_duration_stereo_and_fades(self):
        frames = [25, 31, 37]
        with TemporaryDirectory() as tmp:
            for style in ("warm", "playful"):
                with self.subTest(style=style):
                    path = Path(tmp) / "music" / "cue.wav"
                    compose(path, frames, style)
                    with wave.open(str(path), "rb") as reader:
                        self.assertEqual(reader.getnchannels(), 2)
                        self.assertEqual(reader.getframerate(), 48000)
                        self.assertEqual(reader.getsampwidth(), 2)
                        self.assertEqual(reader.getnframes(), sum(frames) * 48000 // FPS)
                        samples = array("h", reader.readframes(reader.getnframes()))
                    if sys.byteorder == "big":
                        samples.byteswap()
                    self.assertNotEqual(samples[::2], samples[1::2])
                    self.assertEqual(samples[:4], array("h", [0] * 4))
                    self.assertEqual(samples[-4:], array("h", [0] * 4))
                    self.assertGreater(max(map(abs, samples)), 6000)
                    self.assertLess(max(map(abs, samples)), 30000)
                    # No abrupt jumps at edit points or across block boundaries.
                    self.assertLess(max(abs(a - b) for a, b in zip(samples, samples[2:])), 6000)

    def test_reproducible_but_follows_cuts_and_style(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cue.wav"

            def render(frames, style="warm"):
                compose(path, frames, style)
                return path.read_bytes()

            baseline = render([24, 24])
            self.assertEqual(baseline, render([24, 24]))
            self.assertNotEqual(baseline, render([24, 24], "playful"))
            self.assertNotEqual(baseline, render([12, 36]))

    def test_invalid_input_rejected_before_output(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cue.wav"
            for bad in ([], [0], [-2], [True], [0.5], [LIMIT * FPS + 1], [1] * (MAX_SHOTS + 1)):
                with self.assertRaises(Problem):
                    compose(path, bad, "warm")
            with self.assertRaises(Problem):
                compose(path, [24], "unknown")
            self.assertFalse(path.exists())

    def test_reject_output_symlink(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            p = folder / "out.wav"
            target = folder / "keep.wav"
            target.write_bytes(b"existing")
            try:
                p.symlink_to(target)
            except OSError:
                self.skipTest("Symbolic links unavailable")
            with self.assertRaises(Problem):
                compose(p, [24], "warm")
            self.assertEqual(target.read_bytes(), b"existing")
