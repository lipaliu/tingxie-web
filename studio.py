"""Authenticated review, timed annotations and asynchronous analysis."""

import asyncio
import contextlib
import json
import re
import secrets
import struct
import sys
from pathlib import Path
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import FileResponse, Response

import analysis_api as ai
import reading
from fetch import FFMPEG

HERE = Path(__file__).resolve().parent
DECODERS = asyncio.Semaphore(2)
REMOTE = asyncio.Semaphore(2)
ACTIVE = {}


def discard(uid):
    task = ACTIVE.pop(uid, None)
    if task:
        task.cancel()


def goodbye(sid):
    ai.TEMP.pop(sid, None)
    ai.USAGE.pop("personal:" + sid, None)


def metrics(folder):
    return json.loads((folder / "metrics.json").read_bytes())


def times(folder):
    return json.loads((folder / "frames.json").read_bytes())["times"]


async def sub(folder, env, cmd, limit):
    async with DECODERS:
        p = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=folder,
            env={**env, "HOME": str(folder), "TMPDIR": str(folder)},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            data, _ = await asyncio.wait_for(p.communicate(), limit)
            if p.returncode:
                raise ai.Issue("无法读取指定画面或声音，请换一个位置。")
            return data
        finally:
            if p.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    p.kill()
                await p.wait()


async def images(folder, env, j, indices, size):
    if not indices:
        return []
    raw = await sub(
        folder,
        env,
        [
            sys.executable,
            "-B",
            str(HERE / "scope.py"),
            j["media"],
            ",".join(map(str, indices)),
            str(size),
        ],
        65,
    )
    pos = 0
    out = []
    for n in indices:
        length = struct.unpack_from("!I", raw, pos)[0]
        pos += 4
        out.append(raw[pos : pos + length])
        pos += length
    if pos != len(raw) or any(not b.startswith(b"\xff\xd8") for b in out):
        raise ai.Issue("无法核对原画面。")
    return out


async def material(folder, env, j, config, n=None):
    meta = metrics(folder)
    pics = []
    audio = []
    pic = meta["picture"]
    at = None
    if pic:
        ts = await asyncio.to_thread(times, folder)
        if n is not None:
            at = ts[n]
        if config[3]:
            indices = (
                ai.frame_choices(pic)
                if n is None
                else list(range(max(0, n - 1), min(len(ts), n + 2)))
            )
            jpgs = await images(folder, env, j, indices, 960 if n is not None else 512)
            pics = [(i, ts[i], data) for i, data in zip(indices, jpgs)]
    if meta["sound"] and config[4]:
        secs = j["duration"]
        starts = (
            [max(0, at - 3)]
            if n is not None
            else [0] + ([secs * 0.48, max(0, secs - 9)] if secs > 26 else [])
        )
        for start in starts:
            data = await sub(
                folder,
                env,
                [
                    FFMPEG,
                    "-hide_banner",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-ss",
                    str(start),
                    "-i",
                    "audio.m4a",
                    "-t",
                    "7" if n is not None else "9",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    "-f",
                    "wav",
                    "pipe:1",
                ],
                20,
            )
            if len(data) > 1600:
                pcm = data.find(b"data")
                if pcm >= 0:
                    wav = bytearray(data)
                    struct.pack_into("<I", wav, 4, len(data) - 8)
                    struct.pack_into("<I", wav, pcm + 4, len(data) - pcm - 8)
                    audio.append((start, bytes(wav)))
    return ai.context(j, meta, at), pics, audio


def launch(folder, env, j):
    if j["id"] in ACTIVE:
        return
    sid = j["owner"]
    if not ai.provider(sid)[1]:
        j["analysis"] = "off"
        return
    cfg = ai.provider(sid)
    j.update(analysis="running", ai_error="", stage_note="通读全片，核对章节与观点")

    def check():
        if ai.provider(sid) != cfg:
            raise ai.Issue("分析配置已经变更，请重新提交分析。")
        ai.budget(sid)

    async def run():
        try:
            async with REMOTE:
                inputs = await material(folder, env, j, cfg)
                if ai.provider(sid) != cfg:
                    raise ai.Issue("分析配置已经变更，请重新提交分析。")
                ai.budget(sid)
                report = await asyncio.to_thread(ai.generate, cfg, *inputs)
                try:
                    await reading.polish(j, report, cfg, check)
                except ai.Issue as e:
                    j["ai_error"] = "已保留核心分析和原文。口播校订中断，" + str(e)
                report.update(model=cfg[2], samples=len(inputs[1]), audioClips=len(inputs[2]))
                j.update(report=report, analysis="done")
        except ai.Issue as e:
            j.update(analysis="failed", ai_error=str(e))
        except Exception:
            j.update(analysis="failed", ai_error="分析中断，已保留逐字稿和画面，请稍后重试。")
        finally:
            j["stage_note"] = ""
            ACTIVE.pop(j["id"], None)

    ACTIVE[j["id"]] = asyncio.create_task(run())


def install(app, root, env, session, own, body, reject):
    def checked(req, uid, frame=None):
        j = own(req, uid)
        if not j.get("indexed") or j["state"] == "failed":
            reject(409, "正在准备音画索引。")
        if frame is not None and (type(frame) is not int or not 0 <= frame < j.get("frames", 0)):
            reject(404, "没有这一帧。")
        return j

    @app.post("/api/lab/key")
    async def connect(req: Request):
        sid = session(req)
        raw = await body(req, 1024)
        if raw.get("clear") is True:
            ai.TEMP.pop(sid, None)
        else:
            key = str(raw.get("key", "")).strip()
            model = str(raw.get("model") or ai.DEFAULT_MODEL).strip()
            if not re.fullmatch(r"[a-zA-Z0-9_.-]{16,256}", key) or not re.fullmatch(
                r"gemini-[a-zA-Z0-9_.-]{1,80}", model
            ):
                reject(400, "请检查 Gemini 密钥和模型名称。")
            ai.TEMP[sid] = (key, model)
        return ai.public(sid)

    @app.get("/api/lab/{uid}")
    async def overview(req: Request, uid: str):
        j = checked(req, uid)
        folder = root / uid
        return {
            **metrics(folder),
            "levels": json.loads((folder / "levels.json").read_bytes())
            if (folder / "levels.json").is_file()
            else [],
            "notes": j.get("notes", []),
        }

    @app.get("/api/lab/{uid}/frames")
    async def index(req: Request, uid: str):
        checked(req, uid, 0)
        return FileResponse(root / uid / "frames.json", media_type="application/json")

    @app.get("/api/lab/{uid}/play")
    async def play(req: Request, uid: str):
        j = checked(req, uid, 0)
        return FileResponse(
            root / uid / j["media"],
            media_type={
                ".mp4": "video/mp4",
                ".mov": "video/quicktime",
                ".webm": "video/webm",
                ".mkv": "video/x-matroska",
            }.get(Path(j["media"]).suffix, "video/mp4"),
        )

    @app.get("/api/lab/{uid}/still/{n}")
    async def still(req: Request, uid: str, n: int):
        j = checked(req, uid, n)
        try:
            raw = await images(root / uid, env, j, [n], 1440)
        except (ai.Issue, asyncio.TimeoutError, OSError):
            reject(422, "此处画面暂时无法读取。")
        return Response(raw[0], media_type="image/jpeg")

    @app.post("/api/lab/{uid}/notes")
    async def save(req: Request, uid: str):
        d = await body(req, 16000)
        frame = d.get("frame")
        if type(frame) is not int:
            reject(400, "请选择一帧。")
        j = checked(req, uid, frame)
        notes = j.setdefault("notes", [])
        text = str(d.get("text", "")).strip()
        kind = d.get("kind", "画面")
        if not 0 < len(text) <= 3200 or kind not in (
            "画面",
            "镜头",
            "转场",
            "声音",
            "文案",
            "AI 观察",
        ):
            reject(400, "请填写批注，最多 3200 字。")
        ts = await asyncio.to_thread(times, root / uid)
        entry = dict(frame=frame, time=ts[frame], kind=kind, text=text)
        if d.get("id"):
            note = next((x for x in notes if x["id"] == d["id"]), None)
            if not note:
                reject(404, "批注已删除。")
            note.update(entry)
        else:
            if len(notes) >= 500:
                reject(409, "每条视频最多 500 条批注。")
            notes.append(dict(id=secrets.token_hex(8), **entry))
        notes.sort(key=lambda x: x["frame"])
        return {"notes": notes}

    @app.delete("/api/lab/{uid}/notes/{nid}")
    async def remove(req: Request, uid: str, nid: str):
        j = checked(req, uid)
        j["notes"] = [x for x in j.get("notes", []) if x["id"] != nid]
        return {"notes": j["notes"]}

    @app.post("/api/lab/{uid}/generate")
    async def generate(req: Request, uid: str):
        j = checked(req, uid)
        if j["state"] != "done":
            reject(409, "请等转写结束。")
        if not ai.provider(j["owner"])[1]:
            reject(409, "请先连接分析 API。")
        launch(root / uid, env, j)
        return {"analysis": j["analysis"]}

    @app.post("/api/lab/{uid}/study/{n}")
    async def study(req: Request, uid: str, n: int):
        j = checked(req, uid, n)
        sid = j["owner"]
        cfg = ai.provider(sid)
        if not cfg[1] or not cfg[3]:
            reject(409, "请先配置支持图像的 API。")
        if j.get("studying"):
            reject(409, "上一帧仍在分析。")
        j["studying"] = True
        try:
            async with REMOTE:
                inputs = await material(root / uid, env, j, cfg, n)
                own(req, uid)
                if ai.provider(sid) != cfg:
                    raise ai.Issue("分析配置已经变更，请重新提交分析。")
                ai.budget(sid)
                return await asyncio.to_thread(ai.generate, cfg, *inputs, True)
        except ai.Issue as exc:
            reject(422, str(exc))
        except Exception:
            reject(422, "暂时无法分析该帧，请稍后重试。")
        finally:
            j["studying"] = False

    @app.get("/api/lab/{uid}/reading")
    async def read(req: Request, uid: str, download: bool = False):
        j = checked(req, uid)
        if j["state"] != "done":
            reject(409, "请等待转写完成。")
        body = await asyncio.to_thread(reading.render, j)
        headers = {"Content-Security-Policy": reading.POLICY}
        if download:
            name = reading.title_for(j).translate(str.maketrans({"/": "／", "\\": "／", ":": "："}))
            headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(
                name + "-阅读版.html", safe=""
            )
        return Response(body, media_type="text/html", headers=headers)

    @app.get("/api/lab/{uid}/export/{fmt}")
    async def export(req: Request, uid: str, fmt: str):
        import report

        j = checked(req, uid)
        if fmt not in ("html", "md", "json"):
            reject(404, "不支持该格式。")
        folder = root / uid
        meta = metrics(folder)
        frames = {}
        ts = None
        if fmt in {"html", "json"} and meta["picture"]:
            ts = await asyncio.to_thread(times, folder)
        if fmt == "html" and ts:
            indices = sorted(
                set(
                    ai.frame_choices(meta["picture"])[:12]
                    + [x["frame"] for x in j.get("notes", [])[:12]]
                )
            )
            try:
                shots = await images(folder, env, j, indices, 432)
                frames = {n: (ts[n], data) for n, data in zip(indices, shots)}
            except (ai.Issue, OSError, asyncio.TimeoutError):
                pass
        data = await asyncio.to_thread(report.render, j, meta, frames, fmt, ts)
        return Response(
            data,
            media_type={"html": "text/html", "md": "text/markdown", "json": "application/json"}[
                fmt
            ],
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(j["title"] + " · 视频拆解." + fmt)
            },
        )
