import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

SCENES = {
    "warm": "胡桃木书房，左后方布罩暖灯，右侧少量绿叶，窗外柔光照脸，坐在深绿皮椅上。",
    "studio": "安静访谈室，中性灰墙，窗边柔光，眼睛有自然眼神光。",
    "books": "木质书架前，背景轻微虚化，手肘自然落在桌面上。",
}
MODEL = "seedance-2.6-flash"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as f:
        h = hashlib.sha256()
        for buf in iter(lambda: f.read(1024 * 1024), b""):
            h.update(buf)
    return h.hexdigest()


def save(path, data):
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    os.replace(out.name, path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def validate(spec):
    check(isinstance(spec, dict), "需要 JSON 对象")
    check(
        set(spec) <= {"title", "lines", "seconds", "scene", "keywords", "starts"},
        "有不支持的字段，请参照示例",
    )
    duration = spec.get("seconds")
    check(type(duration) is int and 4 <= duration <= 30, "时长应为 4–30 整秒")
    check(spec.get("scene") in SCENES, "场景应为 warm、studio 或 books")
    lines = spec.get("lines")
    check(isinstance(lines, list) and 1 <= len(lines) <= duration * 2, "请按短句分行")

    def valid(x, limit):
        return (
            isinstance(x, str)
            and 0 < len(x.strip()) <= limit
            and len(x) <= limit
            and all(c.isprintable() and c not in "{}\\" for c in x)
        )

    check(valid(spec.get("title"), 16), "标题限 16 字")
    check(all(valid(x, 11) for x in lines), "每行字幕限 11 字，请勿使用控制字符或 ASS 标记")
    kw = spec.get("keywords", [])
    check(isinstance(kw, list) and all(valid(k, 11) for k in kw), "请检查关键词")
    if "starts" in spec:
        starts = spec["starts"]
        check(
            isinstance(starts, list)
            and len(starts) == len(lines)
            and all(type(x) in (int, float) and 0 <= x < duration for x in starts)
            and all(y - x >= 0.2 for x, y in zip(starts, starts[1:] + [duration])),
            "字幕起点应递增、逐行对应且不越界",
        )
    return spec


def prompt(spec):
    return (
        f"真实人物访谈，竖屏9:16，{spec['seconds']}秒单一连续固定镜头。@image1 为本人面部与衣着参考，@image2 只取空间和光线。"
        + SCENES[spec["scene"]]
        + "人物与房间同镜成像，保留肤质和嘴角、牙齿的形状及色泽。平视半身中景，双手自然入画。像和朋友聊天，肩颈自然活动，重音时轻抬手一次再收回。"
        "唯一对白逐字跟随 @audio1 的音色和停顿，嘴型自然，结尾放松闭唇。无镜头切换、字幕、音乐或旁人声。台词“"
        + "".join(spec["lines"])
        + "”"
    )


def create(spec, job):
    validate(spec)
    job.mkdir(parents=True, exist_ok=False)
    save(job / "plan.json", spec)
    (job / "plan.sha256").write_text(digest(job / "plan.json"))
    (job / "prompt.txt").write_text(prompt(spec), encoding="utf8")
    return job


def read(job):
    path = job / "plan.json"
    check(
        digest(path) == (job / "plan.sha256").read_text().strip(), "计划已变化，请用新目录重建任务"
    )
    return validate(load(path))
