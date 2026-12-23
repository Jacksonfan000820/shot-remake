"""Inspect references; concatenate only approved new clips on a 24 fps timeline."""

import itertools
import json
import math
import re
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .core import FPS, LIMIT, MAX_BYTES, check, digest, execute, write


def ff(*args):
    return execute(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror", "-y", *args]
    )


def source(path):
    return [
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,wav,mp3,flac,aac,ogg",
        "-threads",
        "2",
        "-i",
        path,
    ]


def inspect(path, video=True):
    check(
        path.is_file() and 0 < path.stat().st_size <= MAX_BYTES,
        "缺少有效媒体文件，或文件超过 256 MiB",
    )
    data = json.loads(
        execute(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                *source(path),
            ]
        )
    )
    streams = data["streams"]
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    v = next(
        (
            s
            for s in streams
            if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not video:
        check(audio, "音乐文件缺少音轨")
        return
    check(v and v["width"] * v["height"] <= 4096 * 2304, "需要可解码的短视频，尺寸不超过 4K")
    d = float(v.get("duration") or data["format"].get("duration") or 0)
    check(math.isfinite(d) and 0.48 <= d <= LIMIT + 0.01, f"视频支持 0.5–{LIMIT} 秒")
    w, h = v["width"], v["height"]
    if any(s.get("rotation", 0) % 180 for s in v.get("side_data_list", [])):
        w, h = h, w
    return {
        "duration": round(d, 4),
        "width": w,
        "height": h,
        "audio": bool(audio),
        "video_codec": v["codec_name"],
        "audio_codec": audio["codec_name"] if audio else None,
    }


def frame(path, t, box=(400, 240)):
    data = ff(
        "-ss",
        f"{t:.5f}",
        *source(path),
        "-frames:v",
        "1",
        "-vf",
        f"scale={box[0]}:{box[1]}:force_original_aspect_ratio=decrease",
        "-f",
        "image2pipe",
        "-c:v",
        "mjpeg",
        "-q:v",
        "3",
        "-",
    )
    check(data, "抽帧失败，请先转成标准帧率 MP4")
    return Image.open(BytesIO(data)).convert("RGB")


def sheet(path, dest, times):
    w, h = 384, 222
    cols = 3
    board = Image.new(
        "RGB", (cols * (w + 12) + 12, math.ceil(len(times) / cols) * (h + 40) + 12), "#11171c"
    )
    draw = ImageDraw.Draw(board)
    for i, t in enumerate(times):
        thumb = frame(path, t, (w, h))
        x = 12 + (i % cols) * (w + 12)
        y = 12 + (i // cols) * (h + 40)
        board.paste(ImageOps.pad(thumb, (w, h), color="#080c10"), (x, y))
        draw.text((x + 6, y + h + 6), f"{i + 1:02}    {t:05.2f} s", fill="#e8c590", font_size=17)
    board.save(dest, quality=89)


def analyze(path, folder):
    info = inspect(path)
    d = info["duration"]
    meta = ff(
        *source(path),
        "-an",
        "-vf",
        "scale=240:-2,scdet=threshold=6,metadata=print:key=lavfi.scd.time:file=-",
        "-t",
        str(d),
        "-f",
        "null",
        "-",
    ).decode()
    cuts = []
    for value in re.findall(r"lavfi.scd.time=([0-9.]+)", meta):
        t = round(float(value), 3)
        if t - (cuts[-1] if cuts else 0) >= 0.5 and d - t >= 0.5:
            cuts.append(t)
    edges = [0, *cuts, d]
    times = sorted(
        {
            0.0,
            round(max(0, d - 0.15), 3),
            *(round((a + b) / 2, 3) for a, b in itertools.pairwise(edges)),
            *(round(d * i / 8, 3) for i in range(1, 8)),
        }
    )
    if len(times) > 15:
        times = [times[round(i * (len(times) - 1) / 14)] for i in range(15)]
    info.update(cuts=cuts, samples=times, sha256=digest(path))
    sheet(path, folder / "reference.jpg", times)
    if info["audio"]:
        ff(*source(path), "-vn", "-t", str(d), "-ac", "1", "-ar", "24000", folder / "listen.wav")
    write(folder / "reference.json", info)
    return info


def dimensions(info):
    w, h = info["width"], info["height"]
    factor = min(1280 / max(w, h), 720 / min(w, h))
    return (max(2, round(w * factor / 2) * 2), max(2, round(h * factor / 2) * 2))


def tempo(rate):
    parts = []
    while rate > 2:
        parts.append("atempo=2")
        rate /= 2
    while rate < 0.5:
        parts.append("atempo=0.5")
        rate *= 2
    return ",".join([*parts, f"atempo={rate:.8f}"])


def assemble(folder, ref, plan, frames, clips, music=None):
    check(len(clips) == len(frames), "分镜与回片数量不匹配")
    w, h = dimensions(ref)
    args = []
    lines = []
    track = []
    timeline = []
    total = sum(frames) / FPS
    used = {ref["sha256"]}
    for i, (p, n) in enumerate(zip(clips, frames)):
        k = digest(p)
        check(k not in used, f"第 {i + 1} 镜与原片或其他回片完全相同，请检查")
        used.add(k)
        meta = inspect(p)
        d = n / FPS
        rate = meta["duration"] / d
        check(0.5 <= rate <= 3.0, f"第 {i + 1} 镜需变速 {rate:.2f} 倍，超出安全范围。请拆镜或重做")
        args.extend(source(p))
        lines.append(
            f"[{i}:v:0]setpts=(PTS-STARTPTS)/{rate:.9f},fps={FPS},"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
            f"tpad=stop_mode=clone:stop_duration=0.15,trim=end_frame={n},setpts=N/{FPS}/TB[v{i}]"
        )
        sound = (
            f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
            f"{tempo(rate)},apad"
            if meta["audio"]
            else "anullsrc=r=48000:cl=stereo"
        )
        lines.append(
            f"{sound},atrim=end_sample={n * 2000},asetpts=N/SR/TB,"
            f"afade=t=in:d=0.012,afade=t=out:st={d - 0.025:.6f}:d=0.025[a{i}]"
        )
        track.append(f"[v{i}][a{i}]")
        timeline.append(
            {
                "shot": i + 1,
                "start_frame": sum(frames[:i]),
                "frames": n,
                "rate": round(rate, 3),
                "audio": meta["audio"],
                "sha256": k,
            }
        )
    lines.append("".join(track) + f"concat=n={len(clips)}:v=1:a=1[vout][native]")
    if music:
        music = Path(music)
        check(not music.is_symlink(), "配乐不能为符号链接")
        generated = music.resolve() == folder.resolve() / "score.wav"
        inspect(music, False)
        check(
            digest(music) != ref["sha256"]
            and (generated or not music.resolve().is_relative_to(folder.resolve())),
            "请使用项目外独立授权的音频文件",
        )
        volume = 0.5 if generated and not any(t["audio"] for t in timeline) else 0.24
        args.extend(["-stream_loop", "-1", *source(music)])
        lines.append(
            f"[{len(clips)}:a:0]aresample=48000,atrim=duration={total:.6f},volume={volume},"
            f"afade=t=out:st={max(0, total - 0.5):.6f}:d=0.5[bed]"
        )
        lines.append(
            "[native][bed]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.94[aout]"
        )
    else:
        lines.append("[native]anull[aout]")
    tmp = folder / "render.part.mp4"
    ff(
        *args,
        "-filter_complex_threads",
        "2",
        "-filter_complex",
        ";".join(lines),
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-crf",
        "18",
        "-r",
        str(FPS),
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-t",
        str(total),
        "-map_metadata",
        "-1",
        "-movflags",
        "+faststart",
        tmp,
    )
    meta = inspect(tmp)
    ff(*source(tmp), "-f", "null", "-")
    count = int(
        execute(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames",
                "-of",
                "csv=p=0",
                tmp,
            ]
        )
    )
    check(
        count == sum(frames) and abs(meta["duration"] - total) < 1 / FPS and meta["audio"],
        "解码帧数、时长或音轨不符",
    )
    flags = ff(
        *source(tmp),
        "-vf",
        "freezedetect=n=-50dB:d=0.7,metadata=print:file=-",
        "-an",
        "-f",
        "null",
        "-",
    ).decode()
    alerts = re.findall(r"lavfi.freezedetect.freeze_start=([0-9.]+)", flags)
    warnings = [f"{t}s 起有近静止画面，请核对动作" for t in alerts]
    if not music and not all(t["audio"] for t in timeline):
        warnings.append("部分或全部素材无原声，已补静音。可用 --music 混入授权配乐")
    for row in timeline:
        if not 0.8 <= row["rate"] <= 1.35:
            warnings.append(f"镜头 {row['shot']} 变速 {row['rate']}×，请复核自然度")
    report = dict(
        **meta,
        sha256=digest(tmp),
        frames=count,
        fps=FPS,
        timeline=timeline,
        plan_hash=digest(folder / "plan.json"),
        warnings=warnings,
    )
    sheet(
        tmp,
        folder / "new.jpg",
        [min(total - 0.13, (r["start_frame"] + r["frames"] * 0.5) / FPS) for r in timeline],
    )
    tmp.replace(folder / "new.mp4")
    (folder / "caption.txt").write_text(plan["caption"].strip() + "\n", encoding="utf-8")
    write(folder / "report.json", report)
    return report
