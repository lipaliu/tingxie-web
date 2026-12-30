"""Team transcription service. One replica; all sessions and jobs are temporary."""

import asyncio
import collections
import contextlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import analysis_api as ai
import studio
from fetch import MAX_BYTES, MAX_SEC, clean, extract

HERE = Path(__file__).resolve().parent
CODE = os.environ.get("TING_CODE", "").strip()
if len(CODE) < 12:
    raise RuntimeError("Set TING_CODE (12 or more characters) before starting")
ROOT = Path(tempfile.mkdtemp(prefix="desk-"))
EXPIRE = 12 * 3600
QUEUE_LIMIT = 24
SESSIONS = {}
JOBS = {}
ATTEMPTS = collections.defaultdict(collections.deque)
RUNNING = {}
WORK = asyncio.Queue()
UPLOAD_LOCK = asyncio.Semaphore(2)
COOKIE = "ting_session"
DEV = os.environ.get("DEV_HTTP") == "1" and not os.getenv("RAILWAY_PROJECT_ID")
WORKER_ENV = {
    k: v
    for k, v in os.environ.items()
    if k
    in {
        "PATH",
        "LANG",
        "ASR_DIR",
        "FFMPEG",
        "NODE",
        "CPU_THREADS",
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MAX_MB",
        "MAX_MINUTES",
        "HF_HUB_OFFLINE",
        "HF_HUB_DISABLE_TELEMETRY",
        "SSL_CERT_FILE",
        "LD_LIBRARY_PATH",
    }
}
ASR = Path(os.environ.get("ASR_DIR", HERE / "models")).resolve()
WORKER_ENV["ASR_DIR"] = str(ASR)
WORKER_ENV["PYTHONDONTWRITEBYTECODE"] = "1"
WORKER_ENV["TOKENIZERS_PARALLELISM"] = "false"


def reject(status, reason):
    raise HTTPException(status, reason)


def session(req):
    sid = req.cookies.get(COOKIE, "")
    if SESSIONS.get(sid, 0) <= time.time():
        reject(401, "请重新输入团队访问码。")
    return sid


def own(req, uid):
    sid = session(req)
    job = JOBS.get(uid)
    if not job or job["owner"] != sid:
        reject(404, "任务已删除或过期。")
    return job


async def body(req, limit):
    data = bytearray()
    async for b in req.stream():
        if len(data) + len(b) > limit:
            reject(413, "提交内容过长。")
        data.extend(b)
    try:
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise ValueError()
        return obj
    except (ValueError, RecursionError):
        reject(400, "请求格式不正确。")


def view(j, detail=False):
    d = {
        k: j[k]
        for k in (
            "id",
            "site",
            "title",
            "state",
            "progress",
            "status",
            "created",
            "duration",
            "playable",
            "lang",
            "error",
            "preferred",
        )
    }
    d["count"] = len(j["rows"])
    d["retryable"] = j["state"] == "failed" and bool(j.get("url"))
    d["media"] = bool(j.get("media"))
    d.update(
        indexed=j.get("indexed", False),
        frames=j.get("frames", 0),
        analysis=j.get("analysis", "off"),
    )
    if detail:
        d.update(
            caption=j.get("caption", ""),
            report=j.get("report"),
            stage_note=j.get("stage_note", ""),
            ai_error=j.get("ai_error", ""),
            message=j.get("message", ""),
        )
        d["rows"] = j["rows"]
    return d


def release(uid):
    p = RUNNING.get(uid)
    if p and p.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)


def delete(uid):
    j = JOBS.pop(uid, None)
    if not j:
        return
    studio.discard(uid)
    release(uid)
    if uid not in RUNNING:
        shutil.rmtree(ROOT / uid, ignore_errors=True)


async def cleanup():
    while True:
        now = time.time()
        for uid, j in list(JOBS.items()):
            if j["created"] + EXPIRE <= now or SESSIONS.get(j["owner"], 0) <= now:
                delete(uid)
        for sid, until in list(SESSIONS.items()):
            if until <= now:
                SESSIONS.pop(sid, None)
                studio.goodbye(sid)
        for addr, attempt in list(ATTEMPTS.items()):
            if not attempt or attempt[-1] < now - 300:
                ATTEMPTS.pop(addr, None)
        await asyncio.sleep(45)


async def run_job(j):
    uid = j["id"]
    folder = ROOT / uid
    j.update(state="running", status="正在准备", error="", progress=0.01)
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-Bu",
        str(HERE / "worker.py"),
        cwd=folder,
        env={**WORKER_ENV, "HOME": str(folder), "TMPDIR": str(folder)},
        start_new_session=True,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=128 * 1024,
    )
    RUNNING[uid] = proc
    if uid not in JOBS:
        release(uid)
        return
    proc.stdin.write(
        (
            json.dumps(
                {"url": j.get("url"), "lang": j["preferred"], "extension": j.get("extension", "")}
            )
            + "\n"
        ).encode()
    )
    await proc.stdin.drain()
    proc.stdin.close()
    complete = False
    async for line in proc.stdout:
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        for k in [
            "status",
            "progress",
            "title",
            "duration",
            "playable",
            "lang",
            "error",
            "caption",
            "author",
            "published",
            "engagement",
            "indexed",
            "frames",
            "message",
        ]:
            if k in payload:
                j[k] = payload[k]
        if payload.get("media") in ("source.mp4", "source.webm", "source.mkv", "source.mov"):
            j["media"] = payload["media"]
        if "row" in payload:
            j["rows"].append(payload["row"])
        if payload.get("complete"):
            complete = True
    if await proc.wait() == 0 and complete and (j["rows"] or j.get("frames")):
        j.update(state="done", progress=1, status="已完成")
        if j.get("auto") and uid in JOBS:
            if j.get("destination") == ai.public(j["owner"]):
                studio.launch(folder, WORKER_ENV, j)
            else:
                j.update(analysis="failed", ai_error="排队期间分析配置已变更，请手动生成报告。")


async def process():
    while True:
        uid = await WORK.get()
        j = JOBS.get(uid)
        try:
            if not j:
                continue
            if shutil.disk_usage(ROOT).free < (
                (MAX_SEC * 44000 + 30 * 1024**2) + (MAX_BYTES if j.get("url") else 0)
            ):
                j["error"] = "暂存空间不足，请删除已完成的任务后重试。"
                continue
            await asyncio.wait_for(run_job(j), timeout=max(5400, 2 * MAX_SEC))
        except asyncio.TimeoutError:
            j["error"] = "处理超时，请截短视频后重试。"
        except Exception as exc:
            print("job failure", type(exc).__name__, file=sys.stderr)
        finally:
            release(uid)
            proc = RUNNING.pop(uid, None)
            if proc:
                await proc.wait()
            if j and j["state"] != "done":
                j.update(
                    state="failed",
                    status="未完成",
                    error=j["error"] or "处理意外中断，请稍后重试。",
                    media="",
                    playable=False,
                    indexed=False,
                    frames=0,
                )
            if not j or uid not in JOBS or j["state"] == "failed":
                shutil.rmtree(ROOT / uid, ignore_errors=True)
            WORK.task_done()


@contextlib.asynccontextmanager
async def lifespan(app):
    tasks = [asyncio.create_task(f()) for f in (process, cleanup)]
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for uid in list(studio.ACTIVE):
        studio.discard(uid)
    ai.TEMP.clear()
    shutil.rmtree(ROOT, ignore_errors=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.middleware("http")
async def protection(req, handler):
    if req.method not in ("GET", "HEAD"):
        origin = req.headers.get("origin", "")
        if req.headers.get("x-ting") != "1" or (
            origin
            and origin
            not in (
                "https://" + req.headers["host"],
                "http://" + req.headers["host"] if DEV else "",
            )
        ):
            return JSONResponse({"detail": "无效的请求来源。"}, status_code=403)
    resp = await handler(req)
    page_policy = resp.headers.get("Content-Security-Policy")
    resp.headers.update(
        {
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        }
    )
    if page_policy:
        resp.headers["Content-Security-Policy"] = page_policy
    return resp


@app.get("/")
def home():
    return FileResponse(HERE / "static/index.html")


@app.get("/api/health")
def health():
    return (
        JSONResponse({"ready": True})
        if (ASR / "model.bin").is_file()
        else JSONResponse({"ready": False}, 503)
    )


@app.post("/api/login")
async def login(req: Request):
    d = await body(req, 512)
    ip = (req.headers.get("x-real-ip") or (req.client.host if req.client else "-"))[:80]
    now = time.time()
    for key, limit in [("all", 90), ("ip:" + ip, 10)]:
        reads = ATTEMPTS[key]
        while reads and reads[0] < now - 120:
            reads.popleft()
        if len(reads) >= limit:
            reject(429, "尝试过多，请两分钟后再试。")
    code = str(d.get("code", "")).strip()
    if not hmac.compare_digest(code.encode(), CODE.encode()):
        ATTEMPTS["all"].append(now)
        ATTEMPTS["ip:" + ip].append(now)
        reject(401, "访问码不正确，请检查后再试。")
    sid = secrets.token_urlsafe(32)
    SESSIONS[sid] = now + 86400
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        COOKIE, sid, secure=not DEV, httponly=True, samesite="strict", max_age=86400, path="/"
    )
    return resp


@app.post("/api/logout")
async def logout(req: Request):
    sid = session(req)
    SESSIONS.pop(sid, None)
    studio.goodbye(sid)
    for uid in list(JOBS):
        if JOBS[uid]["owner"] == sid:
            delete(uid)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@app.get("/api/jobs")
async def listing(req: Request):
    sid = session(req)
    return {
        "jobs": [view(j) for j in reversed(list(JOBS.values())) if j["owner"] == sid],
        "maxMB": MAX_BYTES // 1048576,
        "minutes": MAX_SEC // 60,
        "expires": EXPIRE // 3600,
        "provider": ai.public(sid),
    }


def create(sid, title, site, lang, url=None):
    if lang not in ("auto", "zh", "en", "ja", "ko", "fr", "es"):
        reject(400, "请选择识别语言。")
    uid = secrets.token_hex(16)
    job = dict(
        id=uid,
        created=time.time(),
        site=site,
        owner=sid,
        title=clean(title),
        state="queued",
        progress=0,
        status="等待中",
        error="",
        duration=0,
        playable=False,
        preferred=lang,
        lang="",
        rows=[],
        url=url,
    )
    (ROOT / uid).mkdir(mode=0o700)
    JOBS[uid] = job
    return job


def capacity(n):
    if (
        len(JOBS) + n > 100
        or sum(j["state"] in ("queued", "running", "uploading") for j in JOBS.values()) + n
        > QUEUE_LIMIT
    ):
        reject(429, "队列已满，请稍后再试。")
    if shutil.disk_usage(ROOT).free < (MAX_BYTES + (MAX_SEC * 44000 + 30 * 1024**2)):
        reject(507, "暂存空间不足，请删除已完成的任务后重试。")


@app.post("/api/links")
async def submit(req: Request):
    sid = session(req)
    data = await body(req, 32768)
    links = list(extract(str(data.get("text", ""))))
    if not links:
        reject(400, "请粘贴抖音、小红书或 YouTube 单条视频的完整链接。")
    if len(links) > 15:
        reject(400, "每次最多提交 15 条链接。")
    existing = {j["url"]: j for j in JOBS.values() if j["owner"] == sid and j["state"] != "failed"}
    capacity(sum(1 for v in links if v["url"] not in existing))
    ids = []
    auto = data.get("analyze") is True and bool(ai.provider(sid)[1])
    for link in links:
        j = existing.get(link["url"])
        if not j:
            j = create(sid, link["title"], link["site"], data.get("lang", "auto"), link["url"])
            j["destination"] = ai.public(sid)
            j["auto"] = auto
            WORK.put_nowait(j["id"])
        elif auto and not j.get("report"):
            j["destination"] = ai.public(sid)
            j["auto"] = True
            if j["state"] == "done":
                studio.launch(ROOT / j["id"], WORKER_ENV, j)
        ids.append(j["id"])
    return {"ids": ids}


@app.post("/api/upload")
async def upload(req: Request, name: str = "录音", lang: str = "auto", analyze: bool = False):
    sid = session(req)
    async with UPLOAD_LOCK:
        capacity(1)
        if (
            not re.fullmatch(r"\d{1,12}", req.headers.get("content-length", "0"))
            or int(req.headers.get("content-length", "0")) > MAX_BYTES
        ):
            reject(413, "文件超过上传上限。")
        j = create(sid, Path(name[:250]).stem, "本地文件", lang)
        j.update(
            state="uploading",
            status="上传中",
            extension=Path(name).suffix.lower(),
            destination=ai.public(sid),
            auto=analyze and bool(ai.provider(sid)[1]),
        )
        uid = j["id"]
        try:
            with (ROOT / uid / "input").open("wb") as f:
                async for chunk in req.stream():
                    if f.tell() + len(chunk) > MAX_BYTES:
                        reject(413, "文件超过上传上限。")
                    f.write(chunk)
                if not f.tell():
                    reject(400, "文件为空。")
        except BaseException:
            delete(uid)
            raise
        j.update(state="queued", status="等待中")
        WORK.put_nowait(uid)
        return {"ids": [uid]}


@app.get("/api/jobs/{uid}")
async def detail(req: Request, uid: str):
    return view(own(req, uid), True)


@app.post("/api/jobs/{uid}/retry")
async def retry(req: Request, uid: str):
    job = own(req, uid)
    if job["state"] != "failed" or not job.get("url"):
        reject(409, "仅支持重试未完成的链接。")
    # Do not let simultaneous retries duplicate the download.
    for other in JOBS.values():
        if (
            other["owner"] == job["owner"]
            and other.get("url") == job["url"]
            and other["state"] != "failed"
        ):
            return {"ids": [other["id"]]}
    capacity(1)
    new_job = create(job["owner"], job["title"], job["site"], job["preferred"], job["url"])
    new_job["destination"] = job.get("destination")
    new_job["auto"] = job.get("auto", False)
    WORK.put_nowait(new_job["id"])
    delete(uid)
    return {"ids": [new_job["id"]]}


@app.delete("/api/jobs/{uid}")
async def discard(req: Request, uid: str):
    own(req, uid)
    delete(uid)
    return {"ok": True}


def clock(s, sub=False):
    n = int(s * 1000 + 0.5)
    t = f"{n // 3600000:02}:{n // 60000 % 60:02}:{n // 1000 % 60:02}"
    return t + f",{n % 1000:03}" if sub else t


@app.get("/api/jobs/{uid}/{kind}")
async def export(req: Request, uid: str, kind: str):
    from urllib.parse import quote

    job = own(req, uid)
    name = job["title"]
    if kind in ("video", "audio"):
        filename = job.get("media") if kind == "video" else "audio.m4a" if job["playable"] else None
        if not filename or not (ROOT / uid / filename).is_file():
            reject(404, "文件暂不可用。")
        return FileResponse(
            ROOT / uid / filename,
            filename=name + Path(filename).suffix,
            content_disposition_type="inline" if kind == "audio" else "attachment",
        )
    if job["state"] != "done" or kind not in ("txt", "srt"):
        reject(404, "结果暂不可用。")
    rows = job["rows"]
    if kind == "srt":
        text = "\n".join(
            f"{i}\n{clock(r['start'], True)} --> {clock(r['end'], True)}\n{r['text']}\n"
            for i, r in enumerate(rows, 1)
        )
    else:
        text = name + "\n\n" + "\n\n".join(f"[{clock(r['start'])}] {r['text']}" for r in rows)
    return Response(
        text.encode("utf-8-sig"),
        media_type="text/plain",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name + "." + kind)},
    )


studio.install(app, ROOT, WORKER_ENV, session, own, body, reject)
