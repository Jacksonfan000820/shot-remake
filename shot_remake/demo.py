"""Two original, deterministic tiny films. No reference pixels or sounds are sampled."""

import subprocess
import wave
from array import array
from math import cos, exp, pi, sin
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from PIL import Image, ImageColor, ImageDraw

from .core import FPS, check, write
from .media import ff

W, H = 960, 540
TAU = 2 * pi
PLAN = {
    "hook": "每落下一次，就会亮起一朵花。第三次呢？",
    "keep": "小家伙连跳三次。两次建立预期，第三次把变化留在天空。",
    "change": "把山谷的种子换成夜间发光的圆团，花田改成星星与灯笼草。",
    "continuity": "靛蓝夜色，金色圆团，两只黑眼睛，薄荷色山坡，剪纸质感，固定机位。",
    "payoff": "地上的花不再单独发光。整个夜空一起亮了。",
    "caption": "前两跳，点亮了脚下。第三跳，点亮了一整片天。",
    "shots": [
        {"seconds": 2, "beat": b, "prompt": p, "sound": "轻短的木琴声落在着地的一刻", "check": c}
        for b, p, c in [
            (
                "第一次落地",
                "金色圆团从左跳上第一座山丘，点亮一盏小灯。",
                "从左往右，落下以后再亮灯。",
            ),
            (
                "再跳一次",
                "圆团越过山谷，落在中间，灯笼草再次亮起。",
                "起跳前先蓄力，保留短暂停顿。",
            ),
            (
                "众星亮起",
                "最后一跃，金光越过山丘，繁星由近到远展开。",
                "第三次落地后，亮点扩散到天空。",
            ),
        ]
    ],
}


def circle(draw, x, y, r, c):
    draw.ellipse((x - r, y - r, x + r, y + r), fill=c)


def star(draw, x, y, r, c):
    draw.polygon(
        [
            (
                x + sin(a * pi / 4) * r * (0.28 if a % 2 else 1),
                y + cos(a * pi / 4) * r * (0.28 if a % 2 else 1),
            )
            for a in range(8)
        ],
        fill=c,
    )


def mix(a, b, t):
    return tuple(
        round(x + (y - x) * t)
        for x, y in zip(ImageColor.getrgb(a) if isinstance(a, str) else a, ImageColor.getrgb(b))
    )


def landscape(night, shot):
    rng = Random(11 + shot)
    palette = (
        [
            ("#122343", "#356079", "#274961", "#206268", "#103e4b", "#0b2938"),
            ("#252052", "#875885", "#493966", "#364568", "#243652", "#141e38"),
            ("#091630", "#194765", "#143955", "#11505a", "#093041", "#061f2a"),
        ]
        if night
        else [
            ("#fed697", "#fff2cd", "#eda679", "#da765d", "#954958", "#58364a"),
            ("#8ed6d2", "#fff3ce", "#84bcb2", "#4a9c92", "#286b69", "#1c4750"),
            ("#de8193", "#ffce90", "#c86977", "#844869", "#572f50", "#35243e"),
        ]
    )[shot]
    canvas = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(canvas)
    for y in range(H):
        d.line((0, y, W, y), fill=mix(palette[0], palette[1], min(1, y / 390)))
    if night:
        for _ in range(82):
            circle(d, rng.randrange(W), rng.randrange(290), rng.random() * 1.4, "#e9e0ae")
    for r, amount in [(100, 0.055), (83, 0.10), (61, 0.16), (47, 1)]:
        circle(
            d, 742 - 80 * shot, 108, r, mix(mix(palette[0], palette[1], 0.28), "#fff0be", amount)
        )
    if night:
        circle(d, 726 - 80 * shot, 94, 37, mix(palette[0], palette[1], 0.27))
    for i in range(3):
        line = [
            (
                x,
                275
                + i * 66
                + 55 * sin(x / 142 + i + shot)
                + 28 * sin(x / 65 + i * 5)
                + 10 * cos(x / 35 + i),
            )
            for x in range(0, W + 3, 3)
        ]
        d.polygon(line + [(W, H), (0, H)], fill=palette[i + 2])
        for _ in range(28):
            x, y = rng.choice(line)
            height = rng.randint(12, 49)
            d.polygon([(x - 8, y + 5), (x, y - height), (x + 8, y + 5)], fill=palette[i + 2])
    for x in (93, 324, 555, 786):
        d.ellipse((x - 112, 367, x + 112, 680), fill=palette[5])
        d.arc(
            (x - 112, 367, x + 112, 680), 196, 343, fill="#76c1a9" if night else "#ffcc86", width=5
        )
        for _ in range(40):
            dx = rng.randint(-90, 90)
            y = rng.randint(420, 529) + dx * dx * 0.007
            d.line(
                (x + dx, y, x + dx + rng.randint(-7, 7), y - rng.randint(4, 15)),
                fill=palette[4],
                width=3,
            )
    return canvas


def paint(base, night, shot, t):
    canvas = base.copy()
    d = ImageDraw.Draw(canvas)
    color = "#ffce57" if night else "#fff4d9"
    face = "#ffc34c" if night else "#fff4d9"
    x0 = 93 + 231 * shot
    # Squash before launch, ballistic flight, then a small damped rebound.
    t0 = 0.26
    u = max(0, min(1, (t - t0) / 1.05))
    fall = max(0, t - 1.31)
    x = x0 + u * 231
    bounce = abs(sin(fall * 13)) * exp(-fall * 7) * 32
    height = u * (1 - u) * 650 + bounce
    squash = (
        1
        - 0.28 * sin(min(1, t / t0) * pi)
        + 0.09 * sin(u * pi)
        - 0.25 * exp(-fall * 11) * cos(fall * 24) * (t >= 1.31)
    )
    ry = 34 * squash
    y = 367 - ry - height
    for k in range(shot + 1):
        bloom = 1 if k < shot else min(1, fall * 4.5)
        bx = 93 + 231 * (k + 1) - 62
        by = 387
        if bloom:
            size = 13 * bloom
            d.line((bx, by, bx, by - 60 * bloom), fill="#9fce8c", width=4)
            by -= 60 * bloom
            if night:
                circle(d, bx, by, size * 1.4, "#df7847")
                circle(d, bx, by, size, "#f6ac49")
                star(d, bx, by, size, "#fff9c7")
            else:
                for a in range(6):
                    circle(
                        d,
                        bx + size * cos(a * TAU / 6),
                        by + size * sin(a * TAU / 6),
                        size * 0.65,
                        "#fc8969",
                    )
                circle(d, bx, by, size * 0.75, "#ffe179")
    for k in range(12):
        phase = t * 3 + k
        glow = 0.5 + 0.5 * sin(phase)
        xx = (50 + 97 * k + t * 29) % W
        yy = 215 + 63 * sin(0.8 * phase)
        circle(d, xx, yy, 1 + 2.5 * glow, "#ffe6a0" if night else "#fffadc")
    if shot == 2 and fall:
        rng = Random(27 if night else 4)
        for j in range(68):
            xx = rng.randint(20, 936)
            yy = rng.randint(22, 304)
            amp = min(1, max(0, fall * 4.8 - j / 40))
            r = amp * (3 + 7 * rng.random()) * (1 + 0.2 * sin(t * 10 + j))
            if r > 0:
                if night:
                    star(d, xx, yy, r, "#ffde89")
                else:
                    circle(d, xx, yy, r * 0.72, "#fff4d9")
    if 0 < u < 1:
        for j in range(1, 13):
            v = u - j * 0.014
            if v > 0:
                circle(
                    d,
                    x0 + 231 * v,
                    340 - v * (1 - v) * 650 + 9 * sin(j * 4),
                    0.55 * (13 - j),
                    color,
                )
    if night:
        overlay = Image.new("RGBA", canvas.size)
        halo = ImageDraw.Draw(overlay)
        for radius in range(72, 32, -4):
            circle(halo, x, y, radius, (255, 193, 37, round((76 - radius) * 2)))
        canvas.paste(overlay, mask=overlay.getchannel("A"))
    else:
        d.line((x, y - ry + 5, x - 4, y - ry - 14), fill="#387c5f", width=5)
        d.ellipse((x - 27, y - ry - 25, x - 1, y - ry - 10), fill="#5daf72")
        d.ellipse((x - 4, y - ry - 24, x + 21, y - ry - 11), fill="#338062")
    rx = 34 / squash
    d.ellipse((x - rx, y - ry, x + rx, y + ry), fill=face)
    for offset in (-9, 14):
        ex = x + offset
        if 0.03 < fall < 0.14:
            d.line((ex - 4, y - 3, ex + 4, y - 3), fill="#3a2842", width=3)
        else:
            circle(d, ex, y - 4, 4, "#36243b")
        circle(d, ex + (4 if offset > 0 else -4), y + 5, 4, "#f28867")
    d.arc((x - 4, y - 1, x + 9, y + 10), 10, 170, fill="#4d2b38", width=2)
    return canvas


def sound(path, night, shot):
    rate = 24000
    freq = (330, 392, 523)[shot] * (1.25 if night else 0.8)
    tones = [(0.21, freq, 0.17), (1.31, 1.5 * freq, 0.25), (1.49, 2 * freq, 0.12)]
    if shot == 2:
        tones.extend([(1.6, 2.5 * freq, 0.11), (1.71, 3 * freq, 0.09)])
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", "NONE"))
        data = array("h")
        for j in range(2 * rate):
            t = j / rate
            sample = sum(
                amp * min(1, dt * 110) * exp(-dt * 7) * sin(TAU * f * dt)
                for start, f, amp in tones
                if (dt := t - start) > 0
            )
            data.append(round(32767 * sample * min(1, (2 - t) * 15)))
        w.writeframes(data.tobytes())


def draw_clip(path, night, shot, tmp):
    base = landscape(night, shot)
    sound(tmp / "chime.wav", night, shot)
    args = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
        "-i",
        str(tmp / "chime.wav"),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        str(path),
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        for i in range(FPS * 2):
            proc.stdin.write(paint(base, night, shot, i / FPS).tobytes())
        proc.stdin.close()
        check(proc.wait() == 0, "离线样片生成失败")


def demo_assets(folder):
    with TemporaryDirectory(dir=folder) as td:
        tmp = Path(td)
        for i in range(3):
            draw_clip(tmp / f"day{i}.mp4", False, i, tmp)
            draw_clip(folder / "clips" / f"{i + 1:02}.mp4", True, i, tmp)
        inputs = [arg for i in range(3) for arg in ("-i", tmp / f"day{i}.mp4")]
        ff(
            *inputs,
            "-filter_complex",
            "[0:a]atrim=duration=2[a];[1:a]atrim=duration=2[b];[2:a]atrim=duration=2[c];"
            "[0:v][a][1:v][b][2:v][c]concat=n=3:v=1:a=1[v][mix]",
            "-map",
            "[v]",
            "-map",
            "[mix]",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            folder / "reference.mp4",
        )
    write(folder / "plan.json", PLAN)
