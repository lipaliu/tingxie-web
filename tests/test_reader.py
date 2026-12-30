import asyncio
import re
import unittest
from unittest.mock import patch

import reading
from analysis_api import SECTIONS, normalized
from fetch import engagement, extract


def example():
    rows = [
        dict(start=0, end=3, text="要多久？"),
        dict(start=3, end=7, text="可能还要6年。"),
        dict(start=9, end=15, text="哪一种情况会让你改变判断？"),
    ]
    item = dict(start=0, end=7, title="他的条件是什么？", detail="追问 [[3]] 回应。")
    raw = {k: [item] for k in SECTIONS}
    raw.update(
        thesis="带条件的判断",
        reading={
            "headline": "<img src=x>",
            "chapters": [[0, "开场", "第一章"], [9, "复盘", "第二章"]],
            "limits": "仍需核实。",
        },
    )
    return dict(
        rows=rows,
        report=normalized(raw, 15, False),
        title="示例",
        duration=15,
        caption="<script>bad()</script>",
        url="https://v.douyin.com/abc123/?secret=doNotExport",
        site="抖音",
    )


class TestReading(unittest.TestCase):
    def test_navigation(self):
        job = example()

        def edit(*args):
            self.assertEqual(args[1]["章节首行"], [0, 2])
            return {
                "turns": [
                    [0, "主持人", "要多久？"],
                    [1, "嘉宾", "可能还要6年。"],
                    [2, "主持人", "哪一种情况会让你改变判断？"],
                ]
            }

        with patch("analysis_api.request_json", edit):
            asyncio.run(reading.polish(job, job["report"], None, lambda: None))
        out = reading.render(job).decode()
        self.assertEqual(out.count('class="speech'), 3)
        self.assertEqual(out.count("<table>"), 3)
        self.assertIn('href="#t1">00:03</a>', out)
        self.assertIn("证据边界", out)
        self.assertIn("主持人", out)
        self.assertNotIn("doNotExport", out)
        self.assertNotIn("bad()</script>", out)
        self.assertNotIn("<img src=x>", out)
        self.assertNotIn("[[", out)
        self.assertFalse(
            set(re.findall('href="#([^"]+)"', out)) - set(re.findall('id="([^"]+)"', out))
        )

    def test_unsafe_edits(self):
        self.assertFalse(reading.faithful("可能还要6年。", "可能还要7年。"))
        self.assertFalse(reading.faithful("可能还要6年。", "还要6年。"))
        self.assertFalse(
            reading.faithful("他坚持预测年增长可能达到10%。", "他坚持预测年增长可能达到-10%。")
        )
        self.assertFalse(reading.faithful("不一定会调整。", "一定会调整。"))
        src = example()["rows"]
        clean, bad = reading.edited(
            src, {"turns": [[0, "主持人", "要多久？"], [1, "陌生名字", "明天。"]]}, [0, 2], ""
        )
        self.assertEqual(bad, 2)
        self.assertEqual([x["text"] for x in clean], [x["text"] for x in src])

    def test_no_model(self):
        j = example()
        del j["report"]
        page = reading.render(j).decode()
        self.assertIn("未判定说话人", page)
        self.assertIn("可能还要6年。", page)
        self.assertNotIn("data:image", page)
        self.assertIn("基础阅读版", page)
        self.assertNotIn("嘉宾", page)

    def test_batched(self):
        rows = example()["rows"] * 900
        groups = list(reading.batches(rows))
        self.assertEqual([i for a, b in groups for i in range(a, b)], list(range(len(rows))))
        self.assertTrue(all(b - a <= 240 for a, b in groups))

    def test_source(self):
        data = {}
        engagement(
            data.update,
            {"digg_count": 100, "collect_count": 23, "share_count": 11, "author": "hidden"},
        )
        self.assertIn("23.0", data["engagement"])
        self.assertNotIn("hidden", data["engagement"])
        self.assertEqual(
            list(extract("https%3A%2F%2Fv.douyin.com%2Fabc123%2F"))[0]["url"],
            "https://v.douyin.com/abc123/",
        )
