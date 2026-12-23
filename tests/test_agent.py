import base64
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from shot_remake.art import prepare_art, put
from shot_remake.cli import main
from shot_remake.core import Problem, digest, read, write
from shot_remake.demo import PLAN
from shot_remake.media import ff
from shot_remake.orchestrate import agent_tools, routes


def picture(value):
    out = BytesIO()
    Image.new("RGB", (160, 96), (value, 160, 50)).save(out, "PNG")
    return out.getvalue()


class ArtFlow(TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        self.plan = deepcopy(PLAN)
        self.plan["shots"][1]["join_previous"] = True
        self.ref = {"width": 960, "height": 540}
        self.cfg = {
            "image": {
                "model": "sample",
                "key_env": None,
                "base_url": "https://images.example.org/v1",
            }
        }
        self.calls = []

    def fake(self, url, **kw):
        self.calls.append((url, kw["body"]))
        return {"data": [{"b64_json": base64.b64encode(picture(len(self.calls) * 20)).decode()}]}

    def test_agent_routes_win_by_default(self):
        cfg = {"auto_render": True, "allow_frames": True, "auto_audit": True, "auto_images": True}
        modes = routes(cfg, agent_tools("vision,image,audit"))
        self.assertEqual(
            modes, {"vision": "agent", "image": "agent", "video": "api", "audit": "agent"}
        )
        with self.assertRaises(Problem):
            agent_tools("vision,shell")

    def test_manual(self):
        out = prepare_art(self.dir, self.plan, self.ref)
        self.assertEqual(len(out["missing"]), 6)
        self.assertEqual(out["next"], "character")
        f = self.dir / "local.png"
        for i, name in enumerate(out["missing"]):
            f.write_bytes(picture(20 * i))
            put(self.dir, self.plan, self.ref, name, f)
        self.assertIsNone(read(self.dir / "art.json")["next"])
        self.assertEqual(
            digest(self.dir / "keyframes/02-first.jpg"), digest(self.dir / "keyframes/01-last.jpg")
        )
        for bad in ("../evil", "02-first", "character"):
            with self.assertRaises(Problem):
                put(self.dir, self.plan, self.ref, bad, f)

    def test_api_dependencies_and_cache(self):
        with patch("shot_remake.art.fetch", side_effect=self.fake):
            for _ in range(2):
                art = prepare_art(self.dir, self.plan, self.ref, self.cfg, generate=True)
                self.assertFalse(art["missing"])
            self.assertEqual(len(self.calls), 6)
            self.assertTrue(self.calls[0][0].endswith("/images/generations"))
            self.assertTrue(self.calls[1][0].endswith("/images/edits"))
            self.assertEqual(self.calls[1][1].count(b'name="image[]"'), 1)
            self.assertEqual(self.calls[2][1].count(b'name="image[]"'), 2)
            # The last frame for shot 1 also drives shot 2. Shot 3 is independent.
            self.plan["shots"][0]["last"] = "One different landing."
            prepare_art(self.dir, self.plan, self.ref, self.cfg, generate=True)
            self.assertEqual(len(self.calls), 8)
            self.plan["continuity"] = "New cast."
            prepare_art(self.dir, self.plan, self.ref, self.cfg, generate=True)
            self.assertEqual(len(self.calls), 14)

    def test_limits_before_post_and_no_blind_retry(self):
        with patch("shot_remake.art.fetch", side_effect=Problem("disconnected")) as call:
            self.cfg["max_images"] = 5
            with self.assertRaises(Problem):
                prepare_art(self.dir, self.plan, self.ref, self.cfg, generate=True)
            call.assert_not_called()
            self.cfg["max_images"] = 6
            for _ in range(2):
                with self.assertRaises(Problem):
                    prepare_art(self.dir, self.plan, self.ref, self.cfg, generate=True)
            self.assertEqual(call.call_count, 1)

    def test_no_symlinks(self):
        dest = self.dir / "keyframes"
        dest.mkdir()
        (dest / "character.jpg").symlink_to(self.dir / "no-such-file")
        with self.assertRaises(Problem):
            prepare_art(self.dir, self.plan, self.ref)


class FullFlow(TestCase):
    def test_authorized_pipeline_and_single_retry(self):
        with TemporaryDirectory() as td:
            d = Path(td)
            src = d / "day.mp4"
            ff("-f", "lavfi", "-i", "testsrc2=d=6:r=24:s=240x136", "-c:v", "libx264", src)
            work = d / "work"
            service = {
                "model": "fixture",
                "base_url": "https://fixture.example.org/v1",
                "key_env": None,
            }
            conf = d / "private.json"
            write(
                conf,
                {
                    "vision": service,
                    "video": dict(service, protocol="jobs", durations=[2], use_keyframes=True),
                    "image": dict(service, protocol="references"),
                    "max_shots": 3,
                    "max_images": 7,
                    "auto_images": True,
                    "auto_render": True,
                    "allow_frames": True,
                    "auto_audit": True,
                    "score": "warm",
                },
            )
            generated = []
            drawings = []
            inspected = []

            def backend(url, **kwargs):
                req = kwargs.get("body")
                if url.endswith("/images/generations"):
                    if drawings:
                        self.assertTrue(req["references"][0].startswith("data:image/jpeg;base64,"))
                    drawings.append(req)
                    return {
                        "data": [
                            {"b64_json": base64.b64encode(picture(len(drawings) * 10)).decode()}
                        ]
                    }
                if url.endswith("/jobs"):
                    generated.append(req)
                    self.assertIn("first_frame", req)
                    self.assertNotIn("reference.jpg", req["prompt"])
                    color = ["red", "blue", "green", "purple"][len(generated) - 1]
                    ff(
                        "-f",
                        "lavfi",
                        "-i",
                        f"color={color}:d=2:s=240x136:r=24",
                        "-c:v",
                        "libx264",
                        kwargs["target"],
                    )
                    return None
                text = req["messages"][1]["content"][0]["text"]
                if text.startswith("{"):
                    shot = json.loads(text)["shot"]
                    redo = shot == 2 and 2 not in inspected
                    inspected.append(shot)
                    answer = {
                        "shot": shot,
                        "status": "rework" if redo else "pass",
                        "identity": "kept",
                        "action": "jump",
                        "fix": "do not echo this text" if redo else "",
                    }
                else:
                    answer = PLAN
                return {"choices": [{"message": {"content": json.dumps(answer)}}]}

            with (
                patch("shot_remake.net.fetch", side_effect=backend),
                patch("shot_remake.providers.fetch", side_effect=backend),
                patch("shot_remake.art.fetch", side_effect=backend),
            ):
                self.assertEqual(
                    main(
                        [
                            "run",
                            str(src),
                            "--config",
                            str(conf),
                            "--out",
                            str(work),
                            "--repair-once",
                            "1",
                        ]
                    ),
                    0,
                )
                self.assertEqual(len(generated), 4)
                self.assertEqual(len(drawings), 7)
                self.assertEqual(generated[1]["first_frame"], generated[3]["first_frame"])
                self.assertNotIn("do not echo", generated[3]["prompt"])
                self.assertEqual(read(work / "repair.json")["shots"], [2])
                self.assertEqual(read(work / "report.json")["score"], "warm")
                self.assertEqual(read(work / "audit.json")["rework"], [])
                self.assertTrue((work / read(work / "repair.json")["backup"] / "new.mp4").exists())
                self.assertEqual(
                    main(["resume", str(work), "--config", str(conf), "--repair-once", "1"]), 1
                )
                self.assertEqual(main(["resume", str(work), "--local", "--config", str(conf)]), 0)
                self.assertEqual(len(generated), 4)
                self.assertEqual(len(drawings), 7)
