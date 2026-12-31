"""Local Apple Silicon MuseTalk 1.5 driver, for authorized single-person footage."""

import argparse
import shutil
import subprocess as sp
import tempfile
import time
from pathlib import Path

import cv2
import mlx.core as mx
import numpy as np
from musetalk_mlx.pipeline_mlx import MuseTalkPipeline
from musetalk_mlx.whisper.audio2feature import get_whisper_chunk
from musetalk_mlx.whisper.log_mel import log_mel_spectrogram
from scipy.ndimage import gaussian_filter1d

FPS = 25
mx.set_cache_limit(64 * 1024**2)
mx.set_memory_limit(3200 * 1024**2)
cv2.setNumThreads(2)


def tracks(path):
    pts = np.array(
        [
            list(map(float, line.split())) if line != "nan" else [np.nan] * 10
            for line in path.read_text().splitlines()
        ]
    )
    if len(pts) < 5:
        raise ValueError("需要更长的片段")
    valid = np.isfinite(pts[:, 0])
    if valid.mean() < 0.98 or max(np.diff(np.r_[-1, np.where(valid)[0], len(valid)])) > 4:
        raise ValueError("人脸太小、遮挡、多人或转头幅度过大，请更换底片")
    for col in pts.T:
        col[~valid] = np.interp(np.where(~valid)[0], np.where(valid)[0], col[valid])
    pts = gaussian_filter1d(pts, 1.15, axis=0)
    _l, t, _r, b, x1, x2, chin, mx_, my_, _ = pts.T
    w = gaussian_filter1d(x2 - x1, 3)
    centerX = (x1 + x2) / 2
    bridge = (t + b) / 2 + w * 0.135
    height = gaussian_filter1d((chin - bridge) * 2.09, 2)
    if w.min() < 78:
        raise ValueError("人脸太小，建议先裁至半身构图")
    return np.stack(
        (centerX - w * 0.52, bridge - height * 0.487, w * 1.04, height, mx_, my_), axis=1
    )


def predict(pipe, crops, audio):
    ref = (
        mx.array(np.stack(crops)[:, :, :, ::-1].copy()).astype(pipe._dtype).transpose(0, 3, 1, 2)
        / 127.5
        - 1
    )
    mask = mx.where(mx.arange(256)[None, None, :, None] >= 128, mx.array(-1, dtype=ref.dtype), ref)
    z = pipe.vae.encode(mx.concatenate([mask, ref], axis=0)).mean * pipe.scaling_factor
    parts = mx.split(z, 2, axis=0)
    latent = mx.concatenate(parts, axis=1).astype(pipe._dtype)
    mx.eval(latent)
    return pipe.generate_faces(latent, audio.astype(pipe._dtype))


def extract(frame, coords):
    x, y, w, h, _, _ = coords
    return cv2.warpAffine(
        frame,
        np.float32([[w / 256, 0, x], [0, h / 256, y]]),
        (256, 256),
        flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )


def paste(frame, gen, crop, coords):
    x, y, w, h, m, n = coords
    L, T, R, B = (
        max(0, int(x)),
        max(0, int(y)),
        min(frame.shape[1], int(x + w + 1)),
        min(frame.shape[0], int(y + h + 1)),
    )
    a, b = (m - x) * 256 / w, (n - y) * 256 / h
    Y, X = np.mgrid[0:256, 0:256].astype("float32")
    dist = np.sqrt(((X - a) / 93) ** 2 + ((Y - b) / 56) ** 2)
    alpha = np.clip((1 - dist) / 0.42, 0, 1)
    alpha = alpha * alpha * (3 - 2 * alpha)
    area = (dist > 0.75) & (dist < 1.02)
    orig = crop.astype("float32")
    gen = gen.astype("float32")
    gen += np.clip((orig - gen)[area].mean(axis=0), -18, 18)
    gen += 0.32 * (gen - cv2.GaussianBlur(gen, (0, 0), 1.8))
    delta = (gen - orig) * alpha[..., None]
    d = cv2.warpAffine(
        delta,
        np.float32([[w / 256, 0, x - L], [0, h / 256, y - T]]),
        (R - L, B - T),
        flags=cv2.INTER_CUBIC,
    )
    frame[T:B, L:R] = np.clip(frame[T:B, L:R] + d + 0.5, 0, 255).astype("uint8")
    return frame


def run(a):
    start = time.time()
    sound = sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(a.audio),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    wav = np.frombuffer(sound, "<f4")
    N = round(len(wav) * FPS / 16000)
    if N < 5 or N > 1500:
        raise ValueError("本地版本支持 0.2–60 秒，请先分段")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clip = tmp / "source.mp4"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                str(a.start),
                "-i",
                str(a.video),
                "-vf",
                "fps=25,scale=720:1280:force_original_aspect_ratio=increase:flags=lanczos,crop=720:1280,setsar=1",
                "-an",
                "-frames:v",
                str(N),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                str(clip),
            ],
            check=True,
        )
        track = tmp / "source.tsv"
        with track.open("w") as out:
            sp.run([str(a.home / "track"), str(clip)], stdout=out, check=True)
        points = tracks(track)
        if len(points) < N:
            raise ValueError(f"底片长度不足，需 {N / FPS:.2f} 秒")
        print("Tracking", len(points), "frames", flush=True)
        pipe = MuseTalkPipeline.from_pretrained_mlx(a.home / "weights")
        mx.clear_cache()
        print("model MB", mx.get_active_memory() / 1e6, flush=True)
        sig = mx.array(np.pad(wav, (0, max(0, N * 640 - len(wav))))[: N * 640])
        features = mx.concatenate(
            [
                pipe.whisper_encoder(log_mel_spectrogram(sig[i : i + 480000]).astype(pipe._dtype))
                for i in range(0, N * 640, 480000)
            ],
            axis=1,
        )
        audio = get_whisper_chunk(features, N * 640 + 1, fps=25)
        mx.eval(audio)
        v = cv2.VideoCapture(str(clip))
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-f",
            "rawvideo",
            "-s",
            "720x1280",
            "-pix_fmt",
            "bgr24",
            "-r",
            "25",
            "-i",
            "-",
            "-i",
            str(a.audio),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-b:a",
            "192k",
            "-metadata",
            "comment=AI lip-sync / MuseTalk 1.5",
            "-movflags",
            "+faststart",
            str(tmp / "result.mp4"),
        ]
        batch = 1
        proc = sp.Popen(cmd, stdin=sp.PIPE)
        try:
            for i in range(0, N, batch):
                pts = points[i : min(N, i + batch)]
                frames = [v.read()[1] for _ in pts]
                crops = [extract(f, pt) for f, pt in zip(frames, pts)]
                outputs = predict(pipe, crops, audio[i : i + len(pts)])
                for k, (f, c, g, p) in enumerate(zip(frames, crops, outputs, pts)):
                    f = paste(f, g, c, p)
                    if a.debug and (i + k) % 5 == 0:
                        cv2.imwrite(
                            str(a.debug / f"{i + k:03}.jpg"), np.hstack([c, g, extract(f, p)])
                        )
                    cv2.putText(
                        f,
                        "AI",
                        (40, 77),
                        cv2.FONT_HERSHEY_DUPLEX,
                        0.72,
                        (20, 26, 27),
                        4,
                        cv2.LINE_AA,
                    )
                    cv2.putText(
                        f,
                        "AI",
                        (40, 77),
                        cv2.FONT_HERSHEY_DUPLEX,
                        0.72,
                        (230, 235, 236),
                        1,
                        cv2.LINE_AA,
                    )
                    proc.stdin.write(f.tobytes())
                if i % 10 == 0 or i < 5:
                    print(
                        "inference",
                        i + len(pts),
                        N,
                        round(time.time() - start, 2),
                        int(mx.get_peak_memory() / 1e6),
                        flush=True,
                    )
        finally:
            proc.stdin.close()
            proc.wait()
            v.release()
        if proc.returncode:
            raise RuntimeError("ffmpeg failed")
        with a.output.open("xb") as dst, (tmp / "result.mp4").open("rb") as src:
            shutil.copyfileobj(src, dst)
        print("Delivered", a.output, "seconds", round(time.time() - start, 2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for name in ["video", "audio", "output", "home"]:
        ap.add_argument("--" + name, required=True, type=Path)
    ap.add_argument("--debug", type=Path)
    ap.add_argument("--start", type=float, default=0)
    a = ap.parse_args()
    if a.output.exists() or a.output.suffix.lower() != ".mp4":
        ap.error("请指定尚不存在的 mp4 输出文件")
    for f in [a.video, a.audio]:
        if not f.is_file():
            ap.error("请使用本地素材文件")
    run(a)
