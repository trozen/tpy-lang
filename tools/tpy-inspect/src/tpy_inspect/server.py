"""tpy-inspect: compile a program with `tpyc --inspect`, then serve the
recording and a read-only page that shows it."""

from __future__ import annotations

import argparse
import hmac
import http.server
import ipaddress
import json
import os
import secrets
import shutil
import socket
import socketserver
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DEFAULT_PORT = 8765
STATIC_DIR = Path(__file__).parent / "static"
# Only these files are served: no path from a request ever reaches the
# filesystem.
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_wildcard(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def _split_host_header(value: str) -> tuple[str, str] | None:
    """(host, port) of a Host header; the brackets of an IPv6 literal kept."""
    value = value.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end < 0:
            return None
        host, rest = value[:end + 1], value[end + 1:]
    else:
        host, _, port = value.partition(":")
        rest = f":{port}" if port else ""
    if rest and not rest.startswith(":"):
        return None
    return host, rest[1:]


def _bare(host: str) -> str:
    return host[1:-1] if host.startswith("[") and host.endswith("]") else host


def host_allowed(header: str | None, bind_host: str, port: int) -> bool:
    """Whether a request's Host names this server, so a page from another
    site cannot reach it through a name rebound to this address."""
    if not header:
        return False
    split = _split_host_header(header)
    if split is None:
        return False
    host, hport = split
    # A browser leaves the scheme's default port out of Host.
    if hport != str(port) and not (hport == "" and port == 80):
        return False
    bare = _bare(host)
    if is_loopback(bind_host):
        return is_loopback(bare)
    if is_wildcard(bind_host):
        # Any address of this machine may be used; names are limited to
        # IP literals and the machine's own name, in whatever domain a
        # network has it.
        try:
            ipaddress.ip_address(bare)
            return True
        except ValueError:
            own = socket.gethostname().lower().partition(".")[0]
            return bare == "localhost" or bare.partition(".")[0] == own
    return bare == _bare(bind_host.lower()) or is_loopback(bare)


def token_ok(expected: str | None, given: str | None) -> bool:
    """`expected` None: the server asks for no token."""
    if expected is None:
        return True
    return given is not None and hmac.compare_digest(given.encode(), expected.encode())


class InspectServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], program: bytes, token: str | None) -> None:
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        super().__init__(address, InspectHandler)
        # Read once: a later compile replaces the file, and the open page must
        # keep what it was given.
        self.program = program
        self.token = token
        self.bind_host = address[0]

    def server_bind(self) -> None:
        # That of HTTPServer looks up the machine's name, which can wait for a DNS server.
        socketserver.TCPServer.server_bind(self)

    @property
    def port(self) -> int:
        return self.server_address[1]


class InspectHandler(http.server.BaseHTTPRequestHandler):
    server: InspectServer
    server_version = "tpy-inspect"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        self._send(status, json.dumps({"error": message}).encode(), "application/json")

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_POST(self) -> None:
        self._error(405, "read-only")

    do_PUT = do_DELETE = do_PATCH = do_POST

    def do_GET(self) -> None:
        srv = self.server
        if not host_allowed(self.headers.get("Host"), srv.bind_host, srv.port):
            self._error(421, "unexpected Host")
            return
        url = urlsplit(self.path)
        path = url.path
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            try:
                body = (STATIC_DIR / name).read_bytes()
            except OSError:
                self._error(500, f"missing page file {name}")
                return
            self._send(200, body, ctype)
        elif path == "/api/program":
            # In the URL, not in a cookie: a browser sends those to every port of
            # the host.
            if not token_ok(srv.token, parse_qs(url.query).get("token", [None])[0]):
                self._error(403, "token required: open the URL tpy-inspect printed")
                return
            self._send(200, srv.program, "application/json")
        else:
            self._error(404, "not found")


# Chromium-family browsers have an app mode (a window with no tabs or
# address bar), in order of preference.
CHROMES = ("google-chrome", "google-chrome-stable", "google-chrome-beta", "google-chrome-unstable",
           "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable",
           "brave-browser", "vivaldi", "vivaldi-stable", "opera")
CHROME_APPS = ("Google Chrome", "Chromium", "Microsoft Edge", "Brave Browser", "Vivaldi", "Opera")


def _state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "tpy-inspect"


def find_chrome() -> tuple[list[str], Path] | None:
    """The command of the first Chromium-family browser found and a profile
    of its own, so the app window is not part of the user's browsing
    session."""
    if sys.platform == "darwin":
        for app in CHROME_APPS:
            if any(Path(d, f"{app}.app").exists() for d in ("/Applications", Path.home() / "Applications")):
                return ["open", "-na", app, "--args"], _state_dir() / app.lower().replace(" ", "-")
        return None
    for name in CHROMES:
        exe = shutil.which(name)
        if not exe:
            continue
        snap = Path("/snap/bin/chromium") if name == "chromium-browser" else Path(exe)
        if snap.parent == Path("/snap/bin") and snap.exists():
            # A snap may not write hidden folders in the home directory.
            return [str(snap)], Path.home() / "snap" / snap.name / "common" / "tpy-inspect"
        return [exe], _state_dir() / name
    return None


def open_browser(url: str) -> bool:
    """False when there is no screen to open a window on (e.g. over ssh)."""
    screen = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ssh = os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY")
    if not screen and (ssh or sys.platform.startswith("linux")):
        return False
    chrome = find_chrome()
    if chrome is None:
        return webbrowser.open(url)
    cmd, profile = chrome
    subprocess.Popen([*cmd, f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", f"--app={url}"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def compile_program(file: str, options: list[str]) -> tuple[int, Path | None]:
    """The exit status of the compile and where its recording is; None: it made
    none. Its diagnostics go to this terminal."""
    # -P: a module next to the program must not stand in for one of Python's.
    done = subprocess.run([sys.executable, "-P", "-m", "tpyc", "--inspect", file, *options],
                          stdout=subprocess.PIPE, text=True)
    status = 128 - done.returncode if done.returncode < 0 else done.returncode
    path = done.stdout.removesuffix("\n")
    if os.path.isfile(path):
        return status, Path(path)
    sys.stdout.write(done.stdout)
    return status, None


def bind(host: str, port: int | None, program: bytes, token: str | None) -> InspectServer:
    if port is not None:
        return InspectServer((host, port), program, token)
    try:
        return InspectServer((host, DEFAULT_PORT), program, token)
    except OSError:
        return InspectServer((host, 0), program, token)


def server_urls(srv: InspectServer) -> list[tuple[str, str]]:
    """Each address the page has, and from where it is reached."""
    host = srv.bind_host
    found = []
    if is_wildcard(host) or host in ("localhost", "127.0.0.1"):
        # Chrome keys an app window's saved place by host name, and never
        # finds it again under a dotted address.
        found.append(("localhost", "this machine"))
    if is_wildcard(host):
        found.append((socket.gethostname(), "other machines"))
    elif not found:
        found.append((f"[{host}]" if ":" in host else host, "--host"))
    query = f"?token={srv.token}" if srv.token is not None else ""
    return [(f"http://{name}:{srv.port}/{query}", where) for name, where in found]


def port_number(text: str) -> int:
    port = int(text)
    if not 0 <= port < 65536:
        raise ValueError
    return port


def parse_args(argv: list[str] | None) -> tuple[argparse.Namespace, list[str]]:
    """The options of this program, and those for tpyc."""
    ap = argparse.ArgumentParser(
        prog="tpy-inspect", allow_abbrev=False,
        usage="%(prog)s [--host H] [--port P] [--no-token] [--no-open] FILE [any tpyc option]",
        description="Compile FILE with `tpyc --inspect`, then serve a page with its modules, "
                    "functions, source and THIR.")
    ap.add_argument("file", metavar="FILE", help="the program's entry module")
    ap.add_argument("--host", default="0.0.0.0",
                    help="address to bind (default: all IPv4 ones of this machine; 127.0.0.1: reached "
                         "from this machine only, without a token)")
    ap.add_argument("--no-token", action="store_true",
                    help="let everyone who reaches the address see the page")
    ap.add_argument("--port", type=port_number, default=None,
                    help=f"port (default {DEFAULT_PORT}, else a free one)")
    ap.add_argument("--no-open", action="store_true", help="only print the address")
    return ap.parse_known_args(argv)


def main(argv: list[str] | None = None) -> int:
    args, options = parse_args(argv)
    try:
        status, path = compile_program(args.file, options)
    except KeyboardInterrupt:
        return 130
    if path is None:
        return status
    program = path.read_bytes()
    token = None if args.no_token or is_loopback(args.host) else secrets.token_urlsafe(18)
    try:
        srv = bind(args.host, args.port, program, token)
    except OSError as e:
        port = "" if args.port is None else f":{args.port}"
        print(f"tpy-inspect: cannot bind {args.host}{port}: {e}", file=sys.stderr)
        return 1
    urls = server_urls(srv)
    for url, where in urls:
        print(f"tpy-inspect: {url}  ({where})", file=sys.stderr)
    print("tpy-inspect: Ctrl+C to stop", file=sys.stderr)
    if not args.no_open:
        open_browser(urls[0][0])
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
