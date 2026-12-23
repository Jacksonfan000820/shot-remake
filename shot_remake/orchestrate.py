"""Explicit permissions and handoffs between the CLI, an agent and user services."""

import os
import shutil

from .core import check, digest, write
from .providers import spec

ACTIONS = {
    "vision": "allow_frames",
    "image": "auto_images",
    "video": "auto_render",
    "audit": "auto_audit",
}


def agent_tools(raw=None):
    if raw is None:
        raw = os.getenv("SHOT_AGENT_TOOLS", "")
    active = {k.strip() for k in raw.split(",") if k.strip()}
    check(active <= set(ACTIONS), "请按实际工具填写 vision,image,video,audit")
    return active


def routes(cfg, tools, args=None):
    """A host must declare native capabilities. Never infer access from a PATH binary."""
    out = {}
    for k, flag in ACTIONS.items():
        direct = bool(
            args
            and getattr(
                args,
                {"vision": "vision", "image": "images", "video": "render", "audit": "audit_vision"}[
                    k
                ],
                False,
            )
        )
        allowed = not (args and args.local)
        if direct and allowed:
            out[k] = "api"
        elif k in tools:
            out[k] = "agent"
        elif cfg.get(flag) and allowed:
            out[k] = "api"
        else:
            out[k] = "local"
    return out


def handoff(folder, stage, instructions, **details):
    write(folder / "next.json", {"stage": stage, "instructions": instructions, **details})
    print(instructions)


def validate_batch(cfg, ref, plan, folder):
    """Validate video capability before allocating any image jobs."""
    from .core import key_for
    from .net import endpoint

    video = cfg.get("video")
    check(video, "缺少 video 配置，请先接入视频接口或导入新镜头")
    endpoint(video["base_url"], True)
    key_for("video", video)
    check(not video.get("use_keyframes") or video["protocol"] == "jobs", "首尾帧需要 jobs 协议")
    pending = [
        spec(plan, s, ref, video)["seconds"]
        for n, s in enumerate(plan["shots"], 1)
        if not (folder / "clips" / f"{n:02}.mp4").exists()
    ]
    check(sum(pending) <= cfg.get("max_generated_seconds", 60), "生成总时长超过上限，请调整计划")


def archive(folder, report):
    root = folder / "revisions"
    dest = root / report["sha256"]
    check(not root.is_symlink() and not dest.is_symlink(), "版本目录不可使用符号链接")
    dest.mkdir(parents=True, exist_ok=True)
    for name in (
        "new.mp4",
        "plan.json",
        "report.json",
        "review.html",
        "caption.txt",
        "audit.json",
        "reference.mp4",
        "score.wav",
    ):
        src = folder / name
        target = dest / name
        if not src.is_file() or target.exists():
            continue
        check(not src.is_symlink() and not target.is_symlink(), "不支持链接文件")
        shutil.copyfile(src, target)
    return dest


def rework(folder, plan, report, result, limit):
    """One bounded retry. Only verdict numbers influence scheduling, never remote instructions."""
    check(
        result["sha256"] == digest(folder / "new.mp4") == report["sha256"]
        and result["plan_hash"] == digest(folder / "plan.json") == report["plan_hash"],
        "审片记录不对应当前版本，请先重新审片",
    )
    indices = result["rework"]
    if not indices:
        return set()
    check(type(limit) is int and 1 <= limit <= 3, "单轮修正上限为 1–3 镜")
    check(len(indices) <= limit, "返工镜数超过本次授权，不会提交，请先查看 audit.json")
    check(not (folder / "repair.json").exists(), "本工程已使用过自动返工，请人工复看")
    for i in indices:
        check(type(i) is int and 1 <= i <= len(plan["shots"]), "返工镜号无效")
        check(not (folder / "clips" / f"{i:02}.mp4").exists(), f"第 {i} 镜是手工素材，请手动替换")
        check(result["shots"][i - 1]["status"] == "rework", "返工判定不一致")
    check(all("retake" not in plan["shots"][i - 1] for i in indices), "已重拍过的镜头请人工复看")
    backup = archive(folder, report)
    for i in indices:
        # The service receives only the user's existing check and fixed staging guidance.
        plan["shots"][i - 1]["retake"] = True
    write(
        folder / "repair.json",
        {
            "original": report["sha256"],
            "shots": indices,
            "backup": backup.relative_to(folder).as_posix(),
        },
    )
    write(folder / "plan.json", plan)
    return set(indices)
