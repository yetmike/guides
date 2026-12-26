"""A backend that hangs: accepts every HTTP request, reads it, never answers (sleeps SLEEP s). Stdlib only."""
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SLEEP = float(os.environ.get("SLEEP", "600"))


class H(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        time.sleep(SLEEP)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a) -> None:  # quiet
        pass


ThreadingHTTPServer.daemon_threads = True
ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
