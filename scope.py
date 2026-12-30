"""Decode a clip in presentation order. This process has no provider credentials."""

import io
import json
import math
import sys
import time
import wave
from array import array
from pathlib import Path

import av
import numpy as np
from PIL import Image

FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav,aac,flac,ogg,amr,aiff"


def opened(path):
    return av.open(
        str(path),
        options={"protocol_whitelist": "file", "format_whitelist": FORMATS, "threads": "2"},
    )


def track(c):
    for v in c.streams.video:
        if getattr(v.disposition, "attached_pic", 0) & v.disposition:
            continue
        if (
            v.codec_context.width * v.codec_context.height > 9000000
            or v.codec_context.width * v.codec_context.height < 1
        ):
            raise ValueError("画面尺寸超过逐帧分析上限。")
        v.codec_context.thread_count = 2
        return v


def db(x):
    return round(20 * math.log10(max(float(x), 0.00001)), 1)


def sound(path):
    levels = []
    peak = 0
    power = 0
    count = 0
    with wave.open(str(path), "rb") as wav:
        rate = wav.getframerate()
        while b := wav.readframes(rate * 30):
            x = np.frombuffer(b, dtype="<i2").astype("float32") / 32768
            count += len(x)
            peak = max(peak, np.abs(x).max())
            x *= x
            power += float(x.sum())
            span = rate // 10
            padded = np.pad(x, (0, (-len(x)) % span))
            levels.extend(db(z) for z in np.sqrt(padded.reshape(-1, span).mean(axis=1)))
    rms = db(math.sqrt(power / max(1, count)))
    gate = max(-55, min(-35, rms - 17))
    quiet = []
    start = None
    for i, d in enumerate([*levels, 0]):
        if d < gate and start is None:
            start = i
        if d >= gate and start is not None:
            if i - start >= 5:
                quiet.append([start / 10, min(i / 10, count / rate)])
            start = None
    block = max(1, math.ceil(len(levels) / 1200))
    return dict(
        peak=db(peak),
        rms=rms,
        gate=gate,
        quiet=quiet,
        step=block / 10,
        wave=[max(levels[i : i + block]) for i in range(0, len(levels), block)],
        levels=levels,
    )


def tiny(f):
    # A luma plane view avoids a full resolution colorspace conversion per frame.
    if f.format.name in ("yuv420p", "yuvj420p", "yuv422p", "yuv444p", "nv12", "gray"):
        p = f.planes[0]
        if p.line_size > 0:
            a = np.ndarray((f.height, p.line_size), np.uint8, buffer=p)[:, : f.width]
            return a[:: max(1, f.height // 48), :: max(1, f.width // 72)][:48, :72].astype(np.int16)
    return f.reformat(width=72, height=48, format="gray").to_ndarray().astype(np.int16)


def cuts(scores, light, times):
    changes = []
    for n in range(1, len(scores)):
        if scores[n] < 10:
            continue
        near = scores[max(n - 5, 0) : n] + scores[n + 1 : n + 6]
        baseline = sum(near) / max(1, len(near))
        if scores[n] < max(11, baseline * 2.2 + 3) or scores[n] < max(
            scores[max(1, n - 2) : n + 3]
        ):
            continue
        if changes and times[n] - changes[-1]["time"] < 0.16:
            continue
        changes.append(dict(frame=n, time=times[n], kind="疑似硬切", score=scores[n]))
    for n in range(7, len(scores) - 1, 3):
        span = light[n - 7 : n + 1]
        if min(span) > 13 or abs(span[-1] - span[0]) < 21:
            continue
        if max(scores[n - 6 : n + 1]) > 12:
            continue
        if abs(span[-1] - span[0]) < sum(abs(a - b) for a, b in zip(span, span[1:])) * 0.86:
            continue
        changes.append(
            dict(
                frame=n,
                time=times[n],
                kind="疑似淡入" if span[-1] > span[0] else "疑似淡出",
                score=scores[n],
            )
        )
    result = []
    for a in sorted(changes, key=lambda c: c["frame"]):
        if result and a["time"] - result[-1]["time"] < 0.20:
            if a["score"] > result[-1]["score"]:
                result[-1] = a
        else:
            result.append(a)
    return result


def scan(path, duration, emit, limit):
    with opened(path) as c:
        v = track(c)
        if v is None:
            return None
        pts = array("q")
        previous = None
        light = []
        scores = []
        times = []
        tick = 0
        tb = float(v.time_base)
        rotation = 0
        for f in c.decode(v):
            if f.pts is None or (pts and f.pts <= pts[-1]):
                raise ValueError("时间戳缺失或重复，无法可靠地逐帧定位。")
            if not pts:
                rotation = int(getattr(f, "rotation", 0) or 0)
                origin = f.pts
            t = round((f.pts - origin) * tb, 6)
            if len(pts) >= 850000 or t > limit + 1:
                raise ValueError("超过逐帧索引上限，请分段上传。")
            a = tiny(f)
            light.append(round(float(a.mean()) / 2.55))
            score = (
                round(float(np.abs(a - previous).mean()) / 2.55, 1)
                if previous is not None and previous.shape == a.shape
                else 0
            )
            scores.append(score)
            previous = a
            pts.append(f.pts)
            times.append(t)
            if time.monotonic() - tick > 1:
                tick = time.monotonic()
                emit(
                    status=f"建立画面索引 · {len(pts):,} 帧",
                    progress=0.225 + 0.06 * min(1, t / max(duration, 1)),
                )
        if not pts:
            return None
        np.save("pts.npy", np.asarray(pts))
        fps = float(v.average_rate or 0) or (len(pts) / max(duration, 0.01))
        info = dict(
            width=v.codec_context.width,
            height=v.codec_context.height,
            rotation=rotation,
            frames=len(pts),
            fps=round(fps, 3),
            last=times[-1],
            changes=cuts(scores, light, times),
        )
        Path("frames.json").write_text(
            json.dumps(dict(times=times, scores=scores, light=light), separators=(",", ":"))
        )
        return info


def inspect(src, duration, emit, limit):
    audio = sound("audio.wav") if Path("audio.wav").is_file() else None
    if audio:
        Path("levels.json").write_text(json.dumps(audio.pop("levels")))
    err = ""
    try:
        video = scan(src, duration, emit, limit)
    except Exception as e:
        video = None
        err = (
            str(e)
            if type(e) is ValueError and str(e)[:1] in "时画超"
            else "此文件无法建立精确画面索引，仍可查看语音内容。"
        )
    obj = {"sound": audio, "picture": video, "issue": err}
    Path("metrics.json").write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    return obj


def jpeg(frame, width):
    # Honor the source display matrix on rotated phone recordings.
    dim = frame.width, frame.height
    factor = min(1, width / max(dim))
    f = frame.reformat(
        width=max(1, int(dim[0] * factor)), height=max(1, int(dim[1] * factor)), format="rgb24"
    )
    image = Image.fromarray(f.to_ndarray())
    rotation = int(getattr(frame, "rotation", 0) or 0)
    if rotation:
        image = image.rotate(rotation, expand=True)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=87)
    return out.getvalue()


def stills(path, numbers, width):
    pts = np.load("pts.npy", allow_pickle=False, mmap_mode="r")
    with opened(path) as c:
        v = track(c)
        for n in numbers:
            if not 0 <= n < len(pts):
                raise IndexError()
            target = int(pts[n])
            for start in dict.fromkeys([target, int(pts[max(0, n - 150)])]):
                c.seek(start, stream=v, any_frame=False, backward=True)
                for f in c.decode(v):
                    if f.pts is None or f.pts < target:
                        continue
                    if f.pts == target:
                        yield jpeg(f, width)
                    break
                else:
                    continue
                if f.pts == target:
                    break
            else:
                raise ValueError("无法精确定位此帧")


if __name__ == "__main__":
    import struct

    for data in stills(sys.argv[1], [int(x) for x in sys.argv[2].split(",")], int(sys.argv[3])):
        sys.stdout.buffer.write(struct.pack("!I", len(data)) + data)
