import contextlib
import io
import json
import math
import tempfile
import unittest
import wave
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from PIL import Image

import analysis_api as ai
import fetch
import report
import scope


class StudioTests(unittest.TestCase):
    def test_variable_timestamps_and_stills(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            with av.open("clip.mp4", "w") as out:
                s = out.add_stream("mpeg4", rate=25)
                s.codec_context.width, s.codec_context.height = 96, 64
                s.codec_context.pix_fmt = "yuv420p"
                for i, p in enumerate([0, 1, 3, 5, 6, 9]):
                    f = av.VideoFrame.from_ndarray(
                        np.full((64, 96, 3), 22 if i < 3 else 219, dtype="uint8"), format="rgb24"
                    )
                    f.pts = p
                    f.time_base = Fraction(1, 25)
                    out.mux(s.encode(f))
                out.mux(s.encode())
            result = scope.inspect("clip.mp4", 0.4, lambda **e: None, 60)
            self.assertIsNone(result["sound"])
            self.assertEqual(result["picture"]["frames"], 6)
            self.assertEqual(result["picture"]["changes"][0]["frame"], 3)
            self.assertEqual(
                json.loads(Path("frames.json").read_bytes())["times"],
                [0, 0.04, 0.12, 0.20, 0.24, 0.36],
            )
            for n, b in zip([0, 5, 2, 3], scope.stills("clip.mp4", [0, 5, 2, 3], 128), strict=True):
                self.assertEqual(Image.open(io.BytesIO(b)).getpixel((4, 4))[0] > 100, n >= 3)
            with self.assertRaises(IndexError):
                list(scope.stills("clip.mp4", [6], 128))

    def test_waveform(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.wav"
            with wave.open(str(path), "wb") as w:
                w.setparams((1, 2, 16000, 0, "NONE", ""))
                w.writeframes(np.repeat([0, 16384, 0], 16000).astype("<i2").tobytes())
            sound = scope.sound(path)
            self.assertEqual(sound["quiet"], [[0, 1], [2, 3]])
            self.assertEqual(sound["peak"], -6)
            self.assertEqual(len(sound["levels"]), 30)

    def test_escape_and_export(self):
        self.assertEqual(
            list(fetch.extract(r"分享 https\://v.douyin.com/Example1234/ 打开"))[0]["url"],
            "https://v.douyin.com/Example1234/",
        )
        job = dict(
            title="<script>alert(5)</script>",
            rows=[],
            duration=5,
            notes=[dict(kind="画面", frame=0, time=0, text="<img onerror=x>")],
        )
        page = report.render(job, {}, {}, "html").decode()
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img onerror=", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(json.loads(report.render(job, {}, {}, "json"))["frameIndexBase"], 0)

    def test_portable_report(self):
        import base64
        import hashlib
        import re

        job = dict(
            title="</script><script>bad()</script>",
            duration=0.4,
            rows=[dict(start=0, end=0.2, text="带时间的原文")],
            notes=[dict(frame=1, time=0.1, kind="画面", text="<b>未转义</b>")],
        )
        stamps = [0, 0.1, 0.18, 0.23]
        page = report.render(job, {}, {}, "html", stamps).decode()
        scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
        self.assertEqual(len(scripts), 1)
        digest = base64.b64encode(hashlib.sha256(scripts[0].encode()).digest()).decode()
        self.assertIn("'sha256-" + digest + "'", page)
        self.assertNotIn("bad()", scripts[0])
        self.assertIn('data-seek="0.1"', page)
        self.assertIn("&lt;b&gt;未转义&lt;/b&gt;", page)
        self.assertIn("media-src blob:", page)
        self.assertNotIn("<script>", report.render(job, {}, {}, "html").decode())
        self.assertEqual(
            json.loads(report.render(job, {}, {}, "json", stamps))["frameTimesSeconds"], stamps
        )

    def test_contract(self):
        key = "unit-test-value-only"
        cfg = ("https://example.invalid/v1", key, "demo", True, True)

        def call(answer, one, status=200):
            with patch("analysis_api.requests.Session") as factory:
                post = factory.return_value.__enter__.return_value.post
                r = post.return_value.__enter__.return_value
                r.status_code = status
                r.iter_content.return_value = [
                    json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}]}).encode()
                ]
                value = ai.generate(cfg, {"原片秒数": 10}, [(1, 0.5, b"jpg")], [(0, b"wave")], one)
                args = post.call_args.kwargs
                self.assertEqual(args["headers"]["Authorization"], "Bearer " + key)
                self.assertNotIn(key, json.dumps(args["json"]))
                self.assertFalse(args["allow_redirects"])
                self.assertEqual(
                    [part["type"] for part in args["json"]["messages"][1]["content"]],
                    ["text", "text", "image_url", "text", "input_audio"],
                )
                return value

        single = dict(composition="中景", transition="硬切", audio="人声", advice="保留")
        self.assertEqual(call(single, True), single)
        item = dict(title="开场", detail="叙事", start=0, end=1)
        full = dict(thesis="总纲", **{k: [item] for k in ai.SECTIONS})
        self.assertEqual(call(full, False), full)
        with self.assertRaises(ai.Issue):
            call(dict(full, points=[dict(item, start=math.inf)]), False)
        with self.assertRaises(ai.Issue):
            call(single, True, 401)
        with self.assertRaises(ai.Issue):
            ai.generate((cfg[0], "", *cfg[2:]), {}, [], [])

    def test_private_key(self):
        with patch.dict(ai.TEMP, {"private": ("unit-test-value-only", "gemini-test")}):
            self.assertFalse(ai.public("other")["personal"])
            self.assertNotIn("unit-test-value-only", str(ai.public("private")))
            self.assertEqual(ai.provider("private")[0], ai.GOOGLE)
