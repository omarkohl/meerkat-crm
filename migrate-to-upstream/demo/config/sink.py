"""Logs webhook POSTs to /log/webhooks.jsonl and serves files from /log (calendar for subscriptions)."""
import http.server, json, datetime, functools

class Handler(http.server.SimpleHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8", "replace")
        with open("/log/webhooks.jsonl", "a") as f:
            f.write(json.dumps({"at": datetime.datetime.now().isoformat(), "path": self.path, "body": body}) + "\n")
        self.send_response(204)
        self.end_headers()

http.server.ThreadingHTTPServer(("0.0.0.0", 8000), functools.partial(Handler, directory="/log")).serve_forever()
