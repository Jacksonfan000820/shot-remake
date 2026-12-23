import json
import os
import threading
import unittest
from contextlib import contextmanager
from copy import deepcopy
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shot_remake.cli import main
from shot_remake.core import Problem, digest, read, settings, valid_plan, write
from shot_remake.demo import PLAN
from shot_remake.net import connect, endpoint, social
from shot_remake.providers import attach_frames, clips_for, generate, spec
from shot_remake.review import review


class Contract(unittest.TestCase):
    def test_time_and_story(self):
        plan = deepcopy(PLAN)
        self.assertEqual(valid_plan(plan, {"duration": 6}), [48, 48, 48])
        for value in (None, True, "2", float("nan"), -0.1, 4):
            plan["shots"][0]["seconds"] = value
            with self.assertRaises(Problem):
                valid_plan(plan, {"duration": 6})
        with self.assertRaises(Problem):
            valid_plan(PLAN, {"duration": 6}, 2)
        with self.assertRaises(Problem):
            valid_plan(dict(PLAN, keep=""), {"duration": 6})
        with self.assertRaises(Problem):
            spec(PLAN, PLAN["shots"][0], {}, {"durations": [8]})

    def test_network_boundaries(self):
        for link in (
            "file:///etc/passwd",
            "http://example.org",
            "https://a:b@example.org",
            "https://example.org:8443",
            "https://example.org/\npath",
        ):
            with self.assertRaises(Problem):
                endpoint(link)
        for address in ("127.0.0.1", "169.254.169.254", "10.0.0.1", "::1"):
            p, _ = endpoint("https://example.org")
            with (
                patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", (address, 443))]),
                self.assertRaises(Problem),
            ):
                connect(p, False)
        self.assertEqual(
            social("https://x.com/demo/status/123?lang=en"), "https://x.com/demo/status/123"
        )
        self.assertIsNone(social("https://x.com.example.org/item.mp4"))
        with self.assertRaises(Problem):
            social("https://x.com/demo")
        with self.assertRaises(Problem):
            endpoint("https://example.org/v1?token=abc", True)

    def test_settings(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.json"
            for c in ({"auto_render": "false"}, {"max_seconds": 10000}, {"api_key": "wrong"}):
                write(p, c)
                with self.assertRaises(Problem):
                    settings(p)

    def test_keyframes_opt_in(self):
        from PIL import Image

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            frames = folder / "keyframes"
            frames.mkdir()
            request = {}
            cfg = {"protocol": "jobs", "use_keyframes": True}
            attach_frames(folder, 1, {}, request)
            self.assertEqual(request, {})
            with self.assertRaises(Problem):
                attach_frames(folder, 1, cfg, request)
            for field in ("first", "last"):
                Image.new("RGB", (80, 80), "#123456").save(frames / f"01-{field}.jpg")
            attach_frames(folder, 1, cfg, request)
            self.assertTrue(
                all(
                    request[k].startswith("data:image/jpeg;base64,")
                    for k in ("first_frame", "last_frame")
                )
            )

    def test_budget_and_ambiguous_post(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, SHOT_VIDEO_KEY="test-local"):
            folder = Path(tmp)
            cfg = {"model": "fixture", "protocol": "jobs", "base_url": "https://video.example.org"}
            ref = {"width": 300, "height": 200}
            with patch("shot_remake.providers.fetch", side_effect=Problem("timeout")) as http:
                with self.assertRaises(Problem):
                    clips_for(folder, ref, PLAN, {"video": cfg, "max_generated_seconds": 10}, True)
                http.assert_not_called()
                for _ in range(2):
                    with self.assertRaises(Problem):
                        generate(folder, 1, {"seconds": 2}, cfg, "", ref)
                self.assertEqual(http.call_count, 1)

    def test_html_escapes_model_text(self):
        with TemporaryDirectory() as tmp:
            plan = deepcopy(PLAN)
            plan["hook"] = "</h1><script>alert(1)</script>"
            review(
                Path(tmp),
                plan,
                {
                    "warnings": [],
                    "duration": 6,
                    "width": 1,
                    "height": 1,
                    "timeline": [{"start_frame": i * 48, "shot": i + 1} for i in range(3)],
                },
            )
            page = (Path(tmp) / "review.html").read_text()
            self.assertNotIn("<script>alert", page)
            self.assertIn("&lt;script&gt;", page)


@contextmanager
def service(demo, protocol):
    state = {"video_posts": 0, "vision_posts": 0, "headers": [], "fail_once": True, "prompts": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, status=200):
            raw = isinstance(data, bytes)
            if not raw:
                data = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4" if raw else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/v1/chat/completions":
                state["vision_posts"] += 1
                if (
                    b"data:image/jpeg;base64," not in payload
                    or self.headers.get("Authorization") != "Bearer vision-test"
                ):
                    return self.reply({}, 400)
                return self.reply({"choices": [{"message": {"content": json.dumps(PLAN)}}]})
            if (
                self.path != "/v1/" + protocol
                or self.headers.get("Authorization") != "Bearer video-test"
            ):
                return self.reply({}, 400)
            if protocol == "videos" and b'name="seconds"' not in payload:
                return self.reply({}, 400)
            state["video_posts"] += 1
            state["prompts"].append(payload)
            idx = state["video_posts"]
            if idx == 4:
                idx = 2
            if protocol == "jobs" and idx == 1:
                return self.reply((demo / "clips" / "01.mp4").read_bytes())
            self.reply({"id": str(idx), "status": "queued"})

        def do_GET(self):
            if self.path == "/sample.mp4":
                state["headers"].append(self.headers.get("Authorization"))
                return self.reply((demo / "reference.mp4").read_bytes())
            if self.path.startswith("/files/") or self.path.endswith("/content"):
                idx = int(self.path.split("/")[-2])
                if self.path.startswith("/files/"):
                    state["headers"].append(self.headers.get("Authorization"))
                return self.reply((demo / "clips" / f"{idx:02}.mp4").read_bytes())
            idx = int(self.path.split("/")[-1])
            if state["fail_once"] and idx == 2:
                state["fail_once"] = False
                return self.reply({}, 503)
            result = {"id": str(idx), "status": "completed"}
            if protocol == "jobs":
                result["output_url"] = f"https://assets.example.org/files/{idx}/v"
            self.reply(result)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port) + "/v1"

    def transport(parts, local):
        if parts.hostname == "assets.example.org":
            return HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        if local:
            return connect(parts, local)
        raise AssertionError("unexpected external HTTP request")

    try:
        with (
            patch("shot_remake.net.connect", side_effect=transport),
            patch("shot_remake.providers.time.sleep"),
        ):
            yield state, base
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.demo = cls.root / "demo"
        if main(["demo", "--out", str(cls.demo)]) != 0:
            raise RuntimeError("demo failed")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_network_demo_and_local(self):
        self.assertEqual(read(self.demo / "report.json")["frames"], 144)
        self.assertEqual(len(read(self.demo / "reference.json")["cuts"]), 2)
        self.assertNotEqual(digest(self.demo / "reference.mp4"), digest(self.demo / "new.mp4"))
        work = self.root / "local"
        conf = self.root / "offline.json"
        write(conf, {"auto_render": True, "allow_frames": True})
        with patch("shot_remake.net.connect", side_effect=AssertionError("unexpected network")):
            self.assertEqual(
                main(
                    [
                        "run",
                        str(self.demo / "reference.mp4"),
                        "--out",
                        str(work),
                        "--local",
                        "--config",
                        str(conf),
                    ]
                ),
                0,
            )
            self.assertTrue((work / "template.json").exists())
            self.assertFalse((work / "new.mp4").exists())
            self.assertEqual(main(["run", str(self.demo / "reference.mp4"), "--out", str(work)]), 1)

    def test_resume_jobs(self):
        self.roundtrip("jobs")

    def test_resume_videos(self):
        self.roundtrip("videos")

    def roundtrip(self, protocol):
        work = self.root / protocol
        conf = self.root / (protocol + ".json")
        with (
            service(self.demo, protocol) as (state, base),
            patch.dict(os.environ, SHOT_VIDEO_KEY="video-test", SHOT_VISION_KEY="vision-test"),
        ):
            write(
                conf,
                {
                    "allow_frames": True,
                    "auto_render": True,
                    "max_shots": 3,
                    "vision": {"base_url": base, "model": "fixture"},
                    "video": {
                        "base_url": base,
                        "model": "fixture",
                        "protocol": protocol,
                        "durations": [2],
                    },
                },
            )
            args = ["resume", str(work), "--config", str(conf)]
            # A real HTTP exchange against a loopback mock, including a simulated outage.
            self.assertEqual(
                main(
                    [
                        "run",
                        "https://assets.example.org/sample.mp4",
                        "--config",
                        str(conf),
                        "--out",
                        str(work),
                    ]
                ),
                1,
            )
            self.assertEqual(state["video_posts"], 2)
            self.assertEqual(main(args), 0)
            self.assertEqual(state["video_posts"], 3)
            self.assertEqual(state["vision_posts"], 1)
            self.assertTrue((work / "review.html").exists())
            self.assertEqual(read(work / "report.json")["frames"], 144)
            self.assertEqual(main(args), 0)
            self.assertEqual(state["video_posts"], 3)
            with patch("shot_remake.providers.fetch", side_effect=AssertionError("offline cache")):
                self.assertEqual(main([*args, "--local"]), 0)
            plan = read(work / "plan.json")
            plan["shots"][1]["prompt"] += " 修改第二镜"
            write(work / "plan.json", plan)
            self.assertEqual(main(args), 0)
            self.assertEqual(state["video_posts"], 4)
            self.assertFalse(any(state["headers"]))
            self.assertFalse(any(b"base64" in item for item in state["prompts"]))
            for path in work.rglob("*.json"):
                self.assertNotIn("video-test", path.read_text())


if __name__ == "__main__":
    unittest.main()
