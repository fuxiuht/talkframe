import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import cloud, media, plan, writing


def main():
    if os.name == "posix":
        os.umask(0o077)
    parser = argparse.ArgumentParser(description="TalkFrame · 数字人口播待审工作台")
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft", help="通过 Agy/Gemini 写候选稿")
    d.add_argument("topic")
    d.add_argument("--model", required=True)
    d.add_argument("--output", type=Path, required=True)
    for cmd, helptext in [
        ("plan", "建立任务"),
        ("demo", "无声排版预览"),
        ("quote", "只读核价"),
        ("voice", "火山配音，可能计费"),
        ("fetch-voice", "重新下载已有语音"),
        ("submit", "上传并申请视频，可能计费"),
        ("status", "查询并取回原片"),
        ("local", "本机 MLX 对口型"),
        ("finish", "合成待审包"),
    ]:
        p = sub.add_parser(cmd, help=helptext)
        p.add_argument("job", type=Path)
        if cmd == "plan":
            p.add_argument("spec", type=Path)
        if cmd == "finish":
            p.add_argument("--source", type=Path)
        if cmd in ["local", "submit", "voice"]:
            p.add_argument("--authorized", action="store_true")
        if cmd == "voice":
            p.add_argument("--ref", required=True, type=Path)
            p.add_argument("--approve-voice", action="store_true")
        if cmd == "submit":
            p.add_argument("--approve-video", action="store_true")
            p.add_argument("--max-points", type=int, required=True)
        for name in {
            "submit": ["portrait", "scene", "audio"],
            "local": ["runtime", "video", "audio"],
        }.get(cmd, []):
            p.add_argument("--" + name, type=Path, required=True)
    a = parser.parse_args()
    try:
        if a.cmd == "draft":
            return writing.draft(a.topic, a.model, a.output)
        j = a.job
        if a.cmd == "plan":
            print(plan.create(plan.load(a.spec), j))
        elif a.cmd == "demo":
            media.finish(j, demo=True)
        elif a.cmd == "finish":
            media.finish(j, a.source)
        elif a.cmd == "local":
            media.local(j, a.runtime, a.video, a.audio, a.authorized)
        elif a.cmd == "quote":
            cloud.quote(j)
        elif a.cmd == "status":
            cloud.status(j)
        elif a.cmd == "voice":
            cloud.voice(j, a.ref, a.authorized, a.approve_voice)
        elif a.cmd == "fetch-voice":
            cloud.fetch_voice(j)
        elif a.cmd == "submit":
            cloud.submit(
                j, a.portrait, a.scene, a.audio, a.authorized, a.approve_video, a.max_points
            )
    except (FileExistsError, FileNotFoundError, ValueError) as e:
        print(
            "未完成",
            e
            if a.cmd not in ("fetch-voice", "status", "voice", "submit") or type(e) == ValueError
            else type(e).__name__,
            file=sys.stderr,
        )
        return 1
    except (
        OSError,
        subprocess.SubprocessError,
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        EOFError,
        cloud.wave.Error,
    ) as e:
        print(
            "未完成",
            type(e).__name__,
            "。请核对依赖、平台记录和任务目录。计费请求勿重发。",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
