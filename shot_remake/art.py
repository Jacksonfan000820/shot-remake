"""Generate a cast anchor and staged first/last frame briefs, or import agent artwork."""

import base64
import binascii
import secrets
import tempfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from .core import Problem, check, digest, fingerprint, key_for, read, write
from .net import endpoint, fetch

LIMIT = 8 * 1024**2


def briefs(plan, ref):
    ratio = f"{ref['width']}:{ref['height']}"
    base = f"原创独立画面。画幅 {ratio}，不要宫格、文字、边框、水印。固定造型和世界观：{plan['continuity']}。"
    items = [
        {
            "name": "character",
            "prompt": base + "绘制主体参考像，完整轮廓、衣物和道具清晰，背景简洁。",
            "refs": [],
        }
    ]
    for i, row in enumerate(plan["shots"], 1):
        first = f"{i:02}-first"
        last = f"{i:02}-last"
        if row.get("join_previous"):
            items.append({"name": first, "copy": f"{i - 1:02}-last", "refs": []})
        else:
            state = row.get("first") or "仅画动作开始前一刻。" + row["prompt"]
            items.append(
                {
                    "name": first,
                    "refs": ["character"],
                    "prompt": base + "严格参照主体图。起始画面：" + state,
                }
            )
        state = row.get("last") or "只画动作完成后的结果。" + row["prompt"]
        items.append(
            {
                "name": last,
                "refs": [first, "character"],
                "prompt": base
                + "第一张参考是同镜首帧，第二张是主体参考。保持场景与视线方向，只改动作和结果。结束画面："
                + state,
            }
        )
    return items


def _jpg(data):
    check(0 < len(data) <= LIMIT, "关键帧文件需要小于 8 MiB")
    try:
        with Image.open(BytesIO(data)) as im:
            check(
                im.format in {"PNG", "JPEG", "WEBP"} and 0 < im.width * im.height <= 16000000,
                "图片需为 1600 万像素以内的 PNG、JPEG 或 WebP",
            )
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((1920, 1920))
            buf = BytesIO()
            im.save(buf, format="JPEG", quality=95)
            return buf.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError) as exc:
        raise Problem("图片无法解码或尺寸过大") from exc


def _load(p):
    check(not p.is_symlink() and p.is_file() and p.stat().st_size <= LIMIT, "请检查图片 " + p.name)
    return _jpg(p.read_bytes())


def _save(p, data):
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        f.write(data)
    Path(f.name).replace(p)


def _request(settings, task, refs):
    """One JSON generative call or one multipart edit. Never send a reference-video frame."""
    key = key_for("image", settings)
    root = settings["base_url"].rstrip("/")
    endpoint(root, True)
    body = {"model": settings["model"], "prompt": task["prompt"], "n": 1}
    if settings.get("size"):
        body["size"] = settings["size"]
    url = root + "/images/generations"
    mime = "application/json"
    if refs and settings.get("protocol", "edits") == "edits":
        token = secrets.token_hex(18)
        items = [
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}'.encode()
            for k, v in body.items()
        ]
        for n, data in enumerate(refs):
            prefix = f'Content-Disposition: form-data; name="image[]"; filename="anchor-{n}.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
            items.append(prefix.encode() + data)
        tag = b"--" + token.encode()
        body = b"".join(tag + b"\r\n" + x + b"\r\n" for x in items) + tag + b"--\r\n"
        mime = "multipart/form-data; boundary=" + token
        url = root + "/images/edits"
    elif refs:
        body["references"] = [
            "data:image/jpeg;base64," + base64.b64encode(b).decode() for b in refs
        ]
    out = fetch(url, api=True, key=key, body=body, mime=mime, json_limit=12 * 1024**2)
    try:
        result = out["data"][0]
        if result.get("b64_json"):
            return _jpg(base64.b64decode(result["b64_json"], validate=True))
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "img"
            fetch(result["url"], target=path, max_bytes=LIMIT)
            return _load(path)
    except (KeyError, AttributeError, IndexError, ValueError, TypeError, binascii.Error) as exc:
        raise Problem("图片接口未返回有效的 data[0].b64_json 或 url") from exc


def _paths(folder):
    dest = folder / "keyframes"
    cache = dest / ".receipts"
    check(not dest.is_symlink() and not cache.is_symlink(), "关键帧目录不能为符号链接")
    cache.mkdir(parents=True, exist_ok=True)
    return dest, cache


def put(folder, plan, ref, name, path, replace=False):
    dest, cache = _paths(folder)
    items = {v["name"]: v for v in briefs(plan, ref)}
    check(
        name in items and "copy" not in items[name], "不是独立画位，请检查 art.json；衔接帧自动复制"
    )
    p = dest / (name + ".jpg")
    check(not p.is_symlink() and (not p.exists() or replace), "已有图片，确认后用 --replace 替换")
    check(path.resolve() != (folder / "reference.jpg").resolve(), "不要用原片联系表作为关键帧")
    data = _load(path)
    _save(p, data)
    write(cache / (name + ".json"), {"origin": "manual", "sha256": digest(p)})
    prepare_art(folder, plan, ref)


def prepare_art(folder, plan, ref, cfg=None, *, generate=False):
    """A deterministic content graph. Missing inputs stop a branch instead of guessing."""
    cfg = cfg or {}
    dest, cache = _paths(folder)
    settings = cfg.get("image")
    if generate:
        check(settings, "没有 image 配置。可让 Agent 按 art.json 逐张生图并用 put 导入")
        endpoint(settings["base_url"], True)
        key_for("image", settings)
    tasks = briefs(plan, ref)
    missing = []
    ready = set()

    def materialize(task, write_images=False):
        name = task["name"]
        p = dest / (name + ".jpg")
        receipt = cache / (name + ".json")
        check(not p.is_symlink() and not receipt.is_symlink(), "画位不能用符号链接")
        old = read(receipt) if receipt.exists() else {}
        exists = p.is_file()
        if exists:
            _load(p)
        if exists and (not old or old.get("origin") == "manual" or old.get("sha256") != digest(p)):
            if "copy" in task:
                src = dest / (task["copy"] + ".jpg")
                check(
                    src.is_file() and digest(src) == digest(p),
                    f"{name} 与前一镜不一致，请先移走旧衔接帧",
                )
            else:
                return True
        if "copy" in task:
            if task["copy"] not in ready:
                return False
            src = dest / (task["copy"] + ".jpg")
            if not exists or digest(p) != digest(src):
                _save(p, src.read_bytes())
            write(receipt, {"origin": "copy", "sha256": digest(p)})
            return True
        if any(dep not in ready for dep in task["refs"]):
            return False
        deps = [dest / (n + ".jpg") for n in task["refs"]]
        signature = fingerprint([task["prompt"], [digest(dep) for dep in deps]])
        service = fingerprint(settings)
        if (
            exists
            and old.get("signature") == signature
            and (not settings or old.get("service") == service)
        ):
            return True
        if not write_images:
            return False
        stamp = cache / (fingerprint([name, signature, service]) + ".pending")
        check(
            not stamp.exists(),
            f"画位 {name} 先前提交结果不明，请核对服务或用 put 导入，避免重复计费",
        )
        write(stamp, {"name": name})
        data = _request(settings, task, [_load(dep) for dep in deps])
        _save(p, data)
        write(
            receipt,
            {"origin": "api", "signature": signature, "service": service, "sha256": digest(p)},
        )
        stamp.unlink()
        return True

    for task in tasks:
        if materialize(task):
            ready.add(task["name"])
        elif "copy" not in task:
            missing.append(task["name"])
    if generate and missing:
        check(len(missing) <= cfg.get("max_images", 13), "缺少的图片超过 max_images，未开始生图")
        for task in tasks:
            if task["name"] not in ready and materialize(task, True):
                ready.add(task["name"])
        missing = [t["name"] for t in tasks if t["name"] not in ready]
        check(not missing, "有画位缺少上游参考，请检查 art.json")
    for task in tasks:
        task["ready"] = task["name"] in ready
    bundle = {"tasks": tasks, "missing": missing, "next": missing[0] if missing else None}
    write(folder / "art.json", bundle)
    return bundle
