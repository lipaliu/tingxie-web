"""Fetch one shared video. Only first-party pages and their media hosts are accepted."""

import contextlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import requests

MAX_BYTES = int(os.getenv("MAX_MB", "700")) * 1024 * 1024
MAX_SEC = int(os.getenv("MAX_MINUTES", "180")) * 60
FFMPEG = os.getenv("FFMPEG") or shutil.which("ffmpeg")
NODE = os.getenv("NODE") or shutil.which("node")
IOS = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
WEB = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36"
)
DY = ("douyin.com", "iesdouyin.com")
DY_MEDIA = (
    "v5-dy-ov-experiment.zjcdn.com",
    "jspcdn.cn",
    "qtaeixd.com",
    "ixigua.com",
    "douyinvod.com",
    "douyin.com",
    "iesdouyin.com",
    "snssdk.com",
    "bytecdn.cn",
    "bytedance.com",
    "douyinpic.com",
    "byteimg.com",
    "amemv.com",
    "pstatp.com",
)
XHS = ("xiaohongshu.com", "xhslink.com", "xhslink.cn", "rednote.com")
XHS_MEDIA = ("xhscdn.com", "xiaohongshu.com", "rednote.com", "xhscdn.net")
YT = ("youtube.com", "youtu.be", "youtube-nocookie.com")
XHS_ERROR = "小红书未返回视频。请粘贴 App 刚复制的完整分享链接，或上传本地视频。"
DY_ERROR = "抖音未返回可下载的视频。请重新复制公开作品的分享链接，或导入本地视频。"
NET_ERROR = "无法连接视频平台，请检查网络后重试。"
NO_VIDEO = "这是图文笔记，没有可转写的视频。请换一个视频链接。"


def allowed(link, domains):
    u = urlsplit(link)
    h = (u.hostname or "").lower()
    alt_port = (
        u.scheme == "https"
        and u.port == 18043
        and h.endswith(".qtaeixd.com")
        and re.match(r"^/v[0-9][a-z0-9.-]*[.]douyinvod[.]com/", u.path)
    )
    return (
        u.scheme in ("https", "http")
        and (u.port in (None, 443) or alt_port)
        and re.fullmatch(r"[a-z0-9.-]+(?::(?:443|18043))?", u.netloc.lower())
        and not u.username
        and not u.password
        and "\\" not in u.netloc
        and any(h == d or h.endswith("." + d) for d in domains)
    )


def get(s, link, domains, *, ref=None, offset=None):
    """Keep redirects within the expected platform or CDN."""
    for _ in range(8):
        if not allowed(link, domains):
            if offset is not None:
                print(
                    "Unexpected video host",
                    re.sub("[^a-zA-Z0-9.-]", "", urlsplit(link).hostname or "")[-65:],
                    file=sys.stderr,
                )
                raise requests.RequestException("Unexpected media redirect")
            raise ValueError("分享链接跳转到不支持的网站，请检查原链接。")
        u = urlsplit(link)
        if not all(
            ipaddress.ip_address(info[4][0]).is_global
            for info in socket.getaddrinfo(u.hostname, u.port or 443, type=socket.SOCK_STREAM)
        ):
            raise ValueError("无法访问该视频来源。")
        headers = {"Referer": ref} if ref else {}
        if offset is not None:
            headers.update({"Range": f"bytes={offset}-", "Accept-Encoding": "identity"})
        r = s.get(
            link.replace("http://", "https://", 1),
            headers=headers,
            allow_redirects=False,
            timeout=(10, 28),
            stream=True,
        )
        if not r.is_redirect:
            if not r.ok:
                r.close()
                r.raise_for_status()
            return r
        link = urljoin(r.url, r.headers["Location"]).replace("http://", "https://", 1)
        r.close()
    raise ValueError("链接重复跳转，请重新复制分享链接。")


def html(r):
    buf = bytearray()
    for block in r.iter_content(131072):
        buf.extend(block)
        if len(buf) > 12 * 1024 * 1024:
            raise ValueError("网页过大，请检查是否分享了单条视频。")
    return buf.decode("utf-8", "replace")


def state(text, name):
    marker = re.search(r"window\." + re.escape(name) + r"\s*=\s*", text)
    if not marker:
        return {}
    body = text[marker.end() :].split("</script>", 1)[0]
    try:
        return json.JSONDecoder().raw_decode(body)[0]
    except ValueError:
        # Some serialized JS fields, e.g. a missing counter, use undefined.
        body = re.sub(r"([:,\[])\s*undefined(?=\s*[,}\]])", r"\1null", body)
        try:
            return json.JSONDecoder().raw_decode(body)[0]
        except ValueError:
            return {}


def dy_id(link):
    u = urlsplit(link)
    m = re.search(r"/(?:video|note|slides)/(\d{10,22})(?:/|$)", u.path)
    if m:
        return m[1]
    q = parse_qs(u.query)
    return next(
        (
            v
            for k in ("modal_id", "aweme_id", "item_id")
            for v in q.get(k, [])
            if re.fullmatch(r"\d{10,22}", v)
        ),
        None,
    )


def engagement(send, stats):
    import datetime

    if not send or not isinstance(stats, dict):
        return
    values = {}
    for field, tag in [
        ("digg_count", "赞"),
        ("collect_count", "收藏"),
        ("share_count", "分享"),
        ("comment_count", "评论"),
        ("likedCount", "赞"),
        ("collectedCount", "收藏"),
        ("shareCount", "分享"),
        ("commentCount", "评论"),
    ]:
        value = stats.get(field)
        if type(value) in (str, int) and re.fullmatch("[0-9]{1,14}", str(value)):
            values[tag] = int(value)
    if not any(values.values()):
        return
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime(
        "%Y年%m月%d日"
    )
    msg = (
        now
        + "读取分享页，显示"
        + "、".join(f"{x:,} 次{k}" if k != "赞" else f"{x:,} 个赞" for k, x in values.items())
        + "。"
    )
    if values.get("赞") and "收藏" in values and "分享" in values:
        msg += f"每 100 个赞对应约 {100 * values['收藏'] / values['赞']:.1f} 次收藏、{100 * values['分享'] / values['赞']:.1f} 次分享。"
    send(engagement=msg + "这些互动数无法说明观众看到了哪一秒，也无法证明某种剪辑带来了多少播放。")


def publish_meta(send, author, ts):
    import datetime

    if not send:
        return
    if isinstance(author, str) and author:
        send(author=author[:80])
    try:
        stamp = int(ts)
        if stamp > 100000000000:
            stamp = stamp // 1000
        if 1000000000 < stamp < 5000000000:
            dt = datetime.datetime.fromtimestamp(
                stamp, datetime.timezone(datetime.timedelta(hours=8))
            )
            send(published=dt.strftime("%Y-%m-%d"))
    except (TypeError, ValueError, OverflowError):
        pass


def douyin(s, link, send=None):
    s.headers["User-Agent"] = IOS
    vid = dy_id(link)
    data = {}
    if not vid:
        with get(s, link, DY) as r:
            vid = dy_id(r.url)
            if vid:
                data = state(html(r), "_ROUTER_DATA")
    if not vid:
        raise ValueError(DY_ERROR)
    ref = f"https://www.iesdouyin.com/share/video/{vid}/"
    if not data:
        with get(s, ref, DY) as r:
            data = state(html(r), "_ROUTER_DATA")
    for page in (data.get("loaderData") or {}).values():
        for row in ((page or {}).get("videoInfoRes") or {}).get("item_list") or []:
            if str(row.get("aweme_id")) != vid:
                continue
            if row.get("images"):
                raise ValueError("这条抖音是图文作品，请换一个视频链接。")
            media = ((row.get("video") or {}).get("play_addr") or {}).get("url_list")
            if media:
                publish_meta(
                    send, (row.get("author") or {}).get("nickname"), row.get("create_time")
                )
                engagement(send, row.get("statistics"))
                return row.get("desc") or "抖音 " + vid, media, ref
    raise ValueError(DY_ERROR)


def xhs_note(data, vid, send=None):
    notes = (data.get("note") or {}).get("noteDetailMap") or {}
    note = (notes.get(vid) or {}).get("note") or {}
    if not note:
        # Mobile share page
        for key in ("noteData", "noteDetail", "note"):
            section = data.get(key) or {}
            for field in ("data", "note", "noteDetail", "noteInfo"):
                o = section.get(field) or {}
                if isinstance(o, dict) and isinstance(o.get("noteData"), dict):
                    o = o["noteData"]
                if isinstance(o, dict) and str(o.get("noteId") or o.get("id")) == vid:
                    note = o
                    break
    if note.get("type") in ("normal", "image") and not note.get("video"):
        raise ValueError(NO_VIDEO)
    video = note.get("video") or {}
    streams = (video.get("media") or {}).get("stream") or {}
    urls = []
    for codec in dict.fromkeys(["h264", "h265", *streams]):
        variants = streams.get(codec) or []
        for track in sorted(variants, key=lambda x: x.get("height") or 0, reverse=True):
            urls += [track.get("masterUrl"), *(track.get("backupUrls") or [])]
    key = (video.get("consumer") or {}).get("originVideoKey")
    if key and re.fullmatch(r"[\w./-]+", key):
        urls.append("https://sns-video-bd.xhscdn.com/" + key)
    if send:
        publish_meta(
            send,
            (note.get("user") or {}).get("nickname"),
            note.get("time") or note.get("createTime"),
        )
        engagement(send, note.get("interactInfo"))
        send(
            caption="\n".join(
                dict.fromkeys(
                    v for v in [note.get("title"), note.get("desc")] if isinstance(v, str) and v
                )
            )[:6000]
        )
    title = note.get("title") or note.get("desc") or "小红书 " + vid
    return title, list(
        dict.fromkeys(
            u.replace("http://", "https://", 1) for u in urls if u and allowed(u, XHS_MEDIA)
        )
    )


def xiaohongshu(s, link, send=None):
    for agent in (IOS, WEB):
        s.headers["User-Agent"] = agent
        with get(s, link, XHS) as r:
            m = re.search(
                r"/(?:explore|discovery/item|profile/[a-z0-9]+)/([\da-f]{16,32})(?:/|$)",
                urlsplit(r.url).path,
                re.I,
            )
            if not m:
                continue
            title, urls = xhs_note(state(html(r), "__INITIAL_STATE__"), m[1], send)
            if urls:
                return title, urls, "https://www.xiaohongshu.com/"
    raise ValueError(XHS_ERROR)


def stream_video(s, target, domains, title, urls, ref, send):
    """Resume interrupted HTTP transfers using only verified, contiguous byte ranges."""
    send(title=clean(title), status="下载视频", progress=0.02)
    for url in urls[:6]:
        if not allowed(url, domains):
            continue
        offset = 0
        size = 0
        failures = 0
        last = 0
        resolved = url
        with target.open("wb") as out:
            while failures < 6:
                try:
                    requested = offset
                    with get(s, resolved, domains, ref=ref, offset=offset) as r:
                        if (
                            not r.headers.get("Content-Type", "")
                            .lower()
                            .startswith(("video/", "application/octet-stream", "binary/"))
                        ):
                            break
                        resolved = r.url
                        if r.status_code == 206:
                            cr = re.fullmatch(
                                r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", "")
                            )
                            if not cr or int(cr[1]) != offset or (size and size != int(cr[3])):
                                raise requests.RequestException("range mismatch")
                            size = int(cr[3])
                        else:
                            if offset:
                                offset = 0
                                out.seek(0)
                                out.truncate(0)
                            size = int(r.headers.get("Content-Length") or 0)
                        if size > MAX_BYTES:
                            raise ValueError("视频超过大小上限，请上传较小的文件。")
                        for block in r.iter_content(128 * 1024):
                            if offset + len(block) > MAX_BYTES:
                                raise ValueError("视频超过大小上限，请上传较小的文件。")
                            out.write(block)
                            offset += len(block)
                            now = time.monotonic()
                            if now - last > 0.45:
                                last = now
                                frac = min(1, offset / size) if size else 0
                                send(
                                    status="下载视频  "
                                    + (f"{frac:.0%}" if size else f"{offset / 1048576:.1f} MB"),
                                    progress=0.02 + 0.16 * frac,
                                )
                        if offset > 1024 and (size == offset or not size):
                            return target, clean(title)
                        if offset <= requested or offset > size:
                            raise requests.RequestException("incomplete")
                        failures = 0
                except requests.RequestException:
                    failures += 1
                    if failures >= 6:
                        break
                    send(status=f"下载中断，正在续传（第 {failures} 次）")
                    if failures >= 2:
                        resolved = url
                    time.sleep(min(7, 1.4**failures))
    raise ValueError("平台未提供完整视频，请稍后重试或导入本地视频。")


@contextlib.contextmanager
def child(cmd, **kwargs):
    proc = subprocess.Popen(cmd, start_new_session=False, **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        proc.wait()


def clean(title):
    t = re.sub(r'[\x00-\x1f\x7f/:\\?*"<>|\u202a-\u202e\u2066-\u2069]+', " ", str(title))
    t = " ".join(t.split()).strip(" .")
    t = t.split(" #")[0].strip() or t
    return t.encode("utf-8")[:140].decode("utf-8", "ignore").rstrip(" .") or "视频"


def youtube(link, tmp, send):
    # Always use the single-video URL, even when copied from a playlist.
    if not re.fullmatch(r"https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}", link):
        raise ValueError("请粘贴单条 YouTube 视频链接。")
    cmd = [
        sys.executable,
        "-IB",
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-plugin-dirs",
        "--no-cache-dir",
        "--no-playlist",
        "--no-remote-components",
        "--js-runtimes",
        "node:" + NODE,
        "--ffmpeg-location",
        FFMPEG,
        "--max-filesize",
        str(MAX_BYTES),
        "--socket-timeout",
        "18",
        "--retries",
        "2",
        "--fragment-retries",
        "2",
        "--extractor-retries",
        "1",
        "--abort-on-unavailable-fragments",
        "--no-simulate",
        "--newline",
        "--progress",
        "--progress-template",
        "download:DL %(info.format_id)s %(progress._percent_str)s",
        "--print",
        "before_dl:TITLE %(title)j",
        "--print",
        "before_dl:UPLOADER %(uploader)j",
        "--print",
        "before_dl:DATE %(upload_date)j",
        "--print",
        "before_dl:DESC %(description)j",
        "--print",
        "after_move:PATH %(filepath)j",
        "--match-filters",
        f"!is_live & !is_upcoming & duration<=?{MAX_SEC}",
        "-f",
        "bv[height<=720][ext=mp4][vcodec^=avc]+ba[ext=m4a]/b[ext=mp4]/bv*[height<=720]+ba/b",
        "--merge-output-format",
        "mp4",
        "-o",
        "source.%(ext)s",
        "--",
        link,
    ]
    title, path, err = "YouTube 视频", None, ""
    last = 0
    with child(
        cmd,
        cwd=tmp,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf8",
        errors="replace",
    ) as p:
        for raw in p.stdout:
            line = raw.strip()
            if line.startswith("TITLE "):
                title = clean(json.loads(line[6:]))
                send(title=title, status="下载视频", progress=0.02)
            elif line.startswith("UPLOADER "):
                try:
                    publish_meta(send, json.loads(line[9:]), None)
                except ValueError:
                    pass
            elif line.startswith("DATE "):
                date = line[5:].strip('"')
                if re.fullmatch(r"\d{8}", date):
                    send(published=f"{date[:4]}-{date[4:6]}-{date[6:]}")
            elif line.startswith("DESC "):
                try:
                    desc = json.loads(line[5:])
                    if isinstance(desc, str):
                        send(caption=desc[:6000])
                except ValueError:
                    pass
            elif line.startswith("PATH "):
                path = Path(json.loads(line[5:])).resolve()
            elif line.startswith("DL "):
                now = time.monotonic()
                if now - last < 0.30:
                    continue
                last = now
                m = re.search(r"([\d.]+)%", line)
                send(status="下载音视频  " + (m[0] if m else ""), progress=0.06)
            else:
                err = (err + line.lower())[-4000:]
        result = p.wait()
    if (
        path
        and path.parent == tmp
        and path.is_file()
        and path.suffix in (".mp4", ".mkv", ".webm", ".mov")
        and not result
    ):
        return path, title
    if "timed out" in err or "unable to download webpage" in err or "network" in err:
        raise ValueError(NET_ERROR)
    if not result or "live event" in err:
        raise ValueError("请使用时长和大小在限制内的非直播视频。")
    if any(v in err for v in ("sign in", "private video", "cookies", "confirm your age", "403")):
        raise ValueError(
            "YouTube 要求登录、验证或限制了下载。请使用可公开访问的视频，或上传本地文件。"
        )
    raise ValueError("无法下载这条 YouTube 视频，请检查链接、网络和视频的可用性。")


def download(link, tmp, send):
    if allowed(link, YT):
        send(status="解析 YouTube 视频", progress=0.01)
        return youtube(link, tmp, send)
    is_dy = allowed(link, DY)
    if not is_dy and not allowed(link, XHS):
        raise ValueError("不支持这个网址。")
    send(status="解析抖音视频" if is_dy else "解析小红书笔记", progress=0.01)
    with requests.Session() as s:
        s.trust_env = False
        s.headers.update({"Accept-Language": "zh-CN,zh;q=0.9", "User-Agent": WEB})
        try:
            info = douyin(s, link, send) if is_dy else xiaohongshu(s, link, send)
            if is_dy:
                send(caption=str(info[0])[:6000])
            return stream_video(
                s, tmp / "source.mp4", DY_MEDIA if is_dy else XHS_MEDIA, *info, send
            )
        except requests.HTTPError:
            raise ValueError(DY_ERROR if is_dy else XHS_ERROR) from None
        except requests.RequestException:
            raise ValueError(NET_ERROR) from None


# Only individual video links and platform share links can reach network code.
URL_PATTERN = re.compile(
    r"(?i)(?<![a-z0-9@._/-])(?:https?://|(?=(?:[a-z0-9-]+\.)*(?:douyin\.com|iesdouyin\.com|xiaohongshu\.com|xhslink\.com|xhslink\.cn|rednote\.com|youtube\.com|youtu\.be|youtube-nocookie\.com)/))[a-z0-9.%_~:/?&=+@!$*#-]+"
)


def extract(text):
    seen = set()
    text = text.replace(r"https\://", "https://").replace(r"http\://", "http://")
    text = re.sub(r"[\u200b-\u200d\ufeff]", "", text).replace("：//", "://")
    text = re.sub(r"(?i)https?%3a%2f%2f[^\s\u4e00-\u9fff]+", lambda m: unquote(m[0]), text)
    for raw in URL_PATTERN.findall(text):
        if len(raw) > 5000:
            continue
        full = raw.rstrip(".!")
        if "://" not in full:
            full = "https://" + full
        try:
            u = urlsplit(full)
            if u.username or u.password or u.port:
                continue
            host = u.netloc.lower()
            path = u.path.rstrip("/")
            fields = path.strip("/").split("/")
            query = parse_qs(u.query)
        except ValueError:
            continue
        link = u._replace(scheme="https", netloc=host, fragment="").geturl()
        if host in (
            "www.youtube.com",
            "youtube.com",
            "www.youtube-nocookie.com",
            "m.youtube.com",
            "youtu.be",
            "www.youtu.be",
        ):
            code = (
                fields[0]
                if host.endswith("youtu.be")
                else (query.get("v") or [""])[0]
                if path == "/watch"
                else fields[1]
                if len(fields) == 2 and fields[0] in ("shorts", "embed", "live", "v")
                else ""
            )
            if not re.fullmatch(r"[\w-]{11}", code, flags=re.ASCII):
                continue
            platform = "YouTube"
            link = "https://www.youtube.com/watch?v=" + code
        elif host in (
            "v.douyin.com",
            "www.douyin.com",
            "douyin.com",
            "m.douyin.com",
            "www.iesdouyin.com",
            "iesdouyin.com",
        ):
            platform = "抖音"
            code = dy_id(link)
            if code:
                link = "https://www.douyin.com/video/" + code
            elif host == "v.douyin.com" and re.fullmatch(r"/[A-Za-z0-9_-]{3,64}", path):
                code = fields[-1]
            else:
                continue
        elif host in (
            "www.xiaohongshu.com",
            "xiaohongshu.com",
            "m.xiaohongshu.com",
            "www.xhslink.com",
            "xhslink.com",
            "xhslink.cn",
            "www.xhslink.cn",
            "rednote.com",
            "www.rednote.com",
        ):
            platform = "小红书"
            if "xhslink." in host:
                if not re.fullmatch(r"/(?:[a-zA-Z]/)?[a-zA-Z0-9_-]{4,80}", path):
                    continue
            elif not re.fullmatch(
                r"/(?:explore|discovery/item|user/profile/[A-Za-z0-9]+)/[a-f0-9]{16,32}", path, re.I
            ):
                continue
            code = fields[-1]
        else:
            continue
        if (platform, code) in seen:
            continue
        seen.add((platform, code))
        yield dict(site=platform, url=link, title=platform + " · " + code)
