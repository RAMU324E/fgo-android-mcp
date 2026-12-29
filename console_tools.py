"""Dashboard and planner MCP independently usable without importing any phone driver."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from console_data import snapshot, job_summary, inventory_changes
from console_plan import calendar_set, calendar_progress, daily_brief, farm_schedule
from console_templates import template_list, template_match, template_learn


def register(mcp):
    for tool in (
        job_summary,
        inventory_changes,
        calendar_set,
        calendar_progress,
        daily_brief,
        farm_schedule,
        template_list,
        template_learn,
        template_match,
    ):
        mcp.add_tool(tool)


HERE = Path(__file__).resolve().parent


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        authority = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") not in (
            authority,
            authority.replace("127.0.0.1", "localhost"),
        ):
            self.send_error(403)
            return
        url = urlsplit(self.path)
        if url.path == "/":
            mime = "text/html"
            body = (HERE / "console.html").read_bytes()
        elif url.path in ("/api", "/run"):
            mime = "application/json"
            try:
                data = (
                    snapshot()
                    if url.path == "/api"
                    else job_summary(parse_qs(url.query).get("id", [""])[0])
                )
                body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
            except (ValueError, TypeError):
                self.send_error(400)
                return
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="FGO offline read-only dashboard")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--brief",
        action="store_true",
        help="Output a compact calendar to stdout for a harness",
    )
    args = parser.parse_args()
    if args.brief:
        print(json.dumps(daily_brief(), ensure_ascii=False))
        return
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as http:
        print(f"http://127.0.0.1:{http.server_port}/", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
