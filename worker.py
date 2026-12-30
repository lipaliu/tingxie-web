"""One disposable CPU job. Never inherit the web process's secrets."""

import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

from fetch import FFMPEG, MAX_BYTES, MAX_SEC, download, extract

ROOT = Path.cwd()


def emit(**values):
    print(json.dumps(values, ensure_ascii=False), flush=True)


def convert(src):
    # No playlists, URL protocols or reference-based formats. Only process one audio track.
    cmd = [
        FFMPEG,
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav,aac,flac,ogg,amr,aiff",
        "-i",
        str(src),
    ]
    for name, opts in [
        (
            "audio.m4a",
            ["-ac", "1", "-ar", "44100", "-c:a", "aac", "-b:a", "80k", "-movflags", "+faststart"],
        ),
        ("audio.wav", ["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"]),
    ]:
        cmd += ["-t", str(MAX_SEC + 1), "-map", "0:a:0", "-vn", "-map_metadata", "-1", *opts, name]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=600,
    )
    if proc.returncode or not Path("audio.wav").exists():
        raise ValueError("没有找到可用音轨，请换一段带人声的音视频。")
    with wave.open("audio.wav", "rb") as f:
        duration = f.getnframes() / f.getframerate()
        if duration > MAX_SEC + 0.25:
            raise ValueError(f"单条时长不能超过 {MAX_SEC // 60} 分钟。")
        if duration < 0.2:
            raise ValueError("音频太短，无法识别。")
        return duration


def recognize(duration, lang):
    import numpy as np
    from faster_whisper import WhisperModel
    from opencc import OpenCC

    converter = OpenCC("t2s")
    model = WhisperModel(
        os.environ["ASR_DIR"],
        device="cpu",
        compute_type="int8",
        cpu_threads=int(os.getenv("CPU_THREADS", "2")),
        num_workers=1,
        local_files_only=True,
    )
    last_end = 0
    count = 0
    language = None if lang == "auto" else lang
    with wave.open("audio.wav", "rb") as src:
        while src.tell() < src.getnframes():
            start = src.tell() / 16000
            audio = (
                np.frombuffer(src.readframes(16000 * 90), dtype="<i2").astype(np.float32) / 32768
            )
            if len(audio) < 3200 or np.max(np.abs(audio)) < 0.002:
                continue
            segments, info = model.transcribe(
                audio,
                language=language,
                beam_size=2,
                condition_on_previous_text=False,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 230},
                repetition_penalty=1.08,
                no_repeat_ngram_size=5,
            )
            for seg in segments:
                text = seg.text.strip()
                if not text:
                    continue
                if info.language == "zh":
                    text = converter.convert(text)
                a = round(max(last_end, start + seg.start), 3)
                b = round(min(duration, start + seg.end), 3)
                if b <= a:
                    continue
                count += 1
                emit(
                    row={"start": a, "end": b, "text": text},
                    progress=round(0.32 + 0.67 * b / duration, 4),
                    lang=info.language,
                    status="正在转写",
                )
                last_end = b
            if not language and info.language_probability > 0.62:
                language = info.language
    if not count:
        raise ValueError("未识别出清晰人声，请检查音轨或选择对应语言。")


def main(job):
    src = ROOT / "input"
    if job.get("url"):
        matches = list(extract(job["url"]))
        if len(matches) != 1 or matches[0]["url"] != job["url"]:
            raise ValueError("链接格式无效，请重新复制。")
        src, title = download(job["url"], ROOT, emit)
        emit(title=title, media=src.name)
    if src.stat().st_size > MAX_BYTES:
        raise ValueError("文件超过大小限制。")
    emit(status="提取音频", progress=0.21)
    duration = convert(src)
    if src.name == "input":
        src.unlink(missing_ok=True)
    emit(duration=duration, status="准备识别", progress=0.29, playable=True)
    recognize(duration, job["lang"])
    Path("audio.wav").unlink(missing_ok=True)
    emit(complete=True, status="已完成", progress=1)


if __name__ == "__main__":
    try:
        main(json.loads(sys.stdin.readline()))
    except ValueError as e:
        # Only explicitly written Chinese messages can reach visitors.
        msg = str(e)[:130]
        if not re.match(r"^(?:[\u4e00-\u9fff]|YouTube)", msg) or "://" in msg:
            msg = "视频无法解析，请更换分享链接或上传本地文件。"
        emit(error=msg)
        sys.exit(1)
    except Exception as e:
        print("Failed stage:", type(e).__name__, file=sys.stderr)
        emit(error="处理未完成。请重试，或使用已有的本地音视频文件。")
        sys.exit(1)
