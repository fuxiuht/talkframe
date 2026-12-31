"""Offline review renders; no upload or publishing."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .plan import check, read, save


def ffmpeg():
    choices = [os.getenv("TF_FFMPEG"), shutil.which("ffmpeg")]
    try:
        import imageio_ffmpeg

        choices.append(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        pass
    for f in choices:
        if (
            f
            and Path(f).is_file()
            and " ass " in subprocess.check_output([f, "-hide_banner", "-filters"], text=True)
        ):
            return f
    raise ValueError("需要含 libass 的 FFmpeg，可指定 TF_FFMPEG")


def probe(path):
    streams = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path.resolve())]
        )
    )["streams"]

    def get(kind):
        s = next((s for s in streams if s["codec_type"] == kind), None)
        check(s and "duration" in s, "需要有明确时长的音轨和画面")
        return s

    a, v = get("audio"), get("video")
    delta = abs(float(v["duration"]) - float(a["duration"]))
    offset = abs(float(v.get("start_time", 0)) - float(a.get("start_time", 0)))
    check(max(delta, offset) < 0.1, "音画时长差或起点差 ≥ 0.1 秒，先核对源文件")
    return {
        "width": v["width"],
        "height": v["height"],
        "seconds": float(v["duration"]),
        "drift": delta,
        "offset": offset,
        "fps": v["avg_frame_rate"],
        "video": v["codec_name"],
        "profile": v.get("profile"),
        "audio": a["codec_name"],
        "sample_rate": a["sample_rate"],
        "video_bps": v.get("bit_rate"),
        "audio_bps": a.get("bit_rate"),
    }


def captions(s, demo):
    font = os.getenv("TF_FONT", "PingFang SC" if sys.platform == "darwin" else "Noto Sans CJK SC")
    check(all(c.isprintable() and c != "," for c in font), "字体名异常")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Talk,{font},79,&H00FFFFFF,&H00FFFFFF,&H40180F06,&H60100803,-1,0,0,0,100,100,0,0,1,3,2,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = s["lines"]
    total = s["seconds"]

    def row(a, b, txt):
        return f"Dialogue: 0,0:00:{a:05.2f},0:00:{b:05.2f},Talk,,0,0,0,,{txt}\n"

    mark = "排版演示 · 无声" if demo else "AI 数字人"
    header += row(0, total, r"{\an7\pos(48,80)\fs39\1a&H32&}" + mark)
    if demo:
        title = s["title"]
        if len(title) > 9:
            title = title[:8] + r"\N" + title[8:]
        header += row(0, total, r"{\pos(540,785)\fs100\bord0\shad0}" + title)
        header += row(0, total, r"{\pos(540,565)\fs43\bord0\shad0\c&H4AA2D3&}T A L K F R A M E")
        header += row(0, total, r"{\pos(540,1060)\fs44\bord0\shad0}人 物 访 谈   /   试 读")
    weights = [len(x) + 2 for x in lines]
    times = s.get(
        "starts", [total * sum(weights[:i]) / sum(weights) for i in range(len(lines))]
    ) + [total]
    for x, a, b in zip(lines, times, times[1:]):
        text = ""
        while x:
            key = max((k for k in s.get("keywords", []) if x.startswith(k)), key=len, default="")
            text += r"{\c&H4AA2D3&\fs87}" + key + r"{\c&HFFFFFF&\fs79}" if key else x[0]
            x = x[len(key) or 1 :]
        header += row(a, b, r"{\pos(513,1510)}" + text)
    return header


def finish(job, source=None, demo=False):
    s = read(job)
    t = s["seconds"]
    ff = ffmpeg()
    if demo:
        inputs = [
            "-f",
            "lavfi",
            "-i",
            "color=0x0B3144:s=720x1280:r=30",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-t",
            str(t),
        ]
    else:
        source = source or job / "source.mp4"
        p = probe(source)
        check(abs(p["seconds"] - t) < 0.5, "片长和计划差异过大，请核对字幕和原片")
        inputs = ["-i", str(source.resolve())]
    out = job / ("demo" if demo else "review")
    out.mkdir()
    (out / "captions.ass").write_text(captions(s, demo), encoding="utf8")

    def run(*args):
        subprocess.run([ff, "-nostdin", "-n", "-v", "error", "-xerror", *args], cwd=out, check=True)

    vf = "fps=30,scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,ass=captions.ass"
    run(
        *inputs,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0" if demo else "0:a:0",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-af",
        "anull" if demo else "loudnorm=I=-14:TP=-1.5:LRA=7",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "video.mp4",
    )
    report = probe(out / "video.mp4")
    check(
        abs(report["seconds"] - t) < 0.6
        and (report["width"], report["height"], report["fps"]) == (1080, 1920, "30/1"),
        "输出规格异常",
    )
    run("-i", "video.mp4", "-f", "null", "-")
    run("-ss", "0.5", "-i", "video.mp4", "-frames:v", "1", "-q:v", "2", "cover.jpg")
    nums = sorted(set(range(0, t, 3)) | {x for x in (10, 13, 17) if x < t})
    select = "+".join(f"eq(n\\,{n * 30})" for n in nums)
    run(
        "-i",
        "video.mp4",
        "-vf",
        f"select={select},scale=270:480,tile=4x{(len(nums) + 3) // 4}:padding=3",
        "-frames:v",
        "1",
        "-q:v",
        "2",
        "check.jpg",
    )
    report.update(preview_seconds=nums, demo=demo, estimated_timing="starts" not in s)
    save(out / "report.json", report)
    print(out.resolve())


def local(job, runtime, video, audio, authorized):
    check(authorized, "请确认肖像及声音授权")
    read(job)
    rt = runtime.resolve()
    env = dict(os.environ, PYTHONPATH=str(rt / "python"), PYTHONNOUSERSITE="1", HF_HUB_OFFLINE="1")
    subprocess.run(
        [
            rt / "python3",
            "-B",
            Path(__file__).with_name("local_musetalk.py"),
            "--home",
            rt,
            "--video",
            video.resolve(),
            "--audio",
            audio.resolve(),
            "--output",
            job.resolve() / "source.mp4",
        ],
        env=env,
        check=True,
    )
