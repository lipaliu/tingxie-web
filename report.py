"""Generate portable reports from trusted measurements and escaped user/model text."""

import base64
import html
import json
import re
from bisect import bisect_right

from analysis_api import SECTIONS


def clock(sec, precise=False):
    v = int(sec * 1000 + 0.5)
    label = f"{v // 3600000:02}:{v // 60000 % 60:02}:{v // 1000 % 60:02}"
    return label + (f".{v % 1000:03}" if precise else "")


def excerpt(rows, t):
    if not rows:
        return None
    pos = max(0, bisect_right([r["start"] for r in rows], t) - 1)
    if rows[pos]["end"] < t and pos + 1 < len(rows):
        pos += 1
    return pos if rows[pos]["start"] <= t + 6 and rows[pos]["end"] >= t - 6 else None


def stats(j, m):
    a = m.get("sound")
    v = m.get("picture")
    out = []
    if v:
        out.extend(
            [
                ("原始画面", f"{v['width']} × {v['height']}"),
                ("帧数", f"{v['frames']:,}"),
                ("平均帧率", f"{v['fps']} fps"),
                ("转场候选", str(len(v["changes"]))),
            ]
        )
    if a:
        out.extend(
            [
                ("音频峰值", f"{a['peak']} dBFS"),
                ("平均电平", f"{a['rms']} dBFS"),
                ("低能量区间", str(len(a["quiet"]))),
                ("低能量阈值", f"{a['gate']} dBFS"),
            ]
        )
    return out


CSS = """
:root{--ink:#14223a;--muted:#56667e;--blue:#154bb5;--line:#dbe3ee}
*{box-sizing:border-box}body{margin:0;background:linear-gradient(130deg,#f7faff,#dee7f3 50%,#f3f6fa) fixed;color:var(--ink);font:16px/1.78 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:1120px;margin:0 auto;padding:24px 32px 90px}aside,nav,header,section{border-radius:22px;padding:34px 40px;background:white;margin:18px 0;box-shadow:0 8px 42px #21396509}
header{background:radial-gradient(ellipse at top right,#5689e6,transparent 62%),linear-gradient(115deg,#0c1c36,#113a8a);color:white;padding:47px 44px}
h1,h2,h3{line-height:1.34;letter-spacing:-.02em;margin:8px 0 18px}h1{font-size:clamp(29px,4vw,48px);max-width:21em}h2{font-size:25px}h3{font-size:19px}
p{white-space:pre-line;overflow-wrap:anywhere;margin:10px 0}header p{font-size:18px;max-width:50em;color:#e7efff}
small,.muted,figcaption{font-size:13px;color:var(--muted)}header small{color:#d2e5ff}a,time,b{color:var(--blue);text-decoration:none}
time,small,b{font-variant-numeric:tabular-nums}a:hover{text-decoration:underline}
nav{padding:14px 24px;display:flex;gap:10px 23px;flex-wrap:wrap;font-size:14px;font-weight:600}
section>small{display:block;font-weight:600;letter-spacing:.08em;color:var(--blue)}
article{border-top:1px solid var(--line);padding:19px 0 12px}article>a,.top{font-size:13px;font-weight:600}
.top{float:right}blockquote{border-left:3px solid #749ff0;background:#f1f6ff;color:#46556d;padding:10px 18px;margin:14px 0;font-size:14px}
.grid,.shots{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px;margin:22px 0 14px}
.grid div{padding:12px 16px;background:#f1f5fb;border-radius:13px}.grid b{font-size:21px;display:block}
figure{margin:0}img{width:100%;border-radius:10px;background:#111e36;max-height:255px;object-fit:contain}
.track{display:flex;height:72px;align-items:center;gap:1px;margin:22px 0;background:#edf3ff;border-radius:10px;overflow:hidden}
.track i{background:#3767c8;flex:1}summary{cursor:pointer;color:var(--blue)}details{margin:18px 0}
.line{display:grid;grid-template-columns:106px 1fr;gap:8px;border-top:1px solid var(--line);padding:15px 0}.line p{margin:0}
:target{scroll-margin-top:15px}.line:target{background:#fff5d6}time{font:14px/2 ui-monospace,monospace}
@media(max-width:640px){main{padding:6px 11px}header,section,aside{padding:23px 19px}.line{display:block}nav{padding:16px}.top{font-size:12px}}
@media print{body{background:white}main{padding:0}section,header{box-shadow:none;padding:18px 0}header,header p,header small{background:white;color:#14223a}article,figure,.line{break-inside:avoid}nav,.top{display:none}}
"""


def render(j, m, frames, fmt):
    notes = list(j.get("notes", []))
    rows = j["rows"]
    r = j.get("report") or {}
    pic = m.get("picture")
    audio = m.get("sound")
    caption = j.get("caption", "") or "来源未提供发布文案。"
    title = j["title"]
    duration = clock(j["duration"])
    esc = html.escape
    if fmt == "json":
        return json.dumps(
            {
                "version": 1,
                "frameIndexBase": 0,
                "title": title,
                "duration": j["duration"],
                "caption": caption,
                "rows": rows,
                "metrics": m,
                "notes": notes,
                "report": r,
            },
            ensure_ascii=False,
            indent=2,
        ).encode()
    desc = "分析 · " + str(r.get("model", "")) if r else "基础报告 · 未调用分析模型"
    provenance = (
        "模型结合逐字稿、声画测量、"
        + str(r.get("samples", 0))
        + " 张选帧和 "
        + str(r.get("audioClips", 0))
        + " 段声音样本生成。请回到原片核对。"
        if r
        else "现有内容为逐字稿、技术测量和已保存批注。连接 API 后可生成核心观点和创作分析。"
    )
    provenance = r.get("source", provenance)
    intro = r.get("thesis") or " · ".join(
        [duration, f"{len(rows)} 段口播", f"{pic['frames']:,} 帧" if pic else "音频"]
    )
    head = f'<header id="top"><small>听写台　 /　{esc(desc)}　 ·　{duration}</small><h1>{esc(title)}</h1><p>{esc(intro)}</p></header>'
    content = []
    nav = []

    def md(s):
        return re.sub(r"([\\`*_{}\[\]<>#|!])", r"\\\1", str(s)).replace("\n", "  \n")

    lines = ["# " + md(title), md(desc) + " · " + duration, md(intro), md(provenance)]

    def section(key, title, body):
        num = f"{len(nav) + 1:02}"
        nav.append(f'<a href="#{key}">{esc(title)}</a>')
        content.append(
            f'<section id="{key}"><a class="top" href="#top">返回顶部 ↑</a><small>{num}</small><h2>{esc(title)}</h2>{body}</section>'
        )

    section("caption", "发布文案", f'<p>{esc(caption)}</p><p class="muted">{esc(provenance)}</p>')
    lines += ["## 发布文案", md(caption)]
    for k, label in SECTIONS.items():
        if not r.get(k):
            continue
        lines.append("## " + label)
        body = []
        for v in r[k]:
            span = clock(v["start"]) + " – " + clock(v["end"])
            pos = excerpt(rows, v["start"])
            href = f"#s{pos}" if pos is not None else "#track"
            item = f'<article><a href="{href}">{span} ↗</a><h3>{esc(v["title"])}</h3><p>{esc(v["detail"])}</p>'
            lines += ["### " + span + "　" + md(v["title"]), md(v["detail"])]
            if pos is not None:
                text = rows[pos]["text"]
                excerpt_text = text[:136] + ("…" if len(text) > 136 else "")
                item += f'<blockquote><a href="#s{pos}">{clock(rows[pos]["start"])}</a>　{esc(excerpt_text)}</blockquote>'
                lines += ["> " + clock(rows[pos]["start"]) + "　" + md(excerpt_text)]
            body.append(item + "</article>")
        section(k, label, "".join(body))
    values = stats(j, m)
    lines += ["## 音画测量"] + [a + "　" + b for a, b in values]
    text = (
        '<div class="grid">'
        + "".join(f"<div><small>{a}</small><b>{b}</b></div>" for a, b in values)
        + "</div>"
    )
    if audio:
        wave = audio["wave"]
        step = max(1, len(wave) // 340)
        text += (
            '<div class="track">'
            + "".join(
                f'<i style="height:{max(1, min(100, (max(wave[i : i + step]) + 65) * 1.6)):.1f}%"></i>'
                for i in range(0, len(wave), step)
            )
            + "</div>"
        )
    disclaimer = "声音为单声道分析轨的相对电平，低能量区间持续至少 0.5 秒。转场根据帧间亮度与画面差异估计，动作、字幕和闪光都可能触发。"
    text += f'<p class="muted">{disclaimer}</p>'
    lines.append(disclaimer)
    if m.get("issue"):
        text += "<p>" + esc(m["issue"]) + "</p>"
        lines.append(md(m["issue"]))
    if frames:
        text += '<div class="shots">'
        for num, (at, data) in sorted(frames.items()):
            encoded = base64.b64encode(data).decode()
            text += f'<figure id="f{num}"><img alt="原片第 {num + 1} 帧" src="data:image/jpeg;base64,{encoded}"><figcaption>{clock(at, True)}　·　第 {num + 1} 帧</figcaption></figure>'
        text += "</div>"
    for label, entries in [
        (
            "转场候选",
            [
                f"{clock(v['time'], True)}　 ·　第 {v['frame'] + 1} 帧　 ·　{v['kind']}　 ·　帧差 {v['score']}%"
                for v in (pic or {}).get("changes", [])
            ],
        ),
        (
            "低能量区间",
            [clock(a, True) + " – " + clock(b, True) for a, b in (audio or {}).get("quiet", [])],
        ),
    ]:
        if entries:
            text += (
                f"<details><summary>{label} · {len(entries)}</summary>"
                + "".join("<p>" + x + "</p>" for x in entries)
                + "</details>"
            )
            lines += ["### " + label, "\n".join("- " + x for x in entries)]
    section("track", "音画测量", text)
    if notes:
        lines.append("## 逐帧批注")
        cards = ""
        for v in notes:
            tag = f"{clock(v['time'], True)}　 ·　第 {v['frame'] + 1} 帧　 ·　{v['kind']}"
            lines += ["### " + md(tag), md(v["text"])]
            tag = f'<a href="#f{v["frame"]}">{esc(tag)} ↗</a>' if v["frame"] in frames else esc(tag)
            cards += f"<article><b>{tag}</b><p>{esc(v['text'])}</p></article>"
        section("notes", "逐帧批注", cards)
    body = []
    lines += ["## 口播逐字稿"]
    for i, v in enumerate(rows):
        ts = clock(v["start"])
        body.append(f'<div class="line" id="s{i}"><time>{ts}</time><p>{esc(v["text"])}</p></div>')
        lines.append(f"**[{ts}]** " + md(v["text"]))
    section("source", "口播逐字稿", "".join(body) or "未识别出清晰人声。")
    if fmt == "md":
        return ("\n\n".join(lines) + "\n").encode("utf-8-sig")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:"><title>{esc(title)} · 视频拆解</title><style>{CSS}</style></head><body><main>{head}<nav>{"".join(nav)}</nav>{"".join(content)}</main></body></html>""".encode()
