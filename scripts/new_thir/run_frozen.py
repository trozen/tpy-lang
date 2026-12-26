#!/usr/bin/env python3
"""Judge the frozen checkpoint tests of the new pipeline (tests/new_thir_checkpoint.json).

    uv run python scripts/new_thir/run_frozen.py [-k TEXT] [-j N] [--results FILE]

Each test under 'runs' is compiled by this checkout's `tpyc -o`, built from the
sources.cmake that writes, with address and undefined-behavior checks, and run
in an empty directory. Each test under 'refused' must stop with the same errors
on the same lines. What the runner does not recognise is never "right".

Verdicts, the worst first where several apply:
  tool failure           no answer: tpyc crashed or printed something unknown, a
                         step ran out of time or was killed, ...
  does not build         tpyc refuses the program, or its C++ does not build
  memory or UB error     a sanitizer reported something, whatever the output was
  wrong                  output, exit status, panic text or stderr differ, or a
                         program that must be refused is not
  diagnostics differ     the rest is right, but errors or warnings are not the
                         ones the test expects
  right                  everything as the test expects

No expected file of a test holds its exit status, nor the stderr of a program
that ends normally: tests/new_thir_today.json holds both, as today's compiler
gives them, for the tests where they are not 0 and empty. --write-today makes it.

Verdicts about the program are kept in the shared tpyc cache, keyed on
everything they depend on, so a run that was stopped continues where it was.

Exit status: 0 when every selected test is right, 1 when one is not, 2 when
nothing was judged, 130 when the run was interrupted.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import pytest

if __name__ == "__main__":
    # The checkout stays as it is; `tool_env` says the same to tpyc.
    sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[2]
# What the compiler of this checkout is imported from.
COMPILER_PATH = [str(REPO), *(str(p.parent) for p in sorted(REPO.glob("packages/*/pyproject.toml")))]
# tests/ first: the checkout has a conftest.py of its own.
sys.path[:0] = [str(REPO / "tests"), *COMPILER_PATH]

import conftest as harness  # noqa: E402
from tpyc.toolchain import _derive_c_compiler, compiler_binary_identity, shared_cache_root  # noqa: E402

CHECKPOINT = REPO / "tests" / "new_thir_checkpoint.json"
TODAY = REPO / "tests" / "new_thir_today.json"

RIGHT = "right"
DIAGNOSTICS = "diagnostics differ"
WRONG = "wrong"
MEMORY = "memory or UB error"
NO_BUILD = "does not build"
TOOL = "tool failure"
VERDICTS = (RIGHT, DIAGNOSTICS, WRONG, MEMORY, NO_BUILD, TOOL)

SANITIZE_FLAGS = ("-O1", "-g1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                  "-D_GLIBCXX_SANITIZE_VECTOR=1", "-w")
SANITIZER_OPTIONS = {
    "ASAN_OPTIONS": "detect_leaks=0:detect_stack_use_after_return=1",
    "UBSAN_OPTIONS": "print_stacktrace=1",
}
# Everything in the checkout that a verdict depends on beside the test.
SOURCES = ("tpyc", "packages", "lib", "runtime/cpp", "pyproject.toml", "uv.lock",
           "tests/conftest.py", "scripts/new_thir/run_frozen.py")
# The tools and the programs see these variables of the caller and no other.
PASSED_VARIABLES = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LD_LIBRARY_PATH", "XDG_CACHE_HOME",
                    "TPYC_SHARED_CACHE_DIR", "CCACHE_DIR")
SPARE_DISK_BYTES = 1 << 30
EVIDENCE_LINES = 12


@dataclass(frozen=True)
class FrozenTest:
    name: str
    case_dir: Path
    refused: bool
    digest: str
    status: int = 0
    stderr: str = ""


@dataclass(frozen=True)
class Settings:
    tpyc: tuple[str, ...] = (sys.executable, "-m", "tpyc.cli")
    tool_limit: float = 900
    run_limit: float = 120


@dataclass
class Result:
    verdict: str
    reason: str = ""
    evidence: str = ""
    seconds: float = 0
    # False for an answer that something other than the program may have caused.
    lasting: bool = True
    # How the program ended, when it did.
    status: int | None = None
    stderr: str = ""


class StepTimeout(Exception):
    pass


class Stopped(Exception):
    """The run was interrupted: the test at hand gets no verdict."""


class Running:
    """The process groups at work, so that an interrupt ends them."""

    def __init__(self) -> None:
        self.groups: set[int] = set()
        self.stopping = False

    def started(self, group: int) -> None:
        self.groups.add(group)
        if self.stopping:
            harness.kill_group(group)

    def stop(self, *_signal: object) -> None:
        self.stopping = True
        for group in list(self.groups):
            harness.kill_group(group)

    def run(self, cmd: list[str], *, cwd: Path, env: dict[str, str], timeout: float,
            stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        if self.stopping:
            raise Stopped
        own: list[int] = []

        def on_start(group: int) -> None:
            own.append(group)
            self.started(group)

        try:
            return harness.run_in_group(cmd, cwd=cwd, env=env, stdin=stdin, timeout=timeout, on_start=on_start)
        finally:
            self.groups.difference_update(own)
            if self.stopping:
                raise Stopped


running = Running()


def digest_of(case_dir: Path) -> str:
    """The digest the checkpoint file describes in its own 'about'."""
    files = [p for p in (case_dir / "src").rglob("*")
             if p.is_file() and not {"__pycache__", "__tpyc__"} & set(p.relative_to(case_dir).parts)]
    files += [p for name in ("output.txt", "panic.txt", "diag.txt")
              if (p := case_dir / "expected" / name).exists()]
    h = hashlib.sha256()
    for path in sorted(files, key=str):
        h.update(str(path.relative_to(case_dir)).encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def load_tests(checkpoint: Path, today: Path, cases_dir: Path, needles: list[str]) -> list[FrozenTest]:
    listed = json.loads(checkpoint.read_text())
    ends = json.loads(today.read_text())["tests"] if today.exists() else {}
    return [FrozenTest(name, cases_dir / name, kind == "refused", digest, **ends.get(name, {}))
            for kind in ("runs", "refused") for name, digest in listed[kind].items()
            if not needles or any(n in name for n in needles)]


def changed_tests(tests: list[FrozenTest]) -> list[str]:
    return [t.name for t in tests if digest_of(t.case_dir) != t.digest]


def first_lines(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(line[:300] for line in lines[:EVIDENCE_LINES])


def tool_env() -> dict[str, str]:
    env = {name: os.environ[name] for name in PASSED_VARIABLES if name in os.environ}
    return {**env, "LC_ALL": "C.UTF-8", "PYTHONPATH": os.pathsep.join(COMPILER_PATH), "PYTHONDONTWRITEBYTECODE": "1"}


def run_step(cmd: list[str], cwd: Path, env: dict[str, str], deadline: float) -> tuple[int, str, str]:
    try:
        ran = running.run(cmd, cwd=cwd, env=env, timeout=max(1.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        raise StepTimeout(f"{' '.join(cmd[:4])} ... ran out of time") from None
    return ran.returncode, ran.stdout.decode(errors="replace"), ran.stderr.decode(errors="replace")


_DIAGNOSTIC_RE = re.compile(r"^(?:\S+?: )?(error|warning): |^Parse (error): ")


@dataclass
class Diagnostics:
    errors: list[str]
    warnings: list[str]
    unknown: str


def read_diagnostics(text: str) -> Diagnostics:
    """What tpyc printed, each diagnostic with its continuation lines."""
    entries: list[tuple[str, str]] = []
    unknown: list[str] = []
    for line in text.splitlines():
        head = _DIAGNOSTIC_RE.match(line)
        if head:
            entries.append((head[1] or head[2], line))
        elif entries:
            entries[-1] = (entries[-1][0], entries[-1][1] + "\n" + line)
        elif line.strip():
            unknown.append(line)
    return Diagnostics([e for level, e in entries if level == "error"],
                       [e for level, e in entries if level == "warning"], "\n".join(unknown))


def list_difference(got: list[str], expected: list[str]) -> str:
    """Compared without order: tpyc prints the warnings it finds late after
    the others, the tests' diag.txt has them in source order."""
    missing, extra = Counter(expected) - Counter(got), Counter(got) - Counter(expected)
    return "\n".join([f"missing: {d}" for d in missing.elements()]
                     + [f"not expected: {d}" for d in extra.elements()])


def text_or_none(data: bytes) -> str | None:
    try:
        return harness.program_text(data)
    except UnicodeDecodeError:
        return None


def expected_text(test: FrozenTest, name: str) -> str | None:
    path = test.case_dir / "expected" / name
    return path.read_text() if path.exists() else None


def cmake_lists(generated: Path, case_dir: Path) -> str:
    """A project over the generated sources.cmake plus the test's own C++."""
    def quoted(paths: list[Path]) -> str:
        return " ".join(f'"{p}"' for p in paths)
    own = harness.find_extra_src_files(case_dir)
    includes = harness.find_extra_include_dirs(case_dir)
    forced = " ".join(f'"$<$<COMPILE_LANGUAGE:CXX>:SHELL:-include \\"{p}\\">"'
                      for p in harness.find_force_includes(case_dir))
    return f"""cmake_minimum_required(VERSION 3.20)
project(frozen C CXX)
include("{generated / 'sources.cmake'}")
add_executable(app ${{TPYC_SOURCES}} {quoted(own)})
target_include_directories(app PRIVATE ${{TPYC_INCLUDE_DIRS}} {quoted(includes)})
target_compile_definitions(app PRIVATE ${{TPYC_COMPILE_DEFINITIONS}})
target_compile_options(app PRIVATE {forced})
target_link_libraries(app PRIVATE ${{TPYC_LIBRARIES}})
set_target_properties(app PROPERTIES CXX_STANDARD ${{TPYC_CXX_STANDARD}} CXX_STANDARD_REQUIRED ON)
"""


# A located error or a failed link. Any other failed build (a compiler that
# was killed, a full disk) says nothing about the program.
_BUILD_ERROR_RE = re.compile(
    r"^.*:\d+: (?:error: |fatal error: .*: No such file or directory).*"
    r"|^.*(?:undefined reference to|undefined symbol: |multiple definition of|duplicate symbol: |cannot find -l).*",
    re.MULTILINE)


def build(generated: Path, work: Path, case_dir: Path, deadline: float) -> tuple[Path | None, Result | None]:
    config = harness.CPP_CONFIG
    (work / "CMakeLists.txt").write_text(cmake_lists(generated, case_dir))
    # Every test compiles the same library modules in a directory of its own;
    # with paths taken relative to it, ccache builds each of them once.
    env = {**tool_env(), "CCACHE_BASEDIR": str(work), "CCACHE_NOHASHDIR": "1",
           "CCACHE_SLOPPINESS": "include_file_mtime,include_file_ctime"}
    configure = ["cmake", "-S", str(work), "-B", str(work / "build")]
    for language, compiler in (("C", _derive_c_compiler(config.compiler)), ("CXX", config.compiler)):
        configure += [f"-DCMAKE_{language}_COMPILER={compiler[0]}",
                      f"-DCMAKE_{language}_FLAGS={' '.join([*compiler[1:], *SANITIZE_FLAGS])}"]
        if config.ccache:
            configure.append(f"-DCMAKE_{language}_COMPILER_LAUNCHER=ccache")
    code, out, err = run_step(configure, work, env, deadline)
    if code:
        return None, Result(TOOL, "cmake could not configure the build", first_lines(err or out))
    code, out, err = run_step(["cmake", "--build", str(work / "build"), "--parallel", "1"], work, env, deadline)
    if code:
        errors = [m[0] for m in _BUILD_ERROR_RE.finditer(out + err)]
        if not errors:
            return None, Result(TOOL, "the build stopped without an error of the C++", first_lines(err or out))
        return None, Result(NO_BUILD, "the C++ does not build", first_lines("\n".join(errors)))
    return work / "build" / "app", None


def judge_run(binary: Path, work: Path, test: FrozenTest, diagnostics: str, settings: Settings) -> Result:
    """Run the program and compare how it ends with what the test expects.
    `diagnostics`: how those of tpyc differ from the expected ones."""
    reports = work / "reports"
    reports.mkdir()
    env = {**tool_env(), **{name: f"{options}:log_path='{reports / name}'"
                            for name, options in SANITIZER_OPTIONS.items()}}
    stdin = (harness.case_stdin(test.case_dir / "src") or "").encode()
    ran: subprocess.CompletedProcess[bytes] | None = None
    with harness._scratch_cwd() as cwd:
        try:
            ran = running.run([str(binary)], cwd=cwd, env=env, stdin=stdin, timeout=settings.run_limit)
            raw_out, raw_err = ran.stdout, ran.stderr
        except subprocess.TimeoutExpired as exc:
            raw_out, raw_err = exc.stdout or b"", exc.stderr or b""

    panic = expected_text(test, "panic.txt")
    want_err = test.stderr if panic is None else panic
    out, err = text_or_none(raw_out), text_or_none(raw_err)
    shown_err = raw_err.decode(errors="replace")

    def result(verdict: str, reason: str = "", evidence: str = "", lasting: bool = True) -> Result:
        return Result(verdict, reason, first_lines(evidence), lasting=lasting,
                      status=ran.returncode if ran else None, stderr=shown_err)

    report = "\n".join(p.read_text(errors="replace") for p in sorted(reports.iterdir()))
    # Beside AddressSanitizer, GCC's UBSan ignores log_path and writes to
    # stderr, after whatever the program left on the line.
    if err != want_err and (undefined := shown_err.find("runtime error: ")) >= 0:
        report += shown_err[shown_err.rfind("\n", 0, undefined) + 1:]
    if report.strip():
        kinds = [a or u for a, u in re.findall(r"AddressSanitizer: ([\w-]+)|runtime error: (.*)", report)]
        known = bool(kinds) and "out-of-memory" not in kinds
        return result(MEMORY, "; ".join(dict.fromkeys(kinds)) or "unknown report", report, lasting=known)
    if ran is None:
        return result(WRONG, "did not finish", shown_err, lasting=False)
    if ran.returncode != test.status:
        return result(WRONG, f"exit status {ran.returncode}, expected {test.status}", shown_err,
                      lasting=ran.returncode != -signal.SIGKILL)
    for what, got, want in (("panic text" if panic is not None else "stderr", err, want_err),
                            ("output", out, expected_text(test, "output.txt") or "")):
        if got is None:
            return result(WRONG, f"{what} is not text", (raw_out + raw_err).decode(errors="replace"))
        if got != want:
            return result(WRONG, f"{what} differs", harness._format_unified_diff(want, got, "expected", "actual"))
    if diagnostics:
        return result(DIAGNOSTICS, "", diagnostics)
    return result(RIGHT)


def judge(test: FrozenTest, settings: Settings, work: Path) -> Result:
    deadline = time.monotonic() + settings.tool_limit
    options = harness.load_case_options(test.case_dir)
    unknown = set(options) - {"default_int", "snapshot_lib_modules"}
    if unknown:
        return Result(TOOL, f"options.json keys this runner does not pass on: {', '.join(sorted(unknown))}")
    [(_, _, main_src)] = harness._discover_from_dirs([test.case_dir])
    generated = work / "gen"
    # From the source directory, so that tpyc names files as diag.txt does.
    code, out, err = run_step(
        [*settings.tpyc, main_src.name, "-q", "-o", str(generated),
         "--default-int", harness.get_case_default_int(test.case_dir)],
        main_src.parent, tool_env(), deadline)

    got, want = read_diagnostics(err), read_diagnostics(expected_text(test, "diag.txt") or "")
    if want.unknown:
        return Result(TOOL, "diag.txt holds what this runner does not know", first_lines(want.unknown))
    if out.strip() or got.unknown or code != (1 if got.errors else 0):
        return Result(TOOL, f"tpyc ended with exit status {code} and output this runner does not know",
                      first_lines(got.unknown or out or err))
    if test.refused:
        if not got.errors:
            return Result(WRONG, "not refused", first_lines("\n".join(want.errors)))
        # tpyc drops the warnings when an error stops it: none may be new,
        # but the expected ones may be missing.
        new = Counter(got.warnings) - Counter(want.warnings)
        if diff := list_difference(got.errors + list(new.elements()), want.errors):
            return Result(DIAGNOSTICS, "refused with another error", first_lines(diff))
        return Result(RIGHT)
    if got.errors:
        return Result(NO_BUILD, "tpyc refuses it", first_lines("\n".join(got.errors)))
    binary, failed = build(generated, work, test.case_dir, deadline)
    if failed is not None:
        return failed
    assert binary is not None
    return judge_run(binary, work, test, list_difference(got.warnings, want.errors + want.warnings), settings)


@functools.cache
def source_hash(root: Path) -> str:
    files: list[Path] = []
    for name in SOURCES:
        path = root / name
        files += [path] if path.is_file() else [
            p for p in sorted(path.rglob("*"))
            if p.is_file() and not {"__pycache__", "__tpyc__"} & set(p.relative_to(root).parts)]
    return harness.hash_files(files, root)


def cache_key(test: FrozenTest, settings: Settings, root: Path = REPO) -> str:
    """Everything a verdict depends on."""
    cxx = harness.CPP_CONFIG.compiler
    tools = [(cmd, compiler_binary_identity(cmd)) for cmd in (cxx, _derive_c_compiler(cxx), ["cmake"])]
    parts = (source_hash(root), dataclasses.astuple(dataclasses.replace(test, case_dir=Path())), settings,
             harness.load_case_options(test.case_dir), tools, sys.version, SANITIZE_FLAGS, SANITIZER_OPTIONS,
             tool_env())
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def cache_file(test: FrozenTest, settings: Settings) -> Path:
    return shared_cache_root() / "new-thir-frozen" / f"{cache_key(test, settings)}.json"


def read_cached(path: Path) -> Result | None:
    try:
        return Result(**json.loads(path.read_text()))
    except (OSError, ValueError, TypeError):
        return None


def write_cached(path: Path, result: Result) -> None:
    # Losing the entry costs a second judging, never this verdict.
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(f".{os.getpid()}.tmp")
        partial.write_text(json.dumps(dataclasses.asdict(result)))
        partial.replace(path)


@contextlib.contextmanager
def work_dir(test: FrozenTest, keep: Path | None) -> Iterator[Path]:
    if keep is None:
        with tempfile.TemporaryDirectory(prefix="tpy-frozen-", ignore_cleanup_errors=True) as d:
            yield Path(d).resolve()
    else:
        keep.mkdir(parents=True, exist_ok=True)
        yield Path(tempfile.mkdtemp(prefix=test.name.replace("/", ".") + ".", dir=keep)).resolve()


def verdict(test: FrozenTest, settings: Settings, keep: Path | None = None) -> Result:
    """The verdict on one test, from the cache when it is there."""
    started = time.monotonic()
    cached: Path | None = None
    try:
        cached = cache_file(test, settings)
        if keep is None and (known := read_cached(cached)) is not None:
            return known
        with work_dir(test, keep) as work:
            result = judge(test, settings, work)
            if result.verdict != RIGHT and shutil.disk_usage(work).free < SPARE_DISK_BYTES:
                result.lasting = False
    except Stopped:
        raise
    except StepTimeout as exc:
        result = Result(TOOL, str(exc))
    except (Exception, pytest.fail.Exception) as exc:
        result = Result(TOOL, f"{type(exc).__name__}: {exc}")
    result.seconds = round(time.monotonic() - started, 1)
    result.lasting = result.lasting and result.verdict != TOOL
    if result.lasting and cached is not None:
        write_cached(cached, result)
    return result


def judge_all(tests: list[FrozenTest], settings: Settings, jobs: int,
              keep: Path | None) -> tuple[dict[str, Result], bool]:
    """The verdicts, and whether every test got one: an interrupt ends what is
    running and starts no other."""
    results: dict[str, Result] = {}
    running.stopping = False
    source_hash(REPO)  # computed here once, not by every thread
    previous = {s: signal.signal(s, running.stop) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        with ThreadPoolExecutor(jobs) as pool:
            futures = {pool.submit(verdict, t, settings, keep): t for t in tests}
            for future in as_completed(futures):
                try:
                    result = future.result()
                except Stopped:
                    continue
                name = futures[future].name
                results[name] = result
                if result.verdict != RIGHT:
                    print(f"{result.verdict.upper()}  {name}: {result.reason}")
                    print("".join(f"    {line}\n" for line in result.evidence.splitlines()), flush=True)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return results, len(results) == len(tests)


def report(tests: list[FrozenTest], results: dict[str, Result]) -> dict:
    counts = {kind: Counter(results[t.name].verdict for t in tests
                            if t.name in results and t.refused == (kind == "refused"))
              for kind in ("runs", "refused")}
    return {
        "compiler": harness.CPP_CONFIG.compiler,
        "flags": SANITIZE_FLAGS,
        "counts": counts,
        "tests": {t.name: {"kind": "refused" if t.refused else "runs", **dataclasses.asdict(results[t.name])}
                  for t in tests if t.name in results},
    }


def write_today(path: Path, tests: list[FrozenTest], results: dict[str, Result]) -> None:
    """Record how the programs ended, where no expected file says it. Not of
    a program with a report, nor of one that fails where the test expects no
    panic or the other way round: that is a finding, not an expectation."""
    ends: dict[str, dict] = {}
    for test in tests:
        result = results[test.name]
        if result.status is None:
            continue
        panics = expected_text(test, "panic.txt") is not None
        if result.verdict == MEMORY or panics != (result.status != 0):
            print(f"not recorded: {test.name}")
            continue
        end: dict = {"status": result.status} if result.status else {}
        if result.stderr and not panics:
            end["stderr"] = result.stderr
        if end:
            ends[test.name] = end
    path.write_text(json.dumps({
        "about": [
            "How the programs of tests/new_thir_checkpoint.json end where no expected file says it: the exit status",
            "when it is not 0, and the stderr of a program that does not panic. Made once from the compiler the new",
            "pipeline replaces, by scripts/new_thir/run_frozen.py --write-today.",
        ],
        "tests": ends,
    }, indent=1) + "\n")
    print(f"{path}: {len(ends)} tests")


def job_count(text: str) -> int:
    if (jobs := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return jobs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge the frozen checkpoint tests of the new pipeline.")
    parser.add_argument("-k", action="append", default=[], metavar="TEXT",
                        help="only the tests whose name contains TEXT (repeatable: any of them)")
    parser.add_argument("-j", type=job_count, default=4, metavar="N", help="tests judged at a time (default 4)")
    parser.add_argument("--results", type=Path, metavar="FILE", help="write the verdicts here as JSON")
    parser.add_argument("--tool-limit", type=float, default=Settings.tool_limit, metavar="S",
                        help="seconds for compiling and building one test (default %(default)s)")
    parser.add_argument("--run-limit", type=float, default=Settings.run_limit, metavar="S",
                        help="seconds for running one test's program (default %(default)s)")
    parser.add_argument("--keep", type=Path, metavar="DIR",
                        help="judge again, whatever is cached, and leave the build directories in DIR")
    parser.add_argument("--checkpoint", type=Path, default=CHECKPOINT, metavar="FILE", help="the list of tests")
    parser.add_argument("--cases", type=Path, default=harness.CASES_DIR, metavar="DIR", help="where the tests are")
    parser.add_argument("--today", type=Path, default=TODAY, metavar="FILE",
                        help="exit statuses and stderr that no expected file holds")
    parser.add_argument("--write-today", action="store_true",
                        help="write that file from this run; judge again to compare with it")
    args = parser.parse_args(argv)
    for path in (args.results, args.keep):
        if path is not None and path.resolve().is_relative_to(REPO):
            parser.error(f"{path} is inside the repository")
    if args.write_today and args.k:
        parser.error("--write-today needs every test, not a selection")

    tests = load_tests(args.checkpoint, args.today, args.cases.resolve(), args.k)
    if not tests:
        print("no test selected", file=sys.stderr)
        return 2
    if changed := changed_tests(tests):
        print("changed since the list was frozen, nothing judged:", *changed, sep="\n  ", file=sys.stderr)
        return 2
    settings = Settings(tool_limit=args.tool_limit, run_limit=args.run_limit)
    results, complete = judge_all(tests, settings, args.j, args.keep)
    summary = report(tests, results)
    for kind, counts in summary["counts"].items():
        if counts:
            print(f"{kind}: " + ", ".join(f"{counts[v]} {v}" for v in VERDICTS if counts[v]))
    if not complete:
        print(f"interrupted: {len(results)} of {len(tests)} tests have a verdict")
    if args.results:
        args.results.write_text(json.dumps(summary, indent=1) + "\n")
    if not complete:
        return 130
    if args.write_today:
        write_today(args.today, tests, results)
    return 0 if all(r.verdict == RIGHT for r in results.values()) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
