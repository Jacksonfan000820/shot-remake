"""Small HTTP transport. No cookies, proxy discovery or cross-origin API credentials."""

import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .core import MAX_BYTES, Problem, check


def endpoint(url, api=False):
    check(isinstance(url, str) and url and not re.search(r"[\s\\\x00-\x1f\x7f]", url), "无效 URL")
    parts = urlsplit(url)
    host = parts.hostname
    check(
        host
        and not parts.username
        and not parts.password
        and "@" not in parts.netloc
        and not parts.fragment,
        "URL 不能含用户信息或片段",
    )
    local = api and host in ("127.0.0.1", "::1")
    check(
        parts.scheme == "https" or (local and parts.scheme == "http"),
        "请使用 HTTPS，只有本机 API 可以使用 HTTP",
    )
    check(not api or not parts.query, "API 地址不能带查询参数")
    check(local or parts.port in (None, 443) or api, "公开素材只支持 HTTPS 默认端口")
    return parts, local


def connect(parts, local):
    # Connect to the address we checked and preserve the hostname for TLS/SNI.
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    choices = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for _, _, _, _, addr in choices:
        ip = ipaddress.ip_address(addr[0])
        check(
            (ip.is_global and not ip.is_multicast and not ip.is_reserved)
            or (local and ip.is_loopback),
            "拒绝非公网素材地址。自建 API 可在本机绑定回环地址",
        )
    conn = (
        http.client.HTTPSConnection(host, port, timeout=90, context=ssl.create_default_context())
        if parts.scheme == "https"
        else http.client.HTTPConnection(host, port, timeout=90)
    )
    for family, kind, proto, _, addr in choices:
        sock = socket.socket(family, kind, proto)
        sock.settimeout(15)
        try:
            sock.connect(addr)
            sock.settimeout(90)
            conn.sock = (
                conn._context.wrap_socket(sock, server_hostname=host)
                if parts.scheme == "https"
                else sock
            )
            return conn
        except OSError:
            sock.close()
    raise Problem("连接失败，请检查网络、证书和 API 地址")


def fetch(
    url,
    *,
    api=False,
    key="",
    body=None,
    mime="application/json",
    target=None,
    redirects=4,
    json_limit=1024**2,
    max_bytes=MAX_BYTES,
):
    """Return (object, Location) or write the binary to target. Never log URLs."""
    try:
        parts, local = endpoint(url, api)
        headers = {"User-Agent": "ShotRemake/0.2"}
        if key:
            check(api, "拒绝向素材站转发凭据")
            headers["Authorization"] = "Bearer " + key
        if body is not None:
            headers["Content-Type"] = mime
            if isinstance(body, dict):
                body = json.dumps(body, allow_nan=False).encode()
        conn = connect(parts, local)
        try:
            conn.request(
                "POST" if body is not None else "GET",
                (parts.path or "/") + ("?" + parts.query if parts.query else ""),
                body=body,
                headers=headers,
            )
            res = conn.getresponse()
            if res.status in (301, 302, 303, 307, 308):
                loc = res.getheader("Location")
                check(
                    loc and redirects > 0 and target is not None and body is None,
                    "拒绝转发生成请求或重定向过多",
                )
                conn.close()
                return fetch(
                    urljoin(url, loc), target=target, redirects=redirects - 1, max_bytes=max_bytes
                )
            check(200 <= res.status < 300, f"HTTP {res.status}，请检查访问权限、服务协议和额度")
            ctype = res.getheader("Content-Type", "").split(";")[0].strip()
            if target is not None and ctype not in ("application/json", "application/problem+json"):
                check(ctype != "text/html", "收到网页，请使用视频直链、支持的公开帖子或本地文件")
                stated = int(res.getheader("Content-Length", "0"))
                check(stated <= max_bytes, "媒体超过大小上限")
                with target.open("wb") as out:
                    while data := res.read(1024 * 256):
                        check(out.tell() + len(data) <= max_bytes, "媒体超过大小上限")
                        out.write(data)
                    check(out.tell() > 0 and (not stated or stated == out.tell()), "媒体传输不完整")
                return None
            check(api, "素材地址没有返回视频")
            payload = res.read(json_limit + 1)
            check(len(payload) <= json_limit, "接口响应超过大小上限")
            data = json.loads(payload)
            check(isinstance(data, dict), "期望 JSON 对象")
            return data
        finally:
            conn.close()
    except (OSError, http.client.HTTPException, ValueError, UnicodeError) as exc:
        raise Problem("传输失败或返回格式错误，请检查服务和网络") from exc


def social(url):
    p, _ = endpoint(url)
    h = p.hostname.removeprefix("www.").removeprefix("mobile.")
    if h in ("x.com", "twitter.com"):
        match = re.fullmatch(
            r"/(?:[A-Za-z0-9_]{1,32}|i/web)/status/(\d{1,24})(?:/video/\d+)?/?", p.path
        )
        check(match, "请使用单条公开帖的 /status/ 链接")
        return "https://x.com" + p.path
    if h in ("youtube.com", "youtu.be", "m.youtube.com"):
        check(
            p.path == "/watch" or p.path.startswith("/shorts/") or h == "youtu.be",
            "请使用单视频链接",
        )
        return url
    return None


def download(url, dest):
    link = social(url)
    if link is None:
        return fetch(url, target=dest)
    import sys
    from importlib.util import find_spec

    check(find_spec("yt_dlp"), '解析帖子需要安装可选依赖 pip install ".[links]"')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        args = [
            sys.executable,
            "-I",
            "-m",
            "yt_dlp",
            "--ignore-config",
            "--no-plugin-dirs",
            "--no-playlist",
            "--max-downloads",
            "1",
            "--no-progress",
            "--no-cache-dir",
            "--max-filesize",
            str(MAX_BYTES),
            "--socket-timeout",
            "20",
            "--retries",
            "1",
            "--match-filter",
            "!is_live & duration <=? 120",
            "-f",
            "b[ext=mp4]/b",
            "-o",
            str(Path(tmp) / "source.%(ext)s"),
            "--",
            link,
        ]
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "LANG", "SystemRoot", "TEMP", "TMPDIR")
        }
        env["HOME"] = tmp
        try:
            r = subprocess.run(
                args,
                env=env,
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=180,
                cwd=tmp,
            )
        except subprocess.TimeoutExpired as exc:
            raise Problem("公开帖下载超时，请改用有权限的本地文件") from exc
        files = [
            p for p in Path(tmp).glob("source.*") if p.suffix in (".mp4", ".webm", ".mov", ".mkv")
        ]
        check(
            r.returncode in (0, 101) and len(files) == 1,
            "公开帖解析失败，请核对访问权限、更新 yt-dlp 或使用有权限的本地 MP4",
        )
        files[0].replace(dest)


def multipart(fields):
    token = secrets.token_hex(18)
    lines = []
    for k, v in fields.items():
        lines.extend(["--" + token, f'Content-Disposition: form-data; name="{k}"', "", str(v)])
    return "\r\n".join(
        [*lines, "--" + token + "--", ""]
    ).encode(), f"multipart/form-data; boundary={token}"
