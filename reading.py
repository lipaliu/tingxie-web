"""Standalone, text-first edition. All media, secrets and job handles stay outside the file."""

import base64
import hashlib
import math
import re
from bisect import bisect_right
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from fetch import extract

STATIC = Path(__file__).resolve().parent / "static"
STYLE = (STATIC / "reader.css").read_text(encoding="utf-8")
SCRIPT = (STATIC / "reader.js").read_text(encoding="utf-8")
DIGEST = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
POLICY = f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{DIGEST}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def clock(n):
    s = int(n)
    return (f"{s // 3600:02d}:" if s >= 3600 else "") + f"{s // 60 % 60:02d}:{s % 60:02d}"


def safe_source(j):
    raw = j.get("url") or ""
    item = next(extract(raw), None)
    if not item or item["url"] != raw:
        return ""
    u = urlsplit(raw)
    if item["site"] == "YouTube":
        return raw
    return u._replace(query="", fragment="").geturl()


def glue(a, b):
    if not a or not b:
        return a + b
    if re.match(r"[，。！？；：、,.;!?]", b):
        return a + b
    if a[-1].isascii() and a[-1].isalnum() and b[0].isascii() and b[0].isalnum():
        return a + " " + b
    return a + b


def plain(rows, chapters):
    out = []
    chapter = 0
    for r in rows:
        t = r["start"]
        text = r["text"].strip()
        if not text:
            continue
        split = False
        while chapter + 1 < len(chapters) and t >= chapters[chapter + 1][0]:
            split = True
            chapter += 1
        if (
            out
            and not split
            and t - out[-1]["end"] < 1.7
            and t - out[-1]["start"] < 26
            and len(out[-1]["text"]) + len(text) <= 165
            and not re.search("[？?]$", out[-1]["text"])
        ):
            out[-1].update(end=r["end"], text=glue(out[-1]["text"], text))
        else:
            out.append(dict(start=t, end=r["end"], speaker="", text=text))
    return out


def chapters_for(j):
    r = j.get("report") or {}
    a = r.get("reading") or {}
    rows = j["rows"]
    if not rows:
        return []
    t = [x["start"] for x in rows]
    secs = j["duration"]
    sources = a.get("chapters") or [
        [p["start"], p["title"], p["title"]] for p in r.get("structure", [])
    ]
    if not sources:
        size = 180 if secs >= 600 else 90 if secs >= 180 else max(secs, 1)
        sources = [[k * size, "", ""] for k in range(max(1, math.ceil(secs / size)))]
    out = []
    for n, (s, title, head) in enumerate(sources):
        k = 0 if n == 0 else max(0, bisect_right(t, s + 0.001) - 1)
        if out and out[-1][0] >= t[k]:
            continue
        if not title:
            title = "口播原文" if len(sources) == 1 else f"第 {len(out) + 1} 节"
            head = title
        out.append((t[k], title, head))
    return out


def title_for(j):
    r = j.get("report") or {}
    a = r.get("reading") or {}
    text = a.get("headline") or j["title"].strip()
    return re.split(r"\s+#|[｜|]", text, 1)[0][:100].strip() or "口播整理稿"


def shell(title, byline, meta, source, chap_links, idea_links, talk, analysis):
    # Fragments are assembled by the renderer from escaped text and numeric anchors only.
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{POLICY.split("; frame-ancestors")[0]}"><title>{escape(title)}｜阅读版</title><style>{STYLE}</style></head>
<body data-view="talk"><header><div class="brand"><span>{escape(byline)}</span>{source}</div><h1>{escape(title)}</h1><p>{escape(meta)}</p></header>
<nav aria-label="阅读模式"><div><a id="talkTab" href="#transcript" aria-current="page">口播整理稿</a><a id="ideasTab" href="#analysis">核心观点与拆解</a><button id="menu" aria-expanded="false">目录</button><button id="print">打印本页</button></div></nav>
<main><aside><div class="talk"><strong>按章节阅读</strong>{chap_links}</div><div class="ideas"><strong>拆解目录</strong>{idea_links}</div></aside>
<article id="transcript" class="talk">{talk}<footer><a href="#transcript">返回口播开头 ↑</a>　<a href="#analysis">核心观点与拆解 →</a></footer></article>
<article id="analysis" class="ideas"><p class="note">点击时间码跳到相应口播段落，使用浏览器后退返回原处。</p>{analysis}<footer><a href="#analysis">返回拆解开头 ↑</a>　<a href="#transcript">阅读口播稿 →</a></footer></article></main>
<script>{SCRIPT}</script></body></html>""".encode()


def render(j):
    r = j.get("report") or {}
    a = r.get("reading") or {}
    title = title_for(j)
    byline = a.get("byline") or j.get("author") or j.get("site") or "口播笔记"
    url = safe_source(j)
    link = (
        f'<a href="{escape(url)}" rel="noopener noreferrer" target="_blank">{escape(j.get("site") or "")}原片 ↗</a>'
        if url
        else ""
    )
    caption = escape(j.get("caption") or "来源未提供发布文案。")
    chapters = chapters_for(j)
    lines = a.get("turns") or plain(j["rows"], chapters)
    t = [x["start"] for x in lines]
    minutes = round(j["duration"] / 60)
    length = (
        f"约 {minutes} 分钟" if j["duration"] >= 60 else f"约 {max(1, round(j['duration']))} 秒"
    )
    date = j.get("published")
    info = "　 ·　 ".join(
        x
        for x in [
            date + " 发布" if date else "",
            length,
            f"{len(chapters)} 个章节" if chapters else "无口播",
        ]
        if x
    )
    intro = (
        "按原片顺序整理，保留提问、回答、片头选段与预告。章节标题由编辑整理。人物及发言归属按语境推断，专名、交叠发言和时间码请回听核对。"
        if a.get("turns")
        else "按原片顺序合并相邻的自动转写片段。时间码为段落起点，未判定说话人，请回听核对。"
    )
    if a.get("fallbacks"):
        intro += f" 其中 {a['fallbacks']} 段校订未通过，已保留对应转写原文。"
    if not lines:
        intro = j.get("message") or "未识别出清晰口播。"
    talk = [
        f'<h2>发布文案</h2><blockquote>{caption}</blockquote><p class="note">{escape(intro)}</p>'
    ]
    if lines:
        talk.append(
            '<p class="note">文中判断和数字均按节目语境记录，未经独立核实。精剪片段里相邻的两句话可能出自不同问答。</p>'
        )
    contents = []
    idx = 0
    voices = []
    for n, (s, short, heading) in enumerate(chapters):
        stop = chapters[n + 1][0] if n + 1 < len(chapters) else math.inf
        if idx >= len(t) or t[idx] >= stop:
            continue
        contents.append(f'<a href="#s{n}"><time>{clock(t[idx])}</time>{escape(short)}</a>')
        talk.append(f'<section id="s{n}"><h2><time>{clock(t[idx])}</time>{escape(heading)}</h2>')
        while idx < len(lines) and t[idx] < stop:
            line = lines[idx]
            sp = line.get("speaker", "")
            if sp and sp not in voices:
                voices.append(sp)
            alt = (
                " alt"
                if sp
                and ("主持" in sp or "提问" in sp or ("嘉宾" not in sp and voices.index(sp) % 2))
                else ""
            )
            talk.append(
                f'<div class="speech{alt}" id="t{idx}"><div><a href="#t{idx}">{clock(t[idx])}</a><b>{escape(sp)}</b></div><p>{escape(line["text"])}</p></div>'
            )
            idx += 1
        talk.append("</section>")

    def stamp(s):
        if not t:
            return clock(s)
        k = max(0, bisect_right(t, s + 0.0001) - 1)
        return f'<a class="stamp" href="#t{k}">{clock(s)}</a>'

    def prose(v):
        # Editorial text may use an inline numeric second as an evidence reference.
        def ref(m):
            s = float(m[1])
            return stamp(s) if s <= j["duration"] else ""

        return re.sub(r"\[\[(\d{1,5}(?:\.\d{1,4})?)\]\]", ref, escape(v))

    def para(v):
        return "<p>" + prose(v) + "</p>" if v else ""

    def text(k):
        return para(a.get(k, ""))

    def list_of(key):
        result = []
        for x in r.get(key, []):
            v = prose(x["detail"])
            if 'class="stamp"' not in v:
                v = stamp(x["start"]) + "　" + v
            result.append(f"<li><strong>{escape(x['title'])}</strong>　{v}</li>")
        return "<ul>" + "".join(result) + "</ul>" if result else ""

    def table(key, cols):
        out = []
        for x in r.get(key, []):
            out.append(
                f"<tr><td>{stamp(x['start'])}–{stamp(x['end'])}</td><td>{prose(x['title'])}</td><td>{prose(x['detail'])}</td></tr>"
            )
        if not out:
            return '<p class="note">现有材料不足以支持这一项判断。</p>'
        return (
            '<div class="sheet"><table><thead><tr>'
            + "".join("<th>" + c + "</th>" for c in cols)
            + "</tr></thead><tbody>"
            + "".join(out)
            + "</tbody></table></div>"
        )

    ideas = []
    analysis = []

    def section(title, body):
        n = len(ideas)
        tag = "一二三四五六七"[n] + "、" + title
        ideas.append(f'<a href="#a{n}">{tag}</a>')
        analysis.append(f'<h2 id="a{n}">{tag}</h2>' + body)

    section(
        "发布文案",
        f"<p>{escape(byline)}　{escape(date or '')}　{link}</p><blockquote>{caption}</blockquote>"
        + text("context"),
    )
    if r:
        section(
            "核心判断",
            para(r["thesis"])
            + list_of("points")
            + (
                "<p><strong>证据边界</strong>　" + prose(a["limits"]) + "</p>"
                if a.get("limits")
                else ""
            ),
        )
        head = "标题与前 90 秒" if j["duration"] > 90 else "标题与开场"
        section(
            head,
            text("titleNote")
            + table("hooks", ("时间", "画面和声音", "叙事作用"))
            + text("cutRisk"),
        )
        section(
            f"{minutes} 分钟的脚本结构" if minutes >= 2 else "脚本结构",
            table("structure", ("时间", "观众在等什么", "节目怎么推进")),
        )
        section(
            "哪些设计可能帮助传播",
            para(j.get("engagement", "")) + list_of("patterns") + text("motivation"),
        )
        section(
            "适合回看的片段",
            table("clips", ("选段", "短片标题（编辑拟写）", "剪辑时保留什么")) + text("takeaway"),
        )
    else:
        section(
            "核心判断",
            '<p class="note">这是自动转写的基础阅读版。请在听写台连接分析 API 并生成完整阅读版，即可查看观点、开头、脚本结构和选段分析。</p>',
        )
    return shell(
        title,
        byline,
        info,
        link,
        "".join(contents),
        "".join(ideas),
        "".join(talk),
        "".join(analysis),
    )


def batches(rows):
    start = 0
    size = 0
    for i, row in enumerate(rows):
        s = len(row["text"])
        if i > start and (size + s > 3600 or i - start >= 240):
            yield start, i
            size = 0
            start = i
        size += s
    if start < len(rows):
        yield start, len(rows)


def edit_input(j, edition, b, e, cuts):
    rows = j["rows"]
    return {
        "节目": edition.get("headline", j["title"]),
        "人物依据": edition.get("speakers", ""),
        "文案": j.get("caption", "")[:1200],
        "章节首行": [i - b for i in cuts if b <= i < e],
        "前文仅供判断人物": [r["text"] for r in rows[max(0, b - 3) : b]],
        "待校订_行号与口播": [[i, r["text"]] for i, r in enumerate(rows[b:e])],
        "后文仅供判断人物": [r["text"] for r in rows[e : e + 2]],
    }


def faithful(src, draft):
    from difflib import SequenceMatcher

    def clean(s):
        return re.sub(r"[^\w%％.+-]", "", s.casefold()).replace("％", "%")

    if not draft or len(draft) > max(2 * len(src), len(src) + 16):
        return False
    a, b = clean(src), clean(draft)
    if re.findall(r"[+-]?\d+(?:\.\d+)?%?", a) != re.findall(r"[+-]?\d+(?:\.\d+)?%?", b):
        return False
    if re.findall(
        r"不|没|未|无|可能|除非|如果|或许|并非|否认|[千万亿增减涨跌升降]", a
    ) != re.findall(r"不|没|未|无|可能|除非|如果|或许|并非|否认|[千万亿增减涨跌升降]", b):
        return False
    if a == b:
        return True
    return (
        len(a) > 8
        and len(b) >= len(a) * 0.78
        and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.82
    )


def edited(rows, proposal, breaks, allowed):
    labels = {}
    if not isinstance(proposal, dict) or not isinstance(proposal.get("turns"), list):
        raise ValueError()
    for x in proposal["turns"]:
        if not isinstance(x, list) or len(x) != 3:
            raise ValueError()
        k, person, line = x
        if (
            type(k) is not int
            or not (0 <= k < len(rows))
            or (labels and k <= max(labels))
            or not isinstance(person, str)
            or not isinstance(line, str)
        ):
            raise ValueError()
        person = person.strip()[:28]
        if (
            person
            not in {
                "主持人",
                "嘉宾",
                "对谈",
                "旁白",
                "讲述者",
                "发言人",
                "提问者",
                "回答者",
                "受访者",
            }
            and person not in allowed
        ):
            person = "发言人"
        labels[k] = (person, line.strip())
    if 0 not in labels:
        raise ValueError()
    boundaries = sorted({*labels, *breaks, len(rows)})
    clean = []
    failed = 0
    for b, e in zip(boundaries, boundaries[1:]):
        original = ""
        for x in rows[b:e]:
            original = glue(original, x["text"].strip())
        name, value = labels.get(b, ("", ""))
        if len(original) > 360 or not faithful(original, value):
            failed += 1
            clean.extend(plain(rows[b:e], []))
        else:
            clean.append(
                dict(start=rows[b]["start"], end=rows[e - 1]["end"], text=value, speaker=name)
            )
    return clean, failed


async def polish(j, report, cfg, check):
    import asyncio

    import analysis_api as ai

    rows = j["rows"]
    if not rows or not report.get("reading"):
        return
    edition = report["reading"]
    t = [r["start"] for r in rows]
    cuts = [max(0, bisect_right(t, c[0] + 0.001) - 1) for c in chapters_for(dict(j, report=report))]
    allowed = (
        j["title"] + j.get("caption", "") + j.get("author", "") + "".join(r["text"] for r in rows)
    )
    out = []
    failed = 0
    spans = list(batches(rows))
    for k, (b, e) in enumerate(spans):
        j["stage_note"] = f"整理口播与发言人 · {k + 1} / {len(spans)}"
        payload = edit_input(j, edition, b, e, cuts)
        check()
        try:
            answer = await asyncio.to_thread(ai.request_json, cfg, payload, [], [], ai.EDIT, 11000)
            part, bad = edited(rows[b:e], answer, payload["章节首行"], allowed)
            out.extend(part)
            failed += bad
        except (TypeError, ValueError, KeyError, IndexError):
            out.extend(
                plain(rows[b:e], [(t[v], "", "") for v in [b] + [w for w in cuts if b < w < e]])
            )
            failed += 1
    edition["turns"] = out
    edition["fallbacks"] = failed
