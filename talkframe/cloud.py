"""HTTPS adapters. One-shot locks are written before billable requests."""

import base64
import json
import os
import re
import urllib.request as http
import uuid
import wave
from decimal import ROUND_CEILING, Decimal
from urllib.parse import urlsplit

from .plan import MODEL, check, load, prompt, read, save

ROOT = "https://linglulink.com/v1"
ARK = "https://ark.cn-beijing.volces.com/api/v3/contents/generations"
CATALOG = "https://linglulink.com/api/public/models"


class Direct(http.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, body=None, ctype="application/json"):
    headers = {"Accept": "application/json"}
    if url.startswith(ROOT + "/") or url == ARK:
        var = "ARK_API_KEY" if url == ARK else "LINGLU_API_KEY"
        key = os.environ.get(var, "").strip()
        check(key, "请设置 " + var)
        headers["Authorization"] = "Bearer " + key
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    if body is not None:
        headers["Content-Type"] = ctype
    req = http.Request(url, body, headers=headers)
    with http.build_opener(Direct).open(req, timeout=240 if body is not None else 25) as res:
        return json.load(res)


def reserve(job, name):
    try:
        with (job / (name + ".lock")).open("x") as f:
            f.write("attempted")
    except FileExistsError:
        raise ValueError("已有请求记录，请查原单和账单，不可自动重发") from None


def price(model, seconds):
    check(model["name"] == MODEL and model["enabled"], "模型已关闭或不匹配")
    check(
        any(
            mode["enabled"]
            and "720p" in mode["live_parameters"]["resolution"]
            and "9:16" in mode["live_parameters"]["aspect_ratio"]
            and str(seconds) in map(str, mode["live_parameters"]["seconds"])
            and all(
                any(
                    i["kind"] == kind and i["role"] == "reference" and i["max_count"] >= number
                    for i in mode["input_capabilities"]
                )
                for kind, number in [("audio", 1), ("image", 2)]
            )
            for mode in model["capability_config"]["video"]["modes"]
        ),
        "未确认两张图和一条音频的参考能力",
    )
    offer = next(
        (o for o in model["offers"] if o["offer_id"] == "discount" and o["status"] == "configured"),
        None,
    )
    check(offer, "找不到有效特价")
    p = offer["pricing"]["definition"]
    rows = [
        r
        for r in p["rules"]
        if r["conditions"].get("resolution") == "720p"
        and r["reference_video"] is False
        and seconds in r["allowed_seconds"]
        and r["conditions"] == {"resolution": "720p"}
    ]
    check(
        p["currency"] == "CNY" and rows and all(r["billing_mode"] == "per_second" for r in rows),
        "计费规格未知",
    )
    rates = [Decimal(str(r["unit_price"])) for r in rows]
    check(all(v.is_finite() and v > 0 for v in rates), "单价无效")
    return int((max(rates) * seconds * 100).to_integral_value(rounding=ROUND_CEILING))


def quote(job):
    s = read(job)["seconds"]
    for page in range(1, 7):
        items = request(f"{CATALOG}?page={page}&page_size=100&include_template_specs=true")["data"][
            "items"
        ]
        model = next((m for m in items if m["name"] == MODEL), None)
        if model:
            break
        if len(items) < 100:
            break
    check(model, "未找到模型")
    points = price(model, s)
    q = {
        "model": MODEL,
        "seconds": s,
        "ratio": "9:16",
        "resolution": "720p",
        "points": points,
        "available": None,
    }
    if os.getenv("LINGLU_API_KEY"):
        check(
            any(m["id"] == MODEL for m in request(ROOT + "/models")["data"]), "当前账户无模型权限"
        )
        q["available"] = str(request(ROOT + "/balance")["available_points"])
    print(json.dumps(q, ensure_ascii=False))
    return q


def download(link, path):
    import shutil
    from tempfile import NamedTemporaryFile

    check(isinstance(link, str) and urlsplit(link).scheme == "https", "缺少 HTTPS 下载链接")
    with NamedTemporaryFile(dir=path.parent) as tmp:
        with http.build_opener(Direct).open(link, timeout=180) as res:
            shutil.copyfileobj(res, tmp)
            n = res.headers.get("Content-Length")
            check(tmp.tell() > 1000 and (not n or tmp.tell() == int(n)), "下载不完整")
        tmp.flush()
        os.link(tmp.name, path)


def wav(path):
    check(0 < path.stat().st_size < 30000000, "WAV 过大或为空")
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def voice(job, ref, authorized, approve):
    spec = read(job)
    check(
        authorized and approve and os.getenv("ARK_API_KEY"),
        "需授权、确认语音费用并设置 ARK_API_KEY",
    )
    check(2 <= wav(ref) <= 30, "请准备 2–30 秒单人干声 WAV")
    check(not (job / "voice.wav").exists(), "配音已存在")
    data = base64.b64encode(ref.read_bytes()).decode()
    text = (
        f"请音频1中的人自然连贯地用约{spec['seconds'] - 1}秒朗读，保持原本音色和口音，只读以下文字，无音乐和环境音。“"
        + "".join(spec["lines"])
        + "”"
    )
    reserve(job, "voice")
    ans = request(
        ARK,
        {
            "model": "doubao-seed-audio-1-5-261128",
            "content": [
                {"type": "text", "text": text},
                {
                    "type": "audio_url",
                    "role": "reference_audio",
                    "audio_url": {"url": "data:audio/wav;base64," + data},
                },
            ],
        },
    )
    save(job / "voice-private.json", ans)
    fetch_voice(job)


def fetch_voice(job):
    ans = load(job / "voice-private.json")
    path = job / "voice.wav"
    download(ans["content"]["audios"][0]["url"], path)
    print("请先试听", path, round(wav(path), 2), "秒")
    (job / "voice-private.json").unlink()


def upload(tag, data):
    b = uuid.uuid4().hex
    mime = {"jpg": "image/jpeg", "png": "image/png", "wav": "audio/wav"}[tag]
    body = (
        f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="input.{tag}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
        + data
        + f"\r\n--{b}--\r\n".encode()
    )
    key = request(ROOT + "/assets", body, "multipart/form-data; boundary=" + b)["asset_id"]
    check(key, "缺少素材 ID")
    return {"kind": mime.split("/")[0], "role": "reference", "asset_id": key}


def submit(job, portrait, scene, audio, authorized, approve, cap):
    spec = read(job)
    check(authorized and approve and cap > 0, "需授权、确认视频费用和正整数积分上限")
    check(not (job / "task.json").exists() and not (job / "submit.lock").exists(), "已有提交记录")
    check(
        spec["seconds"] - 2 <= wav(audio) <= spec["seconds"],
        "配音时长须在片长以内，留白不超过 2 秒",
    )
    files = []
    for path in (portrait, scene):
        check(0 < path.stat().st_size < 30000000, "图片过大或为空")
        data = path.read_bytes()
        check(data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")), "只支持 JPEG 或 PNG")
        files.append(("png" if data[0] == 137 else "jpg", data))
    files.append(("wav", audio.read_bytes()))
    q = quote(job)
    check(
        q["available"] is not None
        and 0 < q["points"] <= cap
        and q["points"] <= Decimal(q["available"]),
        "超预算、未登录或余额不足，未上传",
    )
    reserve(job, "submit")
    save(job / "price.json", {"points": q["points"], "max_points": cap})
    payload = {
        "kind": "video",
        "operation": "generate",
        "model": MODEL,
        "preset": "discount",
        "resolution": "720p",
        "aspect_ratio": "9:16",
        "prompt": prompt(spec),
        "seconds": spec["seconds"],
        "inputs": [upload(*x) for x in files],
    }
    ans = request(ROOT + "/media/tasks", payload)
    tid = ans.get("id") or ans.get("task_id")
    check(tid and valid_id(str(tid)), "缺少有效任务编号，请核对原单")
    save(job / "task.json", {"id": str(tid)})
    print("已提交，用 status 查询原单")


def valid_id(s):
    return re.fullmatch("[a-zA-Z0-9_:-][a-zA-Z0-9_.:-]*", s)


def status(job):
    tid = load(job / "task.json")["id"]
    check(valid_id(tid), "任务编号异常")
    ans = request(ROOT + "/media/tasks/" + tid)
    state = ans["status"]
    result = {"status": state, "billing": (ans.get("task_diagnostics") or {}).get("billing_state")}
    print(result)
    save(job / "result.json", result)
    path = job / "source.mp4"
    if state in ("success", "succeeded", "completed") and not path.exists():
        first = (ans.get("results") or [{}])[0]
        for link in (
            ans.get("official_url"),
            first.get("official_url"),
            first.get("content_url"),
            first.get("url"),
        ):
            if not link:
                continue
            try:
                download(link, path)
                print(path)
                return
            except (OSError, ValueError):
                continue
        raise ValueError("取回失败，请仅查询原任务")
