"""The server of tpy-inspect: Host check, token, read-only routes."""

from __future__ import annotations

import http.client
import socket
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from tpy_inspect import server

PROGRAM = b'{"schema": 1}'


def _serve(token: str | None) -> Iterator[server.InspectServer]:
    srv = server.InspectServer(("127.0.0.1", 0), PROGRAM, token)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def live() -> Iterator[server.InspectServer]:
    yield from _serve(None)


@pytest.fixture
def live_token() -> Iterator[server.InspectServer]:
    yield from _serve("s3cret-token")


def get(srv: server.InspectServer, path: str, host: str | None = None,
        method: str = "GET") -> tuple[http.client.HTTPResponse, bytes]:
    """`host`: "" for a request without one."""
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    conn.putrequest(method, path, skip_host=True)
    if host != "":
        conn.putheader("Host", host or f"127.0.0.1:{srv.port}")
    conn.endheaders()
    r = conn.getresponse()
    body = r.read()
    conn.close()
    return r, body


@pytest.mark.parametrize("header,ok", [
    ("127.0.0.1:8765", True),
    ("localhost:8765", True),
    ("LOCALHOST:8765", True),
    ("[::1]:8765", True),
    ("127.0.0.1:8766", False),          # another port
    ("127.0.0.1", False),               # no port: the scheme's default, 80
    ("evil.example:8765", False),       # a name rebound to 127.0.0.1
    ("localhost.evil.example:8765", False),
    ("10.0.0.5:8765", False),
    ("", False),
    (None, False),
    ("[::1:8765", False),
])
def test_host_check_loopback(header: str | None, ok: bool) -> None:
    assert server.host_allowed(header, "127.0.0.1", 8765) is ok


def test_host_check_default_port() -> None:
    assert server.host_allowed("localhost", "127.0.0.1", 80)
    assert server.host_allowed("127.0.0.1:80", "127.0.0.1", 80)
    assert not server.host_allowed("localhost", "127.0.0.1", 8080)


def test_host_check_specific_address() -> None:
    assert server.host_allowed("10.1.2.3:9000", "10.1.2.3", 9000)
    assert not server.host_allowed("10.1.2.4:9000", "10.1.2.3", 9000)
    assert not server.host_allowed("evil.example:9000", "10.1.2.3", 9000)


def test_host_check_wildcard() -> None:
    assert server.host_allowed("192.168.1.7:9000", "0.0.0.0", 9000)
    assert server.host_allowed(f"{socket.gethostname()}:9000", "0.0.0.0", 9000)
    assert not server.host_allowed("evil.example:9000", "0.0.0.0", 9000)
    assert not server.host_allowed("192.168.1.7:9001", "0.0.0.0", 9000)


@pytest.mark.parametrize("name", ["box", "Box.lan"])
def test_host_check_the_name_in_any_domain(name, monkeypatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: name)
    for host in ("box", "BOX", "box.lan", "box.some.network"):
        assert server.host_allowed(f"{host}:9000", "0.0.0.0", 9000), host
    for host in ("box2", "some.box", "evil.example"):
        assert not server.host_allowed(f"{host}:9000", "0.0.0.0", 9000), host


def test_no_name_is_looked_up(monkeypatch) -> None:
    for lookup in ("getfqdn", "gethostbyaddr", "gethostbyname"):
        monkeypatch.setattr(socket, lookup, None)
    srv = server.bind("0.0.0.0", 0, PROGRAM, None)
    srv.server_close()
    assert server.server_urls(srv)


@pytest.mark.parametrize("argv, said", [
    (["--port", "65536"], "argument --port: invalid port_number value: '65536'"), (["--host", "192.0.2.1"], "cannot bind 192.0.2.1: ")])
def test_an_address_that_cannot_be(argv, said, tmp_path, monkeypatch, capfd) -> None:
    _records(monkeypatch, tmp_path / "program.json")
    try:
        status = server.main(["--no-open", *argv, "x.py"])
    except SystemExit as e:
        status = e.code
    assert status and said in capfd.readouterr().err


def test_live_rejects_foreign_host(live) -> None:
    assert get(live, "/api/program", host=f"evil.example:{live.port}")[0].status == 421
    assert get(live, "/", host="")[0].status == 421
    assert get(live, "/api/program", host=f"localhost:{live.port}")[0].status == 200


def test_token(live_token) -> None:
    for path in ("/api/program", "/api/program?token=wrong", "/api/program?token="):
        r, body = get(live_token, path)
        assert r.status == 403 and PROGRAM not in body
    assert get(live_token, "/api/program?token=s3cret-token")[1] == PROGRAM
    # The page has nothing secret; and a cookie would go to every port of the host.
    for path in ("/?token=s3cret-token", "/app.js", "/app.css"):
        r, _ = get(live_token, path)
        assert r.status == 200 and r.getheader("Set-Cookie") is None


@pytest.fixture
def taken() -> Iterator[int]:
    with socket.create_server(("127.0.0.1", 0)) as s:
        yield s.getsockname()[1]


def test_a_free_port_when_the_default_one_is_taken(taken, monkeypatch) -> None:
    monkeypatch.setattr(server, "DEFAULT_PORT", taken)
    srv = server.bind("127.0.0.1", None, PROGRAM, None)
    srv.server_close()
    assert srv.port not in (0, taken)


def _records(monkeypatch, path: Path) -> None:
    path.write_bytes(PROGRAM)
    monkeypatch.setattr(server, "compile_program", lambda file, options: (0, path))


def test_a_port_that_was_asked_for_is_not_replaced(taken, tmp_path, monkeypatch, capfd) -> None:
    _records(monkeypatch, tmp_path / "program.json")
    monkeypatch.setattr(server.InspectServer, "serve_forever", lambda self: None)
    assert server.main(["--no-open", "--port", str(taken), "x.py"]) == 1
    assert f"cannot bind 0.0.0.0:{taken}" in capfd.readouterr().err


def test_a_later_recording_does_not_replace_the_one_served(tmp_path, monkeypatch) -> None:
    path = tmp_path / "program.json"
    _records(monkeypatch, path)
    serve, bodies = server.InspectServer.serve_forever, []

    def serve_once(srv: server.InspectServer) -> None:
        path.write_text("later")
        threading.Thread(target=serve, args=(srv,), daemon=True).start()
        bodies.append(get(srv, f"/api/program?token={srv.token}")[1])
        srv.shutdown()
    monkeypatch.setattr(server.InspectServer, "serve_forever", serve_once)
    assert server.main(["--no-open", "--port", "0", "x.py"]) == 0
    assert bodies == [PROGRAM]


@pytest.mark.parametrize("host, shown", [
    ("127.0.0.1", "localhost"), ("127.0.0.2", "127.0.0.2"), ("::1", "[::1]"), ("10.1.2.3", "10.1.2.3"), ("fd7a::1", "[fd7a::1]")])
def test_the_url_of_one_address(host, shown, monkeypatch) -> None:
    monkeypatch.setattr(server.InspectServer, "__init__", lambda self: None)
    srv = server.InspectServer()
    srv.bind_host, srv.server_address, srv.token = host, (host, 80), None
    assert [url for url, _ in server.server_urls(srv)] == [f"http://{shown}:80/"]
    srv.token = "t"
    assert [url for url, _ in server.server_urls(srv)] == [f"http://{shown}:80/?token=t"]


def _tpyc(tmp_path: Path, monkeypatch, does: str) -> None:
    script = tmp_path / "python"
    script.write_text(f"#!/bin/sh\n{does}\n")
    script.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(script))


def test_a_compile_that_is_killed(tmp_path, monkeypatch) -> None:
    _tpyc(tmp_path, monkeypatch, "kill -TERM $$")
    assert server.compile_program("x.py", []) == (128 + 15, None)


def test_only_a_path_alone_is_a_recording(tmp_path, monkeypatch, capsys) -> None:
    _tpyc(tmp_path, monkeypatch, "echo text; echo $0")
    assert server.compile_program("x.py", []) == (0, None)
    assert capsys.readouterr().out == f"text\n{tmp_path / 'python'}\n"
    _tpyc(tmp_path, monkeypatch, "echo $0")
    assert server.compile_program("x.py", []) == (0, tmp_path / "python")


def _printed(monkeypatch, tmp_path, capfd, *argv: str) -> tuple[server.InspectServer, list[str]]:
    """The server that `argv` starts, and the links it prints."""
    _records(monkeypatch, tmp_path / "program.json")
    monkeypatch.setattr(socket, "gethostname", lambda: "box")
    served = []
    monkeypatch.setattr(server.InspectServer, "serve_forever", lambda self: served.append(self))
    assert server.main(["--no-open", "--port", "0", *argv, "x.py"]) == 0
    return served[0], [x.split()[1] for x in capfd.readouterr().err.splitlines() if "http:" in x]


def test_every_way_to_reach_the_page_is_printed(monkeypatch, tmp_path, capfd) -> None:
    srv, links = _printed(monkeypatch, tmp_path, capfd)
    assert srv.token and links == [
        f"http://{host}:{srv.port}/?token={srv.token}"
        for host in ("localhost", "box")]


@pytest.mark.parametrize("argv, hosts", [
    (["--no-token"], ["localhost", "box"]),
    (["--host", "127.0.0.1"], ["localhost"]),
], ids=["not wanted", "this machine only"])
def test_no_token(argv, hosts, monkeypatch, tmp_path, capfd) -> None:
    srv, links = _printed(monkeypatch, tmp_path, capfd, *argv)
    assert srv.token is None and links == [f"http://{host}:{srv.port}/" for host in hosts]


def test_one_address_beyond_this_machine_has_a_token(tmp_path, monkeypatch) -> None:
    _records(monkeypatch, tmp_path / "program.json")
    tokens = []

    def no_server(host, port, program, token):
        tokens.append(token)
        raise OSError
    monkeypatch.setattr(server, "bind", no_server)
    for argv in (["--host", "10.1.2.3"], ["--host", "10.1.2.3", "--no-token"]):
        assert server.main([*argv, "x.py"]) == 1
    assert tokens[0] and tokens[1] is None


def test_routes(live) -> None:
    r, body = get(live, "/api/program")
    assert (r.status, body, r.getheader("Content-Type")) == (200, PROGRAM, "application/json")
    for path, ctype in (("/", "text/html"), ("/app.js", "text/javascript"),
                        ("/app.css", "text/css")):
        r, _ = get(live, path)
        assert r.status == 200 and (r.getheader("Content-Type") or "").startswith(ctype)
        assert "script-src 'self'" in (r.getheader("Content-Security-Policy") or "")


@pytest.mark.parametrize("path", ["/api/nope", "/server.py", "/../server.py", "/%2e%2e/server.py",
                                  "/static/app.js", "/app.js/../../server.py"])
def test_nothing_else_is_served(live, path: str) -> None:
    assert get(live, path)[0].status == 404


def test_read_only(live) -> None:
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        assert get(live, "/api/program", method=method)[0].status == 405
    r, body = get(live, "/api/program", method="HEAD")
    assert (r.status, body) == (200, b"")
