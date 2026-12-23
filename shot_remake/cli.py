"""Public command line. Only local files are used unless a URL or an API is enabled."""

import argparse
import json
import os
import shutil
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

from . import media
from .art import prepare_art, put
from .audit import audit
from .core import (
    MAX_BYTES,
    MAX_SHOTS,
    Problem,
    check,
    digest,
    execute,
    read,
    settings,
    template,
    valid_plan,
    write,
)
from .net import download, endpoint
from .orchestrate import agent_tools, handoff, rework, routes, validate_batch
from .providers import clips_for, vision
from .review import review
from .score import compose


@contextmanager
def lock(folder):
    path = folder / ".busy"
    try:
        with path.open("x") as f:
            f.write(str(os.getpid()))
    except FileExistsError as exc:
        raise Problem("该工程正在运行。若曾异常退出，请先核对进程与服务任务，再移走 .busy") from exc
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def doctor(cfg, tools=None, as_json=False):
    check(shutil.which("ffmpeg") and shutil.which("ffprobe"), "请先安装 FFmpeg 和 ffprobe")
    version = execute(["ffmpeg", "-version"]).decode().splitlines()[0]
    execute(["ffprobe", "-version"])
    for flag, required in [
        ("-encoders", ["libx264", "aac", "mjpeg"]),
        ("-filters", ["scdet", "freezedetect", "atempo", "concat"]),
    ]:
        output = execute(["ffmpeg", "-hide_banner", flag]).decode()
        for s in required:
            check(s in output, f"FFmpeg 缺少 {s}")
    caps = {}
    for k in ("vision", "image", "video"):
        v = cfg.get(k)
        if v:
            endpoint(v["base_url"], True)
            key = v.get("key_env", "SHOT_" + k.upper() + "_KEY")
            caps[k] = {"configured": True, "credential_ready": key is None or bool(os.getenv(key))}
        else:
            caps[k] = {"configured": False, "credential_ready": False}
    choices = routes(cfg, tools or set())
    result = {
        "python": sys.version.split()[0],
        "ffmpeg": version.split(" Copyright")[0],
        "links": bool(find_spec("yt_dlp")),
        "native": sorted(tools or set()),
        "services": caps,
        "routes": choices,
        "notes": [],
    }
    for name, choice in choices.items():
        provider = "vision" if name == "audit" else name
        if choice == "api" and not caps[provider]["credential_ready"]:
            result["notes"].append(f"{name} 自动调用尚缺服务或本机凭据")
    if (
        choices["image"] != "local"
        and choices["video"] == "api"
        and not cfg.get("video", {}).get("use_keyframes")
    ):
        result["notes"].append("视频服务未启用首尾帧，不能直接使用生成图片")
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return
    print("Python", result["python"], "·", result["ffmpeg"])
    print("公开帖子解析", "可用" if result["links"] else "未安装，可用本地文件和视频直链")
    for k, v in caps.items():
        print(
            k,
            "未配置"
            if not v["configured"]
            else ("已配置，凭据就绪" if v["credential_ready"] else "已配置，凭据未设置"),
        )
    print("当前路线", choices)
    for note in result["notes"]:
        print("提醒", note)
    print("本地检查完成，未访问生成服务。Agent 自带工具须由宿主实际确认，local 表示本地文件交接。")


def init_run(folder, source, demo):
    (folder / "clips").mkdir()
    (folder / "keyframes").mkdir()
    path = folder / "reference.mp4"
    if demo:
        from .demo import demo_assets

        demo_assets(folder)
        (folder / "DEMO").touch()
    else:
        raw = folder / "input.part"
        if "://" in source:
            download(source, raw)
        else:
            p = Path(source).expanduser()
            check(
                p.is_file() and p.stat().st_size <= MAX_BYTES, "请输入有权限的本地文件或 HTTPS 链接"
            )
            shutil.copyfile(p, raw)
        meta = media.inspect(raw)
        if meta["video_codec"] == "h264" and meta["audio_codec"] in ("aac", None):
            media.ff(
                *media.source(raw),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-map_metadata",
                "-1",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                path,
            )
        else:
            media.ff(
                *media.source(raw),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-map_metadata",
                "-1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                path,
            )
        raw_hash = digest(raw)
        raw.unlink()
    ref = media.analyze(path, folder)
    if not demo:
        ref["original_sha256"] = raw_hash
        write(folder / "reference.json", ref)
    print("拆镜完成", ref["duration"], "秒，候选切点", ref["cuts"])
    write(folder / "template.json", template(ref))


def inspect_cut(folder, plan, report, cfg, online, demo=False):
    result = audit(folder, plan, report, vision=cfg.get("vision") if online else None)
    review(folder, plan, report, demo, result)
    print("逐镜审片", result["source"], "需返工", result["rework"], "待确认", result["uncertain"])
    handoff(
        folder,
        "review",
        "请在 review.html 对看全片，审片图与判定见 audit.json。请另听原声。",
        output="new.mp4",
        sha256=report["sha256"],
        rework=result["rework"],
        uncertain=result["uncertain"],
    )
    return result


def pipeline(folder, args, cfg, demo=False):
    ref = read(folder / "reference.json")
    check(digest(folder / "reference.mp4") == ref["sha256"], "参考文件有变化，请另建工程")
    tools = agent_tools(args.agent_tools) if not demo else set()
    modes = routes(cfg, tools, args)
    enable_vision = modes["vision"] == "api"
    images = modes["image"] == "api"
    render = modes["video"] == "api"
    online = modes["audit"] == "api"
    only_audit = args.command == "audit"
    if only_audit:
        online = args.audit_vision
        enable_vision = images = render = False
    if demo:
        enable_vision = images = render = online = False
    network = any([enable_vision, images, render, online])
    if network:
        check(ref["duration"] <= cfg.get("max_seconds", 30), "超过配置时长上限，未调用服务")
    maximum = cfg.get("max_shots", 6) if network else MAX_SHOTS
    if online:
        from .core import key_for

        check(cfg.get("vision"), "审片需要 vision 配置")
        key_for("vision", cfg["vision"])
    if args.repair_once:
        check(
            1 <= args.repair_once <= 3 and render and online,
            "自动返工需授权视频和视觉审片，上限 1–3 镜",
        )
        check(
            not (folder / "repair.json").exists(),
            "本工程已尝试一次返工，请去掉 --repair-once 再续跑",
        )
    if images:
        from .core import key_for

        check(cfg.get("image"), "请先配置 image 或让 Agent 用内置工具生图")
        key_for("image", cfg["image"])
    if images and render:
        check(
            cfg.get("video", {}).get("use_keyframes") and cfg["video"]["protocol"] == "jobs",
            "生图与视频联跑需要支持首尾帧的 jobs 接口。未提交图片",
        )
    planfile = folder / "plan.json"
    if planfile.exists():
        plan = read(planfile)
    elif enable_vision:
        check("vision" in cfg, "请先配置看图接口，或由 Agent 填写分镜")
        print("将只向已配置的看图接口发送联系表和时长", flush=True)
        plan = vision(folder, ref, cfg["vision"], maximum)
    else:
        check(not only_audit, "请在出片后再审片")
        handoff(
            folder,
            "plan",
            "请看 reference.jpg、reference.mp4，听取可用的 listen.wav。按 template.json 创建 plan.json，或配置接口后 resume --vision。",
            template="template.json",
            routes=modes,
        )
        return
    frames = valid_plan(plan, ref, maximum)
    if only_audit:
        inspect_cut(folder, plan, read(folder / "report.json"), cfg, online, demo)
        return
    missing_clips = any(
        not (folder / "clips" / f"{i:02}.mp4").exists() for i in range(1, len(frames) + 1)
    )
    if missing_clips and render and modes["image"] == "agent":
        check(
            cfg.get("video", {}).get("use_keyframes"),
            "视频服务需支持并启用首尾帧，才能使用 Agent 生图联跑",
        )
    if render and missing_clips:
        validate_batch(cfg, ref, plan, folder)
    need = cfg.get("video", {}).get("use_keyframes", False)
    native = modes["image"] == "agent"
    if missing_clips and not demo:
        art = prepare_art(folder, plan, ref, cfg, generate=images)
        frames_required = need or native
        # Projects with manually supplied first/last frames can work without a cast anchor.
        if frames_required and art["missing"] and (native or art["missing"] != ["character"]):
            handoff(
                folder,
                "images",
                "按 art.json 生成缺少的自制图片，再用 put 导入。下一张：" + art["next"],
                art="art.json",
                missing=art["missing"],
            )
            return

    only = None
    for attempt in range(2):
        clips = clips_for(folder, ref, plan, cfg, render, only=only)
        if not clips:
            handoff(
                folder,
                "video",
                "请将新镜头放进 clips/01.mp4、02.mp4 …，或配置视频服务后 resume --render。",
                art="art.json",
                plan="plan.json",
                missing=[
                    i
                    for i in range(1, len(frames) + 1)
                    if not (folder / "clips" / f"{i:02}.mp4").exists()
                ],
            )
            return
        check(
            all(digest(p) != ref.get("original_sha256") for p in clips), "禁止把下载的原片作为回片"
        )
        music = Path(args.music).expanduser().resolve() if args.music else None
        score = args.score or (cfg.get("score") if not music else None)
        if score:
            music = folder / "score.wav"
            check(not music.is_symlink(), "配乐不能使用符号链接")
            compose(music, frames, score)
        elif music:
            check(not music.is_relative_to(folder.resolve()), "请选用项目外独立授权的配乐")
        report = media.assemble(folder, ref, plan, frames, clips, music)
        report["score"] = score or ("external" if music else None)
        write(folder / "report.json", report)
        review(folder, plan, report, demo)
        print("完成解码检查", report["frames"], "帧 ·", report["duration"], "秒")
        for warning in report["warnings"]:
            print("提醒", warning)
        print("成片", folder / "new.mp4")
        result = inspect_cut(folder, plan, report, cfg, online, demo)
        if not args.repair_once or attempt or not result["rework"]:
            break
        only = rework(folder, plan, report, result, args.repair_once)
        print("已备份初剪，仅返工镜头", sorted(only))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="shot-remake", description="一条参考链接，拆镜、改编、出片、复看"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("doctor", "demo", "run", "resume", "audit", "put"):
        p = sub.add_parser(command)
        if command == "doctor":
            p.add_argument("--json", action="store_true", help="供 Agent 读取的本机能力清单")
        if command == "run":
            p.add_argument("source", help="HTTPS 链接或本地视频")
        if command in ("resume", "put", "audit"):
            p.add_argument("project", type=Path)
        if command in ("run", "demo"):
            p.add_argument("--out", type=Path, help="新的独立工程目录")
        if command == "put":
            p.add_argument("slot", help="character、01-first 或 01-last")
            p.add_argument("picture", type=Path)
            p.add_argument("--replace", action="store_true")
        if command not in ("demo", "put"):
            p.add_argument("--config", type=Path)
        if command in ("doctor", "run", "resume"):
            p.add_argument("--agent-tools", help="按实际可用工具声明 vision,image,video,audit")
        if command in ("run", "resume", "audit"):
            p.add_argument(
                "--audit-vision", action="store_true", help="授权把新片审片图发送给视觉接口"
            )
        if command in ("run", "resume"):
            p.add_argument("--images", action="store_true", help="授权调用生图服务，可能计费")
            p.add_argument(
                "--repair-once",
                type=int,
                default=0,
                metavar="N",
                help="仅明确判退的 API 镜头自动重做一轮，上限 1–3",
            )
            p.add_argument("--local", action="store_true", help="禁用模型调用，仍可从指定来源取片")
            p.add_argument(
                "--vision", action="store_true", help="允许把参考联系表发给已配置的看图模型"
            )
            p.add_argument("--render", action="store_true", help="允许提交视频任务，可能计费")
        if command in ("demo", "run", "resume"):
            group = p.add_mutually_exclusive_group()
            group.add_argument("--music", help="独立授权的本地音频")
            group.add_argument(
                "--score", choices=("warm", "playful"), help="现场声之外，按镜头生成本地配乐"
            )
    args = parser.parse_args(argv)
    try:
        for k in ("vision", "images", "render", "audit_vision", "local", "repair_once"):
            if not hasattr(args, k):
                setattr(args, k, False)
        if not hasattr(args, "agent_tools"):
            args.agent_tools = ""
        demo = args.command == "demo"
        cfg = {} if demo or args.command == "put" else settings(args.config)
        if args.command == "doctor":
            doctor(cfg, agent_tools(args.agent_tools), args.json)
            return 0
        if demo:
            args.vision = args.render = False
            args.local = True

        check(
            not (
                args.local
                and (
                    args.vision
                    or args.render
                    or args.images
                    or args.audit_vision
                    or args.repair_once
                )
            ),
            "--local 与生成参数不能同用",
        )
        if args.command in ("resume", "put", "audit"):
            folder = args.project.expanduser().resolve()
            check(folder.is_dir() and (folder / "reference.json").is_file(), "找不到可续跑的工程")
            demo = (folder / "DEMO").exists()
            if demo:
                args.local = True
        else:
            slug = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
            folder = (args.out or Path("runs") / slug).expanduser().resolve()
            check(not folder.exists(), "输出目录已存在。请用 resume 续跑或另选 --out")
            folder.mkdir(mode=0o700, parents=True)
        print("工程", folder, flush=True)
        with lock(folder):
            if args.command == "put":
                plan = read(folder / "plan.json")
                ref = read(folder / "reference.json")
                valid_plan(plan, ref)
                put(folder, plan, ref, args.slot, args.picture.expanduser(), args.replace)
                print("已导入", args.slot, "下一画位", read(folder / "art.json")["next"] or "已齐")
                return 0
            if args.command not in ("resume", "audit"):
                init_run(folder, getattr(args, "source", ""), demo)
            pipeline(folder, args, cfg, demo)
        return 0
    except Problem as e:
        print("停止：", e, file=sys.stderr)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        json.JSONDecodeError,
    ) as e:
        print(f"停止：{type(e).__name__}。请检查媒体、配置、接口响应和文件权限。", file=sys.stderr)
    except KeyboardInterrupt:
        print("已中断，请保留工程和任务记录", file=sys.stderr)
    return 1
