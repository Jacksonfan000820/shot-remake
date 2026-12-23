"""Shared data contracts. No prompts, keys or URL queries in diagnostic messages."""

import hashlib
import itertools
import json
import math
import os
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile


class Problem(Exception):
    """Safe, human-readable error."""


def check(value, message):
    if not value:
        raise Problem(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024**2), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def write(path, obj):
    data = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(data)
    Path(f.name).replace(path)


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Problem(f"无法读取 {path.name}，请检查 UTF-8 和 JSON 格式") from e


def execute(args, timeout=300):
    try:
        result = subprocess.run(
            [str(a) for a in args],
            stdin=subprocess.DEVNULL,
            check=False,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Problem(f"{args[0]} 无法执行或超时，请检查 doctor") from e
    check(result.returncode == 0, f"{args[0]} 执行失败，请检查媒体格式、空间和解码器")
    return result.stdout


FPS = 24
LIMIT = 120
MAX_SHOTS = 24
MAX_BYTES = 256 * 1024**2
SETTINGS = Path.home() / ".config" / "shot-remake" / "config.json"


def settings(path=None):
    if not path and not SETTINGS.exists():
        return {}
    cfg = read(Path(path).expanduser() if path else SETTINGS)
    check(isinstance(cfg, dict), "配置必须为 JSON 对象")
    check(
        set(cfg)
        <= {
            "vision",
            "video",
            "allow_frames",
            "image",
            "auto_images",
            "auto_audit",
            "max_images",
            "score",
            "auto_render",
            "max_shots",
            "max_seconds",
            "max_generated_seconds",
        },
        "存在未知配置项，请核对示例。密钥通过环境变量传入",
    )
    check(cfg.get("score") in (None, "warm", "playful"), "score 仅支持 warm 或 playful")
    for flag in ("allow_frames", "auto_render", "auto_images", "auto_audit"):
        check(type(cfg.get(flag, False)) is bool, f"{flag} 应为 true 或 false")
    for k, top in [
        ("max_shots", MAX_SHOTS),
        ("max_images", 1 + 2 * MAX_SHOTS),
        ("max_seconds", LIMIT),
        ("max_generated_seconds", 720),
    ]:
        n = cfg.get(k, top)
        check(type(n) is int and 1 <= n <= top, f"{k} 应在 1–{top} 之间")
    for kind in ("video", "vision", "image"):
        if kind not in cfg:
            continue
        v = cfg[kind]
        check(
            isinstance(v, dict)
            and set(v)
            <= {
                "base_url",
                "model",
                "protocol",
                "use_keyframes",
                "durations",
                "size",
                "key_env",
                "poll_seconds",
                "timeout",
            },
            f"请核对 {kind} 配置",
        )
        for field in ("base_url", "model"):
            check(isinstance(v.get(field), str) and v[field].strip(), f"缺少 {kind}.{field}")
        name = v.get("key_env")
        check(
            name is None
            or isinstance(name, str)
            and name.startswith("SHOT_")
            and name.isidentifier(),
            "key_env 应为 SHOT_ 开头的环境变量或 null",
        )
        if kind == "image":
            check(
                v.get("protocol", "edits") in ("edits", "references"),
                "图片协议选 edits 或 references",
            )
            check(
                "size" not in v
                or isinstance(v["size"], str)
                and len(v["size"]) <= 32
                and v["size"].isprintable(),
                "检查图片尺寸",
            )
        if kind == "video":
            check(type(v.get("use_keyframes", False)) is bool, "use_keyframes 必须为布尔值")
            check(
                "size" not in v
                or isinstance(v["size"], str)
                and v["size"].replace("x", "").isdigit(),
                "请检查 size",
            )
            check(v.get("protocol") in ("jobs", "videos"), "视频协议为 jobs 或 videos")
            ds = v.get("durations", [4, 8, 12])
            check(
                isinstance(ds, list) and ds and all(type(d) is int and 1 <= d <= 30 for d in ds),
                "durations 格式错误",
            )
            for k, m in (("poll_seconds", 60), ("timeout", 7200)):
                x = v.get(k, 5)
                check(type(x) is int and 1 <= x <= m, f"{k} 应在 1–{m} 之间")
    return cfg


def key_for(kind, cfg):
    name = cfg.get("key_env", "SHOT_" + kind.upper() + "_KEY")
    if name is None:
        return ""
    check(
        isinstance(name, str) and name.startswith("SHOT_") and name.isidentifier(),
        "key_env 只能指向 SHOT_ 开头的环境变量",
    )
    key = os.environ.get(name, "")
    check(key and "\n" not in key and "\r" not in key, f"请在本机设置 {name} 环境变量")
    return key


def valid_plan(plan, ref, maximum=MAX_SHOTS):
    check(isinstance(plan, dict), "plan.json 必须是对象")

    def required(obj, keys):
        check(isinstance(obj, dict), "分镜应为对象")
        for k in keys:
            s = obj.get(k)
            check(isinstance(s, str) and s.strip() and len(s) <= 4000, f"请填写或缩短分镜字段 {k}")

    required(plan, ["hook", "keep", "change", "continuity", "payoff", "caption"])
    rows = plan.get("shots")
    check(isinstance(rows, list) and 1 <= len(rows) <= maximum, f"镜头数量需在 1–{maximum} 之间")
    frames = []
    elapsed = 0
    for i, row in enumerate(rows, 1):
        required(row, ["beat", "prompt", "sound", "check"])
        for field in ("first", "last"):
            check(
                isinstance(row.get(field, ""), str) and len(row.get(field, "")) <= 4000,
                "首尾帧描述必须是文本",
            )
        check(
            type(row.get("join_previous", False)) is bool
            and not (i == 1 and row.get("join_previous")),
            "首镜不支持接上一镜，join_previous 必须是布尔值",
        )
        d = row.get("seconds")
        check(
            type(d) in (int, float) and math.isfinite(d) and 0.5 <= d <= 30,
            f"第 {i} 镜时长应在 0.5–30 秒",
        )
        elapsed += d
        frames.append(round(elapsed * FPS) - sum(frames))
    check(
        abs(elapsed - ref["duration"]) <= 0.15, "镜头时长合计与参考片相差超过 0.15 秒，请调整分镜"
    )
    frames[-1] += round(ref["duration"] * FPS) - sum(frames)
    return frames


def template(ref):
    cuts = [0, *ref["cuts"], ref["duration"]]
    # Draft only: merge flashes and split long takes. Agent can regroup by story.
    n = max(1, math.ceil(ref["duration"] / 8))
    if len(cuts) - 1 > MAX_SHOTS or any(b - a > 12 for a, b in itertools.pairwise(cuts)):
        cuts = [round(i * ref["duration"] / n, 3) for i in range(n + 1)]
    return {
        "hook": "",
        "keep": "",
        "change": "",
        "continuity": "",
        "payoff": "",
        "caption": "",
        "shots": [
            {
                "seconds": round(b - a, 3),
                "beat": "",
                "prompt": "",
                "first": "",
                "last": "",
                "join_previous": False,
                "sound": "",
                "check": "",
            }
            for a, b in itertools.pairwise(cuts)
        ],
    }
