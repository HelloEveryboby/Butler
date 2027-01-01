"""限速 HTTP 源，用于端到端测试：支持 Range，按指定字节速率吐数据。

用法：python3 slowserve.py <文件路径> [字节/秒] [端口]
"""

from __future__ import annotations

import http.server
import os
import socketserver
import sys
import time

BUF = 64 * 1024
PORT = 8765


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(self.server.total))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self) -> None:
        total = self.server.total
        rng = self.headers.get("Range")
        start, end = 0, total - 1
        if rng and rng.startswith("bytes="):
            first, _, last = rng[6:].partition("-")
            start = int(first)
            end = int(last) if last else total - 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.end_headers()
        time.sleep(0.03)  # 模拟首字节延迟
        rate = self.server.rate
        with open(self.server.path, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                began = time.time()
                chunk = fh.read(min(BUF, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except OSError:
                    return
                left -= len(chunk)
                wait = len(chunk) / rate - (time.time() - began)
                if wait > 0:
                    time.sleep(wait)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], path: str, rate: int) -> None:
        super().__init__(addr, Handler)
        self.path = path
        self.total = os.path.getsize(path)
        self.rate = rate


def main() -> None:
    path = sys.argv[1]
    rate = int(sys.argv[2]) if len(sys.argv) > 2 else 2 * 1024 * 1024
    port = int(sys.argv[3]) if len(sys.argv) > 3 else PORT
    Server(("127.0.0.1", port), path, rate).serve_forever()


if __name__ == "__main__":
    main()
