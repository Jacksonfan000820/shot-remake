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
from .providers import clips_for, vision
from .review import review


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


def doctor(cfg):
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
    print("Python", sys.version.split()[0], "·", version.split(" Copyright")[0])
    print("公开帖子解析", "可用" if find_spec("yt_dlp") else "未安装，可用本地文件和视频直链")
    for k in ("vision", "video"):
        v = cfg.get(k)
        if v:
            endpoint(v["base_url"], True)
            key = v.get("key_env", "SHOT_" + k.upper() + "_KEY")
            print(k, "已配置，凭据" + ("就绪" if key is None or os.getenv(key) else "未设置"))
        else:
            print(k, "未配置")
    print("本地检查通过，未访问生成服务")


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


def pipeline(folder, args, cfg, demo=False):
    ref = read(folder / "reference.json")
    check(digest(folder / "reference.mp4") == ref["sha256"], "参考文件有变化，请另建工程")
    enable_vision = not args.local and (args.vision or cfg.get("allow_frames", False))
    render = not args.local and (args.render or cfg.get("auto_render", False))
    if enable_vision or render:
        check(ref["duration"] <= cfg.get("max_seconds", 30), "超过配置时长上限，未调用服务")
    maximum = cfg.get("max_shots", 6) if render or enable_vision else MAX_SHOTS
    planfile = folder / "plan.json"
    if planfile.exists():
        plan = read(planfile)
    elif enable_vision:
        check("vision" in cfg, "请先配置看图接口，或由 Agent 填写分镜")
        print("将只向已配置的看图接口发送联系表和时长", flush=True)
        plan = vision(folder, ref, cfg["vision"], maximum)
    else:
        print(
            "停在本地拆镜。查看 reference.jpg 和 reference.mp4，按 template.json 填写 plan.json。"
            "也可以配置看图服务并 resume --vision。"
        )
        return
    frames = valid_plan(plan, ref, maximum)
    clips = clips_for(folder, ref, plan, cfg, render)
    if not clips:
        print(
            "分镜已就绪。向 clips/ 放入独立制作的 01.mp4、02.mp4 …，或配置视频服务后 resume --render。"
        )
        return
    check(all(digest(p) != ref.get("original_sha256") for p in clips), "禁止把下载的原片作为回片")
    music = Path(args.music).expanduser().resolve() if args.music else None
    report = media.assemble(folder, ref, plan, frames, clips, music)
    review(folder, plan, report, demo)
    print("完成解码检查", report["frames"], "帧 ·", report["duration"], "秒")
    for warning in report["warnings"]:
        print("提醒", warning)
    print("请审片", folder / "review.html")
    print("成片", folder / "new.mp4")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="shot-remake", description="一条参考链接，拆镜、改编、出片、复看"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("doctor", "demo", "run", "resume"):
        p = sub.add_parser(command)
        if command == "run":
            p.add_argument("source", help="HTTPS 链接或本地视频")
        if command == "resume":
            p.add_argument("project", type=Path)
        if command in ("run", "demo"):
            p.add_argument("--out", type=Path, help="新的独立工程目录")
        if command != "demo":
            p.add_argument("--config", type=Path)
        if command in ("run", "resume"):
            p.add_argument("--local", action="store_true", help="禁用模型调用，仍可从指定来源取片")
            p.add_argument(
                "--vision", action="store_true", help="允许把参考联系表发给已配置的看图模型"
            )
            p.add_argument("--render", action="store_true", help="允许提交视频任务，可能计费")
            p.add_argument("--music", help="独立授权的本地音频")
    args = parser.parse_args(argv)
    try:
        demo = args.command == "demo"
        cfg = {} if demo else settings(args.config)
        if args.command == "doctor":
            doctor(cfg)
            return 0
        if demo:
            args.vision = args.render = False
            args.local = True
            args.music = None
        check(not (args.local and (args.vision or args.render)), "--local 与生成参数不能同用")
        if args.command == "resume":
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
            if args.command != "resume":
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
