"""REPL unit tests (no C++ toolchain required).

The REPL writes each module's generated .hpp/.cpp to disk and hands the paths
to a build backend. The headers must land at exactly the path codegen baked
into the `#include` directives, or the build fails with "No such file".
"""
import errno
import readline
from pathlib import Path

import pytest

from . import get_lib_dir
from .compilation_context import activate_compiler
from .cpp_names import module_to_include_path
from .compiler import Compiler
from .repl import REPLSession, _load_history, _write_history
from .repl_backends import BackendResult, ClangReplBackend, REPLBackend, ReplBuildDeps
from .testing import is_refusal, needs_backend


def _lib_dirs():
    return [get_lib_dir() / "tpy"]


class _CapturingBackend(REPLBackend):
    """Records the paths the REPL wrote, succeeds without building C++."""

    def __init__(self):
        self.hpp_paths: list[Path] = []
        self.cpp_paths: list[Path] = []
        self.deps: ReplBuildDeps | None = None

    @property
    def name(self) -> str:
        return "capturing"

    def startup(self) -> None:
        pass

    def execute(self, all_hpp_code, all_cpp_code, all_hpp_paths, all_cpp_paths,
                deps=None):
        self.hpp_paths = list(all_hpp_paths)
        self.cpp_paths = list(all_cpp_paths)
        self.deps = deps
        return BackendResult(success=True)

    def cleanup(self) -> None:
        pass


def _run_line(source: str, *more_dirs: Path):
    session = REPLSession(lib_dirs=[*more_dirs, *_lib_dirs()])
    backend = _CapturingBackend()
    session._backend = backend
    success, output = session._try_compile_and_run(source, maybe_auto_print=False)
    return session, backend, success, output


@needs_backend
def test_repl_headers_written_where_codegen_includes_them():
    # Importing json pulls in cpp_namespace stdlib modules (e.g. tpy._typing ->
    # tpystd/typing/_typing.hpp). Regression guard: the REPL must write each
    # module header at the namespace-derived include path, not the name-derived
    # fallback -- otherwise the generated .cpp's #include can't find it.
    session, backend, success, output = _run_line("import json\n")
    assert success, output
    assert backend.hpp_paths, "backend received no header paths"

    written = {p.resolve() for p in backend.hpp_paths}
    # Every written header must exist on disk...
    for p in backend.hpp_paths:
        assert p.exists(), f"header not written: {p}"
    # ...and a cpp_namespace module must be present at its namespace path,
    # proving the include-path override (not the name fallback) was applied.
    typing_hpp = (session.temp_dir / "tpystd/typing/_typing.hpp").resolve()
    assert typing_hpp in written, (
        "tpy._typing header not at its namespace path; "
        f"written paths: {sorted(str(p) for p in written)}"
    )


def test_repl_should_accumulate_skips_bare_expressions():
    # A bare expression is a query the REPL auto-prints; it binds nothing and
    # must not be replayed into later compiles. A bare brace-init literal
    # replayed as a statement (`{1, 2, 3};`) is invalid C++ and used to poison
    # the whole session (every later input failed to build). Walrus is the
    # exception -- it binds a name that has to persist.
    session = REPLSession(lib_dirs=_lib_dirs())
    # Bare expressions: not accumulated. A call stays excluded even with a
    # nested walrus -- replaying its side effect is worse than losing the bind.
    for src in ("[1, 2, 3]", "{1, 2, 3}", "{1: 2}", "42", '"hi"', "x + 1",
                "print(x)", "xs.append(3)", "f((z := 3))"):
        assert session._should_accumulate(src) is False, src
    # Bindings / definitions: accumulated.
    for src in ("x = 5", "(y := 5)", "import math", "from math import sqrt",
                "def f(n: int) -> int:\n    return n"):
        assert session._should_accumulate(src) is True, src


def test_repl_bare_expression_does_not_poison_session():
    # End-to-end at the session level (no C++ build): an auto-printed bare
    # list literal must leave `accumulated_lines` untouched, while a real
    # assignment is remembered.
    session = REPLSession(lib_dirs=_lib_dirs())
    session._backend = _CapturingBackend()
    before = list(session.accumulated_lines)
    session._process_input("[1, 2, 3]")
    assert session.accumulated_lines == before, (
        "bare list literal was accumulated and would poison later inputs")
    session._process_input("z = 7")
    assert "z = 7" in session.accumulated_lines


def _assert_only_refused(success: bool, output: str) -> None:
    assert not success
    errors = [line for line in output.splitlines() if "error:" in line]
    assert errors and all(map(is_refusal, errors))


@needs_backend
def test_repl_module_alias_stays_bound(capsys):
    # A bare module name is no value to print; it names the module again in
    # the next input.
    session = REPLSession(lib_dirs=_lib_dirs())
    session._backend = _CapturingBackend()
    session._process_input("import math as m")
    err = capsys.readouterr().err
    assert "error" not in err, err
    session._process_input("m")
    assert "'m' is not a variable" in capsys.readouterr().err
    session._process_input("m.sqrt(4.0)")
    err = capsys.readouterr().err
    assert "error" not in err, err
    assert session.accumulated_lines[-1] == "import math as m"


def test_repl_reports_a_repeated_warning_once():
    # `get` is analyzed once per `@auto_readonly` clone, each warning at the
    # same line; distinct warnings on one line are all shown.
    _, _, success, output = _run_line(
        "from tpy import auto_readonly, int32\n"
        "class Reader:\n"
        "    n: int32\n"
        "    def __init__(self) -> None:\n"
        "        self.n = 1\n"
        "    @auto_readonly\n"
        "    def get(self) -> int32:\n"
        "        if self.n < 0:\n"
        "            raise ValueError('neg') from None\n"
        "        return self.n\n")
    assert output.count("from None") == 1, output
    _assert_only_refused(success, output)
    _, _, success, output = _run_line(
        "class P:\n"
        "    def __init__(self, n: int) -> None:\n"
        "        self.n = n\n"
        "class H:\n"
        "    t: tuple[P, P]\n"
        "    def __init__(self) -> None:\n"
        "        self.t = (P(0), P(0))\n"
        "def f(h: H, a: P, b: P) -> None:\n"
        "    h.t = (a, b)\n")
    assert [line for line in output.splitlines() if "warning" in line] == [
        f"repl:9: warning: copies P into field (tuple element {i}); use "
        f"copy() to make this explicit" for i in (0, 1)], output
    _assert_only_refused(success, output)


def test_repl_shows_a_generated_name_as_the_macro_calls_it(tmp_path):
    (tmp_path / "mac.py").write_text(
        '__tpy__ = {"mod": "macro"}\n'
        "from tpyc.macro_api import ast, call_macro\n"
        "@call_macro\n"
        "def lams(ctx, xs):\n"
        '    return ast.quote_expr("[(lambda: e) for e in X]", names={\n'
        '        "e": ast.fresh_tmp("e"), "X": xs.expr})\n')
    _, _, success, output = _run_line(
        "from typing import Callable\n"
        "from mac import lams\n"
        "from tpy import auto_readonly\n"
        "class C:\n"
        "    @auto_readonly\n"
        "    def f(self, xs: list[int]) -> None:\n"
        "        fs: list[Callable[[], int]] = lams(xs)\n", tmp_path)
    _assert_only_refused(success, output)
    # Each clone of the method has a name of its own for `e`.
    assert output.count("warning: 'e' is bound again") == 1
    assert "(in the expansion of call macro 'lams')" in output


@needs_backend
def test_repl_deps_carry_runtime_and_managed_third_party():
    # Regression guard for the REPL link gap: `from datetime import datetime`
    # needs the vendored Hinnant date sources (tz.cpp + date_shim.cpp) and the
    # always-linked runtime impls (os_impl.cpp etc.) on the link line -- the
    # REPL backend previously received neither and every managed-lib import
    # died with undefined references.
    session, backend, success, output = _run_line(
        "from datetime import datetime\n")
    assert success, output
    deps = backend.deps
    assert deps is not None, "backend received no build deps"
    runtime_names = {p.name for p in deps.runtime_sources}
    assert "os_impl.cpp" in runtime_names, runtime_names
    tp_names = {src.name for src, _flags in deps.third_party_sources}
    assert {"tz.cpp", "date_shim.cpp"} <= tp_names, tp_names
    # Shims must come via the third-party plan, never the always-linked set.
    assert not any(n.endswith("_shim.cpp") for n in runtime_names)


def test_repl_deps_re_pulls_pcre2():
    session, backend, success, output = _run_line("import re\n")
    assert success, output
    tp_names = {src.name for src, _flags in backend.deps.third_party_sources}
    assert "pcre2_match.c" in tp_names, tp_names
    # The plan's include dirs must ride along (pcre2 exports one).
    assert backend.deps.include_dirs, "pcre2 include dir missing from deps"


def test_repl_plan_cache_resolves_once_per_dep_set():
    # Two evals with the same third-party dep set must reuse the cached
    # build plan (a per-eval re-resolve would be a silent perf regression).
    session = REPLSession(lib_dirs=_lib_dirs())
    backend = _CapturingBackend()
    session._backend = backend
    success, output = session._try_compile_and_run(
        "import re\n", maybe_auto_print=False)
    assert success, output
    assert len(session._plan_cache) == 1
    plan_first = next(iter(session._plan_cache.values()))
    session.accumulated_lines.append("import re")
    success, output = session._try_compile_and_run(
        "x = 1\n", maybe_auto_print=False)
    assert success, output
    assert len(session._plan_cache) == 1, session._plan_cache.keys()
    assert next(iter(session._plan_cache.values())) is plan_first


def test_backend_support_objects_compile_once_and_in_order(monkeypatch, tmp_path):
    # _ensure_support_objects must invoke the compiler once per source per
    # session (identity-keyed cache) and return objects in runtime-then-
    # third-party order. No real toolchain: subprocess.run is stubbed.
    import subprocess as sp
    from .repl_backends import CompileBackend

    calls: list[str] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[-1])
        return sp.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("tpyc.repl_backends.subprocess.run", fake_run)
    # the config's target probe is not a support-object compile
    monkeypatch.setattr("tpyc.toolchain.compiler_dumpmachine", lambda compiler: "")
    backend = CompileBackend(["g++"], tmp_path, "repl")

    rt = tmp_path / "rt_impl.cpp"
    tp = tmp_path / "vendor.c"
    rt.write_text("// rt")
    tp.write_text("// tp")
    deps = ReplBuildDeps(runtime_sources=[rt],
                         third_party_sources=[(tp, ["-DX"])])

    objs1, err1 = backend._ensure_support_objects(deps)
    assert err1 == ""
    assert len(objs1) == 2 and len(calls) == 2
    assert objs1[0].endswith("rt_impl.o") and objs1[1].endswith("vendor.o")

    objs2, err2 = backend._ensure_support_objects(deps)
    assert err2 == ""
    assert objs2 == objs1
    assert len(calls) == 2, "support sources recompiled despite cache"

    # Touching a source (newer mtime) must trigger exactly one recompile.
    import os
    os.utime(rt, (rt.stat().st_atime, rt.stat().st_mtime + 10))
    objs3, err3 = backend._ensure_support_objects(deps)
    assert err3 == ""
    assert objs3 == objs1
    assert len(calls) == 3, "mtime change did not invalidate the cache"

    # Replaced with its old mtime kept (tar, `cp -p`): still a new source.
    old = rt.stat()
    staged = tmp_path / "rt_impl.staged"
    staged.write_text("// RT")
    os.utime(staged, ns=(old.st_atime_ns, old.st_mtime_ns))
    os.replace(staged, rt)
    objs4, err4 = backend._ensure_support_objects(deps)
    assert err4 == ""
    assert len(calls) == 4, "a back-dated replacement did not invalidate the cache"


@pytest.mark.parametrize("compiler", [["cxx"], ["cxx", "-Iinc"]])
def test_backend_build_steps_run_from_the_session_dir(monkeypatch, tmp_path, compiler):
    # Every compile, support compile and link goes through the one build-step
    # runner, with absolute paths even when the session dir was given
    # relative; rooted at the session dir unless the compiler carries the
    # user's own words (CppCompilerConfig.shares_build_dir).
    import os
    import subprocess as sp
    from .repl_backends import CompileBackend
    from .toolchain import FP_CONTRACT_OFF_FLAG

    runs: list[tuple[list[str], dict]] = []

    def fake_run(cmd, **kwargs):
        runs.append((cmd, kwargs))
        return sp.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("tpyc.repl_backends.subprocess.run", fake_run)
    monkeypatch.setattr("tpyc.toolchain.compiler_dumpmachine", lambda compiler: "")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "cxx").write_text("#!/bin/sh\n")
    (tmp_path / "bin" / "cxx").chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path / "bin"), os.environ["PATH"]]))
    for var in ("CPATH", "CPLUS_INCLUDE_PATH", "C_INCLUDE_PATH", "LIBRARY_PATH"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "session").mkdir()
    backend = CompileBackend(compiler, Path("session"), "repl")
    monkeypatch.setattr(backend, "_run_binary",
                        lambda t_build, build_cached: BackendResult(True))
    (tmp_path / "vendor").mkdir()
    rt = Path("vendor/rt_impl.cpp")
    tp = Path("vendor/lib.c")
    rt.write_text("// rt")
    tp.write_text("// tp")
    deps = ReplBuildDeps(runtime_sources=[rt], third_party_sources=[(tp, ["-DX"])],
                         include_dirs=[Path("vendor/include")])
    result = backend.execute(["// h"], ["// c"], [Path("session/repl.hpp")],
                             [Path("session/repl.cpp")], deps)
    assert result.success
    session = tmp_path / "session"
    # The two support sources compile in a pool, in either order.
    assert {cmd[-1] for cmd, _ in runs[:2]} == {
        str(tmp_path / "vendor" / "rt_impl.cpp"), str(tmp_path / "vendor" / "lib.c")}
    assert runs[2][0][-1] == str(session / "repl.cpp")
    assert "-c" not in runs[3][0], "the last step is the link"
    for cmd, kwargs in runs:
        if compiler == ["cxx"]:
            assert kwargs["cwd"] == session
            assert kwargs["env"]["CCACHE_BASEDIR"] == str(session)
        else:
            assert "cwd" not in kwargs and "env" not in kwargs
            assert cmd[:3] == ["cxx", "-Iinc", FP_CONTRACT_OFF_FLAG]
        assert all(os.path.isabs(arg) for arg in cmd if "/" in arg and not arg.startswith("-"))
    assert str(tmp_path / "vendor" / "include") in runs[2][0]


def test_repl_deps_plain_eval_has_no_third_party():
    # Inverse guard: an eval that imports no managed lib must not drag
    # vendored sources into the build (runtime impls are always linked,
    # matching the file-compile path).
    session, backend, success, output = _run_line("x = 5\n")
    assert success, output
    deps = backend.deps
    assert deps is not None
    assert deps.third_party_sources == [], deps.third_party_sources
    assert {p.name for p in deps.runtime_sources} >= {"os_impl.cpp"}


@needs_backend
def test_repl_written_paths_match_include_path_map():
    # Stronger invariant: for every compiled module, the written header path
    # equals module_to_include_path() resolved under the active compiler --
    # the exact mapping codegen uses to emit the #include line. The REPL
    # appends a noop line to force a main(); mirror that so module discovery
    # matches.
    session, backend, success, output = _run_line("import json\n")
    assert success, output

    written_rel = {p.resolve().relative_to(session.temp_dir.resolve())
                   for p in backend.hpp_paths}
    compiler = Compiler.from_source(
        "import json\n0  # repl-noop", "repl", lib_dirs=session.lib_dirs
    )
    compiler.compile()
    with activate_compiler(compiler):
        expected = {Path(module_to_include_path(name)) for name in compiler.modules}
    assert expected <= written_rel, (
        f"missing headers: {sorted(str(p) for p in expected - written_rel)}"
    )


@needs_backend
def test_repl_writes_inline_generator_bodies_beside_the_header():
    # A module's non-template generator bodies live in `<mod>_inl.hpp`, which
    # the generated .cpp includes by the header's own path. The REPL writes
    # its own files, so it has to write that one too -- itertools has such a
    # generator, and its .cpp is unbuildable without the bodies.
    session, backend, success, output = _run_line(
        "import itertools\nfor n in itertools.count():\n    break\n")
    assert success, output

    inl = (session.temp_dir / "tpystd/itertools_inl.hpp").resolve()
    assert inl.exists(), (
        "itertools inline-body header not written; wrote: "
        f"{sorted(str(p) for p in backend.hpp_paths)}"
    )
    assert "__next__" in inl.read_text()



@needs_backend
def test_repl_writes_the_cycle_forward_headers(tmp_path):
    # Each member of an import cycle includes its peers' `<mod>_fwd.hpp`;
    # the REPL writes its own files, so it writes those too.
    (tmp_path / "cyc_a.py").write_text(
        "import cyc_b\ndef fa() -> int:\n    return cyc_b.fb()\n")
    (tmp_path / "cyc_b.py").write_text(
        "import cyc_a\ndef fb() -> int:\n    return 7\n")
    session = REPLSession(lib_dirs=[tmp_path, *_lib_dirs()])
    session._backend = _CapturingBackend()
    success, output = session._try_compile_and_run("import cyc_a\ncyc_a.fa()\n",
                                                   maybe_auto_print=False)
    assert success, output
    for name in ("cyc_a", "cyc_b"):
        assert (session.temp_dir / f"{name}_fwd.hpp").exists(), name


def test_setup_readline_survives_unparseable_history(monkeypatch, tmp_path):
    # editline (uv-managed CPython 3.13+, macOS) raises EINVAL on a history
    # file GNU readline wrote; the REPL must start with that history loaded
    # line by line, not die before its first prompt.
    registered: list[tuple] = []
    monkeypatch.setattr("tpyc.repl.Path.home", lambda: tmp_path)
    (tmp_path / ".tpyc_history").write_text("x = 1\nprint(x)\n")
    session = REPLSession(lib_dirs=_lib_dirs())

    def refuse(path):
        raise OSError(errno.EINVAL, "Invalid argument")

    monkeypatch.setattr("tpyc.repl.readline.read_history_file", refuse)
    monkeypatch.setattr("tpyc.repl.atexit.register",
                        lambda *a: registered.append(a))
    readline.clear_history()
    try:
        session._setup_readline()
        assert readline.get_history_item(readline.get_current_history_length()) == "print(x)"
    finally:
        readline.clear_history()
        session.cleanup()
    assert any(len(a) > 1 and a[1] == tmp_path / ".tpyc_history"
               for a in registered)


def test_load_history_reads_editline_file_under_gnu_readline(monkeypatch, tmp_path):
    # GNU readline would take editline's header and octal escapes literally.
    path = tmp_path / ".tpyc_history"
    path.write_text("_HiStOrY_V2_\nx\\040=\\0401\nprint(x)\n")
    monkeypatch.setattr("tpyc.repl.readline.backend", "readline", raising=False)
    readline.clear_history()
    try:
        _load_history(path)
        n = readline.get_current_history_length()
        assert [readline.get_history_item(i) for i in range(1, n + 1)] == ["x = 1", "print(x)"]
    finally:
        readline.clear_history()


def test_write_history_swallows_unwritable_path(tmp_path):
    _write_history(tmp_path / "missing-dir" / ".tpyc_history")


def test_clang_repl_scans_skip_native_module_init_decls(tmp_path):
    # A native module's init is declared in its own namespace ahead of the
    # module's; both scans must read the module's namespace, not that one.
    cpp = "\n".join([
        '#include "repl.hpp"',
        "",
        "namespace tpynative::n { void __tpy_init(); }",
        "",
        "namespace tpyapp::repl {",
        "",
        "void f() {",
        "    ::tpy::print(2);",
        "}",
        "",
        "void __tpy_init() {",
        "    static bool initialized = false;",
        "    if (initialized) return;",
        "    initialized = true;",
        "",
        "    ::tpynative::n::__tpy_init();",
        "    if (true) {",
        "        ::tpy::print(1);",
        "    }",
        "}",
        "",
        "} // namespace tpyapp::repl",
    ])
    backend = ClangReplBackend("clang-repl", tmp_path, "repl")
    assert backend._extract_init_body(cpp) == [
        "::tpynative::n::__tpy_init();",
        "if (true) { ::tpy::print(1); }",
    ]
    assert backend._extract_namespace_body(cpp) == [
        "void f() {\n::tpy::print(2);\n}",
    ]


def test_clang_repl_does_not_fuse_float_operations(monkeypatch, tmp_path):
    # clang-repl is not a compiler command, so it takes the flag on its own
    # argument list.
    commands: list[list[str]] = []

    class Started(Exception):
        pass

    def fake_popen(cmd, **kwargs):
        commands.append(cmd)
        raise Started

    monkeypatch.setattr("tpyc.repl_backends.subprocess.Popen", fake_popen)
    with pytest.raises(Started):
        ClangReplBackend("clang-repl", tmp_path, "repl").startup(silent=True)
    assert "-Xcc=-ffp-contract=off" in commands[0]
