import http.server, socketserver, os, time, sys
PATH_ = sys.argv[1]; RATE = int(sys.argv[2]) if len(sys.argv) > 2 else 2*1024*1024
TOTAL = os.path.getsize(PATH_)

class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(TOTAL))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
    def do_GET(self):
        rng = self.headers.get("Range")
        s, e = 0, TOTAL - 1
        if rng and rng.startswith("bytes="):
            a, b = rng[6:].split("-")
            s = int(a); e = int(b) if b else TOTAL - 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(e - s + 1))
        self.send_header("Content-Range", f"bytes {s}-{e}/{TOTAL}")
        self.end_headers()
        time.sleep(0.03)  # 模拟首字节延迟
        buf = 64 * 1024
        with open(PATH_, "rb") as f:
            f.seek(s); left = e - s + 1
            while left > 0:
                t0 = time.time()
                d = f.read(min(buf, left))
                if not d: break
                try: self.wfile.write(d)
                except Exception: return
                left -= len(d)
                spend = time.time() - t0
                need = len(d) / RATE - spend
                if need > 0: time.sleep(need)

class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

S(("127.0.0.1", 8765), H).serve_forever()
