"""Offline checks. No external media, access codes or model weights required."""

import asyncio
import json
import os
import secrets
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from fetch import DY, XHS_MEDIA, allowed, clean, extract, state, stream_video, xhs_note

os.environ["TING_CODE"] = secrets.token_urlsafe(24)
from fastapi import HTTPException
from starlette.requests import Request

import app as desk


def tearDownModule():
    shutil.rmtree(desk.ROOT, ignore_errors=True)


class Links(unittest.TestCase):
    def test_platforms(self):
        text = """分享 https://v.douyin.com/abc_12/ .
        小红书 https://xhslink.com/o/example123 复制这段话
        https://youtu.be/abcdefghi12?t=10 https://www.youtube.com/shorts/abcdefghi12"""
        items = list(extract(text))
        self.assertEqual([v["site"] for v in items], ["抖音", "小红书", "YouTube"])
        self.assertEqual(items[-1]["url"], "https://www.youtube.com/watch?v=abcdefghi12")
        self.assertEqual(
            list(extract("https://www.douyin.com/?modal_id=1234567890123456789"))[0]["url"],
            "https://www.douyin.com/video/1234567890123456789",
        )

    def test_origin_checks(self):
        for u in (
            "https://v.douyin.com.example.org/abc/",
            "https://v.douyin.com@localhost/abc/",
            "https://example.org/",
            "file:///tmp/test",
            "http://127.0.0.1/abc/",
        ):
            self.assertFalse(allowed(u, DY))
            self.assertEqual(list(extract(u)), [])
        self.assertFalse(allowed("https://xhscdn.com:8080/a", XHS_MEDIA))
        self.assertEqual(clean("../访谈? #test"), "访谈")

    def test_page_data(self):
        self.assertEqual(state('window.DATA = {"a":undefined,"b":3};', "DATA"), {"a": None, "b": 3})
        note = {
            "title": "测试",
            "video": {
                "media": {
                    "stream": {
                        "h264": [
                            {
                                "height": 720,
                                "masterUrl": "http://a.xhscdn.com/1.mp4",
                                "backupUrls": ["https://unrelated.example.org/media"],
                            }
                        ]
                    }
                }
            },
        }
        self.assertEqual(
            xhs_note({"note": {"noteDetailMap": {"abc": {"note": note}}}}, "abc"),
            ("测试", ["https://a.xhscdn.com/1.mp4"]),
        )

    def test_interrupted_download(self):
        class Media:
            url = "https://v.douyinvod.com/clip"
            status_code = 206

            def __init__(self, offset):
                self.offset = offset
                self.headers = {
                    "Content-Range": f"bytes {offset}-4095/4096",
                    "Content-Type": "video/mp4",
                }

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def iter_content(self, n):
                if not self.offset:
                    yield b"a" * 1536
                    raise requests.ConnectionError()
                yield b"b" * (4096 - self.offset)

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("fetch.time.sleep"),
            patch("fetch.get") as get,
        ):
            get.side_effect = lambda *a, **kw: Media(kw["offset"])
            target = Path(folder) / "source.mp4"
            stream_video(
                None, target, ("douyinvod.com",), "Title", [Media.url], "", lambda **k: None
            )
            self.assertEqual([v.kwargs["offset"] for v in get.call_args_list], [0, 1536])
            self.assertEqual(target.read_bytes(), b"a" * 1536 + b"b" * 2560)


def request(sid="", obj=None):
    async def receive():
        return {"type": "http.request", "body": json.dumps(obj).encode()}

    return Request(
        {"type": "http", "headers": [(b"cookie", f"{desk.COOKIE}={sid}".encode())]}, receive
    )


class Sessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        desk.SESSIONS.update(one=time.time() + 30, two=time.time() + 30)
        desk.WORK = asyncio.Queue()

    async def asyncTearDown(self):
        for uid in list(desk.JOBS):
            desk.delete(uid)
        desk.SESSIONS.clear()

    async def test_access(self):
        with self.assertRaises(HTTPException) as exc:
            await desk.listing(request())
        self.assertEqual(exc.exception.status_code, 401)
        j = desk.create("one", "file", "本地文件", "zh")
        with self.assertRaises(HTTPException) as exc:
            await desk.detail(request("two"), j["id"])
        self.assertEqual(exc.exception.status_code, 404)
        self.assertEqual((await desk.listing(request("two")))["jobs"], [])
        await desk.logout(request("one"))
        self.assertFalse((desk.ROOT / j["id"]).exists())
        self.assertNotIn("one", desk.SESSIONS)

    async def test_batch(self):
        source = "\n".join(f"https://v.douyin.com/sample_{i}/" for i in range(15))
        first = await desk.submit(request("one", {"text": source}))
        again = await desk.submit(request("one", {"text": source}))
        self.assertEqual(len(first["ids"]), 15)
        self.assertEqual(first, again)
        self.assertEqual(desk.WORK.qsize(), 15)

    async def test_retry(self):
        job = desk.create("one", "失败的任务", "抖音", "zh", "https://v.douyin.com/sample/")
        job.update(state="failed", error="连接中断")
        self.assertTrue(desk.view(job)["retryable"])
        with self.assertRaises(HTTPException) as exc:
            await desk.retry(request("two"), job["id"])
        self.assertEqual(exc.exception.status_code, 404)
        ident = (await desk.retry(request("one"), job["id"]))["ids"][0]
        self.assertEqual(desk.JOBS[ident]["preferred"], "zh")
        self.assertEqual(desk.JOBS[ident]["url"], job["url"])
        self.assertNotIn(job["id"], desk.JOBS)

    async def test_export(self):
        j = desk.create("one", "访谈", "本地文件", "zh")
        j.update(state="done", rows=[{"text": "你好", "start": 1.25, "end": 2.8}])
        srt = await desk.export(request("one"), j["id"], "srt")
        self.assertIn("00:00:01,250 --> 00:00:02,800", srt.body.decode("utf-8-sig"))
        txt = await desk.export(request("one"), j["id"], "txt")
        self.assertIn("[00:00:01] 你好", txt.body.decode("utf-8-sig"))
