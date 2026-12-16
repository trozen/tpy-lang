"""Unit tests for the nightly-CI orchestrator (ci/nightly/nightly.py) and its
GitHub Actions side (gha.py): report logic (parse_junit + format_report),
the per-config script builders, the backend dispatch / self-disable gate, and
the Actions matrix and report. The real docker/ssh/email
plumbing is validated end-to-end by `nightly.py --smoke`; these cover the
decisions an unattended night makes about what to run and report."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
_NIGHTLY_PATH = _REPO / "ci" / "nightly" / "nightly.py"
_spec = importlib.util.spec_from_file_location("tpy_nightly", _NIGHTLY_PATH)
nightly = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nightly)

def _configs() -> list[dict]:
    return json.loads(
        (_NIGHTLY_PATH.parent / "configs.json").read_text())["configs"]


_JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
<testsuite name="pytest" errors="1" failures="2" skipped="3" tests="10">
<testcase classname="tests.test_case" name="test_case[cases/stdlib/re_basic]">
  <failure message="boom">trace</failure></testcase>
<testcase classname="tests.test_case" name="test_case[cases/async/future_basic]">
  <failure message="boom">trace</failure></testcase>
<testcase classname="tests.test_case" name="test_case[cases/x/y]">
  <error message="err">trace</error></testcase>
<testcase classname="tests.test_case" name="test_ok"/>
</testsuite>
</testsuites>
"""


def test_parse_junit_counts_and_failing_names(tmp_path: Path) -> None:
    junit = tmp_path / "junit.xml"
    junit.write_text(_JUNIT)
    res = nightly.ConfigResult(name="cfg")
    nightly.parse_junit(junit, res)
    assert (res.failed, res.errors, res.skipped, res.passed) == (2, 1, 3, 4)
    assert len(res.failing_tests) == 3
    assert any("re_basic" in t for t in res.failing_tests)


def test_format_report_failure_and_tags() -> None:
    ok = nightly.ConfigResult(name="zig", status="pass", passed=5, duration_s=60)
    bad = nightly.ConfigResult(
        name="sysdeps", status="test-failures", passed=1, failed=2,
        duration_s=120, log_path="/logs/sysdeps.log",
        failing_tests=["tests.test_case::test_case[cases/stdlib/re_basic]"])
    subject, body = nightly.format_report([ok, bad], "abc1234",
                                          smoke=False, pull_failed=False)
    assert "FAIL 1/2" in subject and "abc1234" in subject
    assert "re_basic" in body and "/logs/sysdeps.log" in body

    subject2, body2 = nightly.format_report([ok], "abc1234",
                                            smoke=True, pull_failed=True)
    assert "[smoke]" in subject2 and "git pull FAILED" in subject2
    assert "STALE" in body2


def test_format_report_truncates_long_failure_lists() -> None:
    cap = nightly.MAX_FAILING_TESTS_IN_EMAIL
    bad = nightly.ConfigResult(
        name="cfg", status="test-failures", failed=cap + 5,
        failing_tests=[f"tests.test_case::t{i}" for i in range(cap + 5)])
    _, body = nightly.format_report([bad], "abc1234",
                                    smoke=False, pull_failed=False)
    assert "... and 5 more" in body
    assert f"t{cap + 4}" not in body


def test_container_script_toolchain_vs_cpython_axis() -> None:
    """A C++-toolchain row forces exec and skips cpy; a CPython-version row
    runs --no-exec (comp + cpy), never --force-exec (they conflict), and
    carries no --cxx (it needs no C++ toolchain)."""
    tool = nightly.container_script(
        {"name": "2404-gcc13", "cxx": "gcc-13"}, smoke=False)
    assert "--cxx=gcc-13" in tool
    assert "--force-exec" in tool and "--no-cpy" in tool
    assert "--no-exec" not in tool

    ver = nightly.container_script(
        {"name": "cpy-3.13", "cpython": "3.13"}, smoke=False)
    assert "--no-exec" in ver
    assert "--force-exec" not in ver and "--no-cpy" not in ver
    assert "--cxx" not in ver


def test_remote_script_native_full_run() -> None:
    """The ssh/native remote script runs the FULL suite -- --force-exec, no
    --cxx (auto-detect the host clang), no --no-cpy (the host's CPython parity
    is the point) -- with rootless uv on PATH and junit written above the
    synced repo (so rsync --delete never touches it)."""
    s = nightly.remote_script(
        {"name": "macos-native",
         "ssh": {"host": "tpy-nightly-mac", "workdir": "tpy-nightly-work"}},
        smoke=False)
    assert "--force-exec" in s
    assert "--junitxml=../junit-macos-native.xml" in s
    assert "--cxx" not in s and "--no-cpy" not in s
    assert ".local/bin" in s and "uv run pytest" in s
    # The smoke arm adds the -k slice.
    smoked = nightly.remote_script(
        {"name": "macos-native",
         "ssh": {"host": "tpy-nightly-mac", "workdir": "tpy-nightly-work"}},
        smoke=True)
    assert "-k" in smoked and nightly.SMOKE_FILTER in smoked


def test_ssh_unreachable_self_disables(monkeypatch, tmp_path: Path) -> None:
    """Best-effort contract: an unreachable ssh host self-disables to
    'unavailable' (ok, never red) -- like the requires-missing gate, so a
    Mac that's off never turns the nightly red."""
    cfg = {"name": "macos-native", "ssh": {"host": "x", "workdir": "w"}}
    monkeypatch.setattr(nightly, "_ssh_reachable", lambda host: False)
    res = nightly.run_config(cfg, tmp_path, tmp_path, timeout=1,
                             smoke=False, refresh=False)
    assert res.status == "unavailable" and res.ok
    assert "unreachable" in res.detail
    monkeypatch.setattr(nightly, "_ssh_reachable", lambda host: True)
    assert nightly._config_unavailable(cfg) is None


def test_run_config_dispatch_and_row_timeout(monkeypatch,
                                             tmp_path: Path) -> None:
    """run_config routes ssh rows to _run_ssh and others to _run_docker, and
    a per-row `timeout` overrides the session default."""
    calls: dict = {}

    def fake_docker(cfg, src, out, smoke, refresh, log, timeout):
        calls.update(backend="docker", timeout=timeout)
        return 0

    def fake_ssh(cfg, src, out, smoke, log, timeout):
        calls.update(backend="ssh", timeout=timeout)
        return 0

    monkeypatch.setattr(nightly, "_run_docker", fake_docker)
    monkeypatch.setattr(nightly, "_run_ssh", fake_ssh)
    monkeypatch.setattr(nightly, "_ssh_reachable", lambda host: True)

    nightly.run_config({"name": "d", "cxx": "gcc"}, tmp_path, tmp_path,
                       timeout=999, smoke=False, refresh=False)
    assert calls == {"backend": "docker", "timeout": 999}

    calls.clear()
    nightly.run_config({"name": "m", "ssh": {"host": "x", "workdir": "w"},
                        "timeout": 42},
                       tmp_path, tmp_path, timeout=999, smoke=False,
                       refresh=False)
    assert calls == {"backend": "ssh", "timeout": 42}


def test_unavailable_config_short_circuits(tmp_path: Path) -> None:
    """A config whose `requires` path is missing self-disables before any
    docker interaction: status 'unavailable', counted ok (not red), named
    in the report body with its missing path."""
    cfg = {"name": "macos-arm64",
           "requires": [str(tmp_path / "osxcross" / "bin" / "oa64-clang++")]}
    res = nightly.run_config(cfg, tmp_path, tmp_path, timeout=1,
                             smoke=False, refresh=False)
    assert res.status == "unavailable" and res.ok
    assert "oa64-clang++" in res.detail

    ok = nightly.ConfigResult(name="2404-gcc13", status="pass", passed=5)
    subject, body = nightly.format_report([ok, res], "abc1234",
                                          smoke=False, pull_failed=False)
    assert "OK" in subject                      # unavailable is not a FAIL
    assert "unavailable" in body
    assert "activates once installed" in body


def test_container_script_no_exec_row_is_front_end_only() -> None:
    """A `no_exec` row runs comp only: --no-exec (so never --force-exec, which
    conflicts), --no-cpy, no --cxx -- and its pytest_args ride through
    verbatim. No committed row opts in today; the key stays supported so a
    front-end-only row can be added without touching the runner."""
    s = nightly.container_script(
        {"name": "front-end-only", "no_exec": True,
         "pytest_args": ["-k", "hello"]}, smoke=False)
    assert "--no-exec" in s and "--no-cpy" in s and "-k hello" in s
    assert "--force-exec" not in s and "--cxx" not in s


def test_configs_json_rows_keep_their_phase_selection() -> None:
    """Regression guard for the `no_exec` generalization: every committed row
    still gets exactly the flags it got before the key existed -- comp+cpy for
    the CPython axis, forced build+run for everything else, and comp-only for
    rows that opt in explicitly."""
    for cfg in _configs():
        if "ssh" in cfg or cfg.get("script"):
            continue
        s = nightly.container_script(cfg, smoke=False)
        if cfg.get("cpython"):
            expect = {"--no-exec"}
        elif cfg.get("no_exec"):
            expect = {"--no-exec", "--no-cpy"}
        else:
            expect = {"--force-exec", "--no-cpy"}
        got = {f for f in ("--no-exec", "--no-cpy", "--force-exec") if f in s}
        assert got == expect, f"{cfg['name']}: {got} != {expect}"
        assert ("--no-fork-compile" in s) == bool(cfg.get("in_process")), \
            cfg["name"]


def test_exactly_one_row_compiles_in_process() -> None:
    """The user's compile path (no forked compiles) is tested every night by
    one row; the rest fork, which keeps them inside the job time cap."""
    rows = [c["name"] for c in _configs() if c.get("in_process")]
    assert len(rows) == 1, rows


def test_script_row_runs_its_command_instead_of_the_suite() -> None:
    """A `script` row replaces the pytest invocation entirely (it has no junit)
    while keeping the container setup -- repo copy + `uv sync` -- so the command
    runs against the row's own synced venv."""
    s = nightly.container_script(
        {"name": "ratchet", "script": "uv run python tool.py --max-thing 3"},
        smoke=False)
    assert "uv run python tool.py --max-thing 3" in s
    assert "uv run pytest" not in s
    assert "uv sync" in s and "cp -r /repo /work" in s


def test_script_row_verdict_comes_from_the_exit_code(monkeypatch,
                                                     tmp_path: Path) -> None:
    """The ratchet's teeth: a script row with no junit is red when the command
    exits non-zero and green when it exits 0. Without this the row could run
    every night and never be able to fail."""
    cfg = {"name": "ratchet", "script": "true"}
    for rc, expect_ok in ((0, True), (1, False)):
        monkeypatch.setattr(
            nightly, "_run_docker",
            lambda c, s, o, sm, r, l, t, _rc=rc: _rc)
        res = nightly.run_config(cfg, tmp_path, tmp_path, timeout=1,
                                 smoke=False, refresh=False)
        assert res.ok is expect_ok, (rc, res.status, res.detail)
    assert res.status == "test-failures" and "exited 1" in res.detail
    # ... and a red row is named in the report, not silently tallied.
    _subject, body = nightly.format_report([res], "abc1234", smoke=False,
                                           pull_failed=False)
    assert "ratchet" in body and "exited 1" in body


def _capture_run_logged(monkeypatch) -> list[tuple[list[str], str | None]]:
    calls: list[tuple[list[str], str | None]] = []

    def fake_run_logged(cmd, log_file, timeout=None, script=None):
        calls.append((list(cmd), script))
        return 0

    monkeypatch.setattr(nightly, "run_logged", fake_run_logged)
    return calls


def test_docker_backend_keeps_the_suite_command_out_of_argv(
        monkeypatch, tmp_path: Path) -> None:
    """The suite script travels over stdin. The host-visible argv of the
    docker client must never contain it: a `pkill -f pytest` from another
    session matched the old `bash -c '... uv run pytest ...'` client and its
    proxied SIGTERM killed the container mid-run."""
    calls = _capture_run_logged(monkeypatch)
    monkeypatch.setattr(nightly, "build_image", lambda cfg, refresh, log: "img")
    monkeypatch.setattr(nightly.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0))
    cfg = {"name": "2404-gcc13", "cxx": "gcc-13"}
    # Mount paths land in argv, and pytest's own tmp root is named after it.
    src, out = Path("/nightly/src"), Path("/nightly/out")
    nightly._run_docker(cfg, src, out, smoke=False, refresh=False,
                        log_file=tmp_path / "log", timeout=10)
    [(cmd, script)] = calls
    assert "pytest" not in " ".join(cmd) and "-i" in cmd
    assert script is not None and "uv run pytest" in script
    assert cmd[-3:] == ["bash", "-c", nightly.STDIN_SCRIPT_SHELL]
    assert cmd[cmd.index("--cgroup-parent") + 1] == "user.slice"  # low priority


def test_ssh_backend_keeps_the_suite_command_out_of_argv(
        monkeypatch, tmp_path: Path) -> None:
    """Same guard for the native-host row: the ssh client's argv carries only
    the stdin-reading shell, the script itself goes over stdin."""
    calls = _capture_run_logged(monkeypatch)
    monkeypatch.setattr(nightly.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0))
    cfg = {"name": "macos-native",
           "ssh": {"host": "tpy-nightly-mac", "workdir": "w"}}
    nightly._run_ssh(cfg, tmp_path, tmp_path, smoke=False,
                     log_file=tmp_path / "log", timeout=10)
    [(rsync_cmd, rsync_script), (ssh_cmd, script)] = calls
    assert rsync_cmd[0] == "rsync" and rsync_script is None
    assert ssh_cmd[0] == "ssh" and "pytest" not in " ".join(ssh_cmd)
    assert script is not None and "uv run pytest" in script


def test_run_logged_feeds_the_script_on_stdin_and_logs_it(
        tmp_path: Path) -> None:
    """The stdin-reading shell sees the WHOLE script before running any of
    it (a script line that reads stdin can't eat the lines after it), and
    the log keeps the script readable next to the command."""
    log = tmp_path / "log"
    script = "read -r first_line_of_stdin || true\necho ran-to-the-end"
    rc = nightly.run_logged(["sh", "-c", nightly.STDIN_SCRIPT_SHELL], log,
                            script=script)
    assert rc == 0
    text = log.read_text()
    assert "ran-to-the-end" in text and "<<'EOF'" in text and script in text


_gha_spec = importlib.util.spec_from_file_location(
    "tpy_nightly_gha", _NIGHTLY_PATH.parent / "gha.py")
gha = importlib.util.module_from_spec(_gha_spec)
_gha_spec.loader.exec_module(gha)


def test_gha_matrix_maps_every_runnable_row() -> None:
    """GitHub runs the same rows and phases as the local runner: containers
    for the Linux rows, the hosted macOS runner (Apple clang pinned) for the
    ssh row, and nothing for a host-installed toolchain like osxcross."""
    configs = _configs()
    m = gha.matrix(configs, set(), smoke=False)
    linux = {r["name"]: r for r in m["linux"]}
    hosted = {c["name"] for c in configs
              if not (c.get("platform") or c.get("requires") or c.get("mounts"))}
    assert set(linux) == hosted
    # the ssh backend's native run, with the hosted image's clang pinned,
    # split in two jobs to stay under the job cap
    assert [r["name"] for r in m["macos"]] == ["macos-native-1of2", "macos-native-2of2"]
    for i, mac in enumerate(m["macos"], 1):
        assert mac["runner"] == "macos-15"
        assert mac["config"] == "macos-native"
        assert mac["command"] == "uv run pytest " + " ".join(
            nightly.native_pytest_args(False, f"junit-macos-native-{i}of2.xml",
                                       cxx="clang") + [f"--shard={i}/2"])
    for c in configs:
        row = linux.get(c["name"])
        if row is None:
            continue
        assert row["container"] == c["base_image"]
        # the same phase selection as the docker backend
        assert row["command"] == "uv run pytest " + " ".join(
            nightly.suite_pytest_args(c, False, f"junit-{c['name']}.xml"))
        assert ("lld" in row["apt"].split()) == (not c.get("cpython"))
        env = row["env"].splitlines()
        if c.get("cpython"):
            assert env[:2] == [f"UV_PYTHON={c['cpython']}", "UV_PYTHON_DOWNLOADS=automatic"]
        else:
            # the distro Python is the base image's axis, never a managed one
            assert env[:2] == ["UV_PYTHON=/usr/bin/python3", "UV_PYTHON_DOWNLOADS=never"]


def test_gha_matrix_script_and_env_rows() -> None:
    """A script row runs its script verbatim and is judged by its exit code;
    a row's own env entries ride along after the interpreter pins."""
    cfg = {"name": "lint", "base_image": "ubuntu:24.04", "script": "make lint",
           "env": ["FOO=1"]}
    [row] = gha.matrix([cfg], set(), smoke=False)["linux"]
    assert row["command"] == "make lint" and row["script"] is True
    assert row["env"].splitlines()[-1] == "FOO=1"


def test_gha_cli_rejects_rows_it_cannot_run(tmp_path: Path) -> None:
    """Naming a row the hosted runners cannot run (osxcross) or one that does
    not exist is an error, not an empty -- and therefore green -- matrix."""
    gha_py = str(_NIGHTLY_PATH.parent / "gha.py")
    for rows in ("macos-arm64", "nosuch"):
        r = subprocess.run([sys.executable, gha_py, "matrix", "--rows", rows],
                           capture_output=True, text=True)
        assert r.returncode == 2 and rows in r.stderr
    empty = json.dumps({"linux": [], "macos": []})
    r = subprocess.run([sys.executable, gha_py, "report", str(tmp_path),
                        "--matrix", empty], capture_output=True, text=True)
    assert r.returncode == 1


def test_gha_matrix_row_filter_and_smoke() -> None:
    m = gha.matrix(_configs(), {"zig", "macos-native"}, smoke=True)
    assert [r["name"] for r in m["linux"]] == ["zig"]
    assert m["linux"][0]["uv_sync"] == "--extra bundled"
    assert all("-k" in r["command"] for r in m["linux"] + m["macos"])


def test_gha_report_verdicts(tmp_path: Path) -> None:
    """A row is green only with a clean junit AND a zero exit; a missing
    result (job died or was cancelled) is an error, never a silent pass."""
    (tmp_path / "junit-green.xml").write_text(
        '<testsuites><testsuite tests="2" failures="0" errors="0" skipped="0"'
        ' time="60"><testcase name="a"/><testcase name="b"/></testsuite>'
        '</testsuites>')
    (tmp_path / "exit-green.txt").write_text("0\n")
    (tmp_path / "junit-red.xml").write_text(_JUNIT)
    (tmp_path / "exit-red.txt").write_text("1\n")
    (tmp_path / "junit-crashed.xml").write_text(
        '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase name="a"/></testsuite></testsuites>')
    (tmp_path / "exit-crashed.txt").write_text("3\n")
    rows = {"linux": [{"name": n, "script": False}
                      for n in ("green", "red", "crashed", "missing")],
            "macos": []}
    text, green = gha.report(tmp_path, rows, smoke=False, rev="abc")
    assert not green
    status = {r.name: r.status for r in
              (gha.row_result(tmp_path, n, False)
               for n in ("green", "red", "crashed", "missing"))}
    assert status == {"green": "pass", "red": "test-failures",
                      "crashed": "error", "missing": "error"}
    assert "FAIL 3/4" in text and "re_basic" in text
    only_green = {"linux": [{"name": "green", "script": False}], "macos": []}
    assert gha.report(tmp_path, only_green, smoke=False, rev="abc")[1]
    assert not gha.report(tmp_path, {"linux": [], "macos": []}, smoke=False, rev="abc")[1]


def test_gha_verdicts_match_the_local_runner(tmp_path: Path) -> None:
    """Both runners judge a row through nightly.suite_verdict: a script row by
    its exit code, a truncated junit as one red row (not a crashed report)."""
    (tmp_path / "exit-script-ok.txt").write_text("0\n")
    (tmp_path / "exit-script-bad.txt").write_text("3\n")
    (tmp_path / "junit-truncated.xml").write_text("<testsuites><testsuite")
    (tmp_path / "exit-truncated.txt").write_text("1\n")
    (tmp_path / "junit-no-exit.xml").write_text(_JUNIT)
    cases = {"script-ok": (True, "pass"), "script-bad": (True, "test-failures"),
             "script-died": (True, "error"), "truncated": (False, "error"),
             "no-exit": (False, "test-failures")}
    for name, (script, want) in cases.items():
        assert gha.row_result(tmp_path, name, script).status == want, name
    assert "junit parse failed" in gha.row_result(tmp_path, "truncated", False).detail


def test_smoke_run_does_not_shard() -> None:
    """A smoke slice is minutes long: one job per row, whatever gha_shards says."""
    m = gha.matrix(_configs(), {"macos-native"}, smoke=True)
    assert [r["name"] for r in m["macos"]] == ["macos-native"]
    assert "--shard" not in m["macos"][0]["command"]


REPO = Path(__file__).resolve().parent.parent


def _collect(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-n", "0",
         "-p", "no:cacheprovider", *args],
        cwd=REPO, capture_output=True, text=True)


def _ids(out: str) -> set[str]:
    return {line for line in out.splitlines() if "::" in line}


def test_shards_partition_the_tests() -> None:
    """The slices are disjoint and cover every test -- also for a run of
    tpyc/ alone, which never loads tests/conftest.py."""
    target = "tpyc/mir/test_arguments.py"
    every = _ids(_collect(target).stdout)
    parts = [_ids(_collect(target, f"--shard={i}/2").stdout) for i in (1, 2)]
    assert len(every) >= 2 and all(parts)
    assert parts[0] | parts[1] == every and not parts[0] & parts[1]
    for bad in ("3/2", "x", ""):
        assert _collect(target, f"--shard={bad}").returncode == 4, bad


def test_retry_plan() -> None:
    """A job that never got a runner is re-run; one that ran keeps its
    result; the report, red only because rows are missing, does not count."""
    def job(i, name, concl="failure", runner=""):
        return {"id": i, "name": name, "conclusion": concl, "runner_name": runner}
    ran = job(3, "2404-gcc13", runner="GitHub Actions 7")
    both_mac = [job(1, "macos-native-1of2"), job(2, "macos-native-2of2"),
                job(9, gha.REPORT_JOB, runner="GitHub Actions 8")]
    assert gha.retry_plan(both_mac) == "failed"
    assert gha.retry_plan(both_mac + [ran]) == "1"
    assert gha.retry_plan([ran, job(9, gha.REPORT_JOB, runner="x")]) == ""
    assert gha.retry_plan([job(4, "zig", "success", "x")]) == ""
    # the name it leaves out is the report job's
    wf = (REPO / ".github/workflows/nightly.yml").read_text()
    assert f"\n  {gha.REPORT_JOB}:\n" in wf


def test_gha_shards_must_be_positive() -> None:
    cfg = {"name": "r", "gha_shards": 0}
    with pytest.raises(ValueError):
        gha.shards(cfg, smoke=False)
