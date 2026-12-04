"""
TurboPython CLI

Two entry points share this module:

  tpy   -- user-facing runner (default: run script, or REPL with no args)
  tpyc  -- compiler (default: emit .hpp/.cpp)

Both accept the same flags; only the default action differs.

Usage (tpy -- runner):
    tpy                        # Start interactive REPL (auto-detect backend)
    tpy input.py               # Run the program
    tpy -c "print(1 + 2)"      # Run an inline snippet
    tpy -b input.py            # Compile and build binary (no run)
    tpy --dump-code input.py   # Print generated C++ to stdout

Usage (tpyc -- compiler):
    tpyc input.py                # Compile to C++ in __tpyc__/
    tpyc input.py -o out/        # Compile to C++ in out/
    tpyc input.py --build        # Compile to C++ and build binary
    tpyc input.py --exec         # Compile, build, and run
    tpyc input.py -x -- a b      # Run with program args (sys.argv[1:] = ["a","b"])
    tpyc --exec <<EOF            # Read from stdin, build, and run
    tpyc --dump-code <<EOF       # Print generated C++ to stdout
    tpyc --repl                  # Start interactive REPL (auto-detect backend)
    tpyc --repl --cxx gcc        # Force gcc backend
    tpyc --repl file.py          # Load file then start REPL
    tpyc --repl -v               # REPL with timing
    tpyc --repl -vv              # REPL with timing + generated C++

For tpyc, program arguments for --exec must be passed after `--` so tpyc's
own options can appear in any position (e.g. `tpyc foo.py -o out/ -x`).
"""

from __future__ import annotations
import argparse
from concurrent.futures import as_completed
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .build.third_party import ThirdPartyBuildPlan
    from .codegen_cpp.context import CodeGenContext
    from .compiler import Compiler, CompiledModule

# Only light modules at top level: the build cache's warm path (unchanged
# inputs -> exec the recorded binary) must not pay the compiler machinery's
# ~250ms import cost. Everything heavy (parse/sema/codegen/compiler,
# frontend plugins) is imported inside _run_cli_in after the warm-path check.
from . import (
    __version__, DEFAULT_INT_CHOICES, get_git_commit, get_runtime_dir,
    get_lib_dir, get_docs_dir,
)
from .toolchain import (
    CompilerNotFoundError, ToolchainUnsupportedError, CppCompilerConfig,
    list_compilers, shared_pch, set_pch_ccache_sloppiness, sweep_shared_cache_best_effort,
    build_step_cwd, compile_pool, run_build_step,
)


def _fmt_ms(seconds: float) -> str:
    """Format seconds as a human-readable duration."""
    ms = seconds * 1000
    if ms < 1000:
        return f"{ms:.0f}ms"
    return f"{ms / 1000:.1f}s"


def _run_program(argv: list[str]) -> int:
    """Wait for a native program and return its shell-compatible exit status."""
    prev_sigint = signal.getsignal(signal.SIGINT)
    if prev_sigint != signal.SIG_IGN:
        # Callable handlers reset on exec; SIG_IGN would make the child
        # ignore Ctrl-C too. Preserve an intentionally inherited SIG_IGN.
        signal.signal(signal.SIGINT, lambda signum, frame: None)
    try:
        result = subprocess.run(argv)
    finally:
        signal.signal(signal.SIGINT, prev_sigint)
    return 128 - result.returncode if result.returncode < 0 else result.returncode


def _print_info(prog_name: str) -> None:
    """Print compiler version, paths, and environment info."""
    commit = get_git_commit()
    print(f"{prog_name} {__version__} ({commit})")
    print()

    # Paths
    pkg_dir = Path(__file__).parent
    lib_dir = get_lib_dir()
    runtime_dir = get_runtime_dir()
    docs_dir = get_docs_dir()
    print(f"compiler:  {pkg_dir}")
    print(f"lib:       {lib_dir / 'tpy'}")
    print(f"runtime:   {runtime_dir}")
    print(f"docs:      {docs_dir}")
    print()

    # C++ compiler
    try:
        config = CppCompilerConfig.from_env(cxx="auto")
        cxx_desc = config.compiler_name
        if config.ccache:
            cxx_desc += " + ccache"
        print(f"cxx:       {cxx_desc} ({' '.join(config.compiler)})")
    except CompilerNotFoundError:
        print("cxx:       not found")
    except ToolchainUnsupportedError:
        print("cxx:       found but unsupported (C++23 required; "
              "see `tpy --cxx list`)")
    print()

    # Python
    print(f"python:    {sys.version.split()[0]} ({sys.executable})")


class ProgressPrinter:
    """Prints build progress lines to stderr."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled

    def _write(self, msg: str) -> None:
        if not self.enabled:
            return
        sys.stderr.write(msg)
        sys.stderr.flush()

    @staticmethod
    def _module_path(name: str) -> str:
        """Convert dot-separated module name to path format."""
        return name.replace('.', '/')

    def header(self, config: CppCompilerConfig | None = None,
               variant: str = "release", n_jobs: int = 1) -> None:
        if not self.enabled:
            return
        if config is not None:
            cxx = config.compiler_name
            if config.ccache:
                cxx += " + ccache"
            job_s = "job" if n_jobs == 1 else "jobs"
            sys.stderr.write(f"TurboPython v{__version__} ({cxx}, {variant}, {n_jobs} {job_s})\n")
        else:
            sys.stderr.write(f"TurboPython v{__version__}\n")
        sys.stderr.flush()

    def analyzed(self, user_modules: list[str], n_stdlib: int,
                 n_warnings: int, elapsed: float) -> None:
        n_total = len(user_modules) + n_stdlib
        self._write(f"  analyzed {n_total} modules ({_fmt_ms(elapsed)})\n")
        for i, name in enumerate(user_modules):
            is_last = i == len(user_modules) - 1
            suffix = f" (+ {n_stdlib} stdlib)\n" if is_last and n_stdlib else "\n"
            self._write(f"    {self._module_path(name)}.py{suffix}")
        if n_warnings:
            w = "warning" if n_warnings == 1 else "warnings"
            self._write(f"    {n_warnings} {w}\n")

    def pch(self, elapsed: float) -> None:
        if elapsed >= 0.1:
            self._write(f"  precompiled tpy.hpp ({_fmt_ms(elapsed)})\n")

    def translated(self, name: str, elapsed: float) -> None:
        self._write(f"  translated {self._module_path(name)}.py ({_fmt_ms(elapsed)})\n")

    def compiled(self, name: str, elapsed: float) -> None:
        self._write(f"  compiled {name} ({_fmt_ms(elapsed)})\n")

    def linked(self, name: str, elapsed: float) -> None:
        self._write(f"  linked {name} ({_fmt_ms(elapsed)})\n")

    def separator(self) -> None:
        self._write("-- \n")

    def summary(self, n_modules: int,
                t_compile: float, t_codegen: float, t_build: float) -> None:
        if not self.enabled:
            return
        total = t_compile + t_codegen + t_build
        sys.stderr.write(
            f"{n_modules} modules compiled in {_fmt_ms(total)}"
            f" (py {_fmt_ms(t_compile)}, codegen {_fmt_ms(t_codegen)},"
            f" build {_fmt_ms(t_build)})\n"
        )
        sys.stderr.flush()


def _timed_run(cmd: list[str], cwd: Path | None,
               ) -> tuple[subprocess.CompletedProcess[str], float]:
    """Run a build step and return (result, elapsed_seconds)."""
    t = time.monotonic()
    r = run_build_step(cmd, cwd)
    return r, time.monotonic() - t


def get_module_name(input_path: Path,
                    extra_extensions: frozenset[str] = frozenset()) -> str:
    """Get module name from source file (e.g., hello.py -> hello).

    `extra_extensions` lets frontend-plugin source files (e.g. `.pas`)
    contribute additional strippable suffixes.
    """
    name = input_path.name
    if name.endswith(".py"):
        return name[:-3]
    for ext in extra_extensions:
        if name.endswith(ext):
            return name[: -len(ext)]
    return name


def _build_frontend_registry(plugin_specs: list[str],
                             dsl_opts: list[str]) -> FrontendRegistry | None:
    """Load plugins listed on the command line and return a registry.

    Two-phase: resolve each plugin's class (so we learn its `name`
    ClassVar without running `__init__`), route `--dsl-opt` values to
    each plugin's options dict, *then* instantiate with the routed
    dict. Plugins that validate required options in `__init__` see
    the real values on the first call; reassigning `self.options`
    after construction wouldn't trigger that path. Returns None when
    no plugins were requested.
    """
    from .frontend_plugin import (
        FrontendPluginError, FrontendRegistry, resolve_plugin_class,
        route_dsl_opts,
    )
    if not plugin_specs:
        if dsl_opts:
            from .diagnostics import Diagnostic, DiagnosticLevel
            raise FrontendPluginError(Diagnostic(
                level=DiagnosticLevel.ERROR,
                message=("--dsl-opt requires at least one --dsl-plugin"),
            ))
        return None
    plugin_classes = [resolve_plugin_class(spec) for spec in plugin_specs]
    routed = route_dsl_opts(dsl_opts, [cls.name for cls in plugin_classes])
    registry = FrontendRegistry()
    for cls in plugin_classes:
        registry.register(cls(routed.get(cls.name, {})))
    return registry


def _split_tpyc_argv(argv: list[str]) -> tuple[list[str], list[str]]:
    """Split tpyc argv on the first `--` separator.

    Returns (compiler_argv, script_args). Only the first `--` is honored; any
    later `--` tokens are preserved as literal program args.

    Raises ValueError if `--` is the first token (nothing for tpyc to parse).
    """
    if "--" not in argv:
        return argv, []
    i = argv.index("--")
    if i == 0 and argv[1:]:
        raise ValueError("input file must appear before '--'")
    return argv[:i], argv[i + 1:]


class _VersionAction(argparse.Action):
    """`--version` with the git commit resolved only when requested --
    `get_git_commit` shells out to `git describe` in dev checkouts, which
    would otherwise tax every run (the warm path in particular)."""

    def __call__(self, parser, namespace, values, option_string=None):
        print(f"{parser.prog} {__version__} ({get_git_commit()})")
        parser.exit()


def _build_variant(args: argparse.Namespace) -> str:
    """Name of the build flavor: keys the per-variant output dir and the
    whole-run cache manifest, so the two never clobber."""
    return "debug" if args.debug else "release"


def _opt_flags(args: argparse.Namespace) -> list[str]:
    """C++ optimization flags per variant. The default carries no -DNDEBUG:
    the runtime's NDEBUG-gated checks (dead frame slots, storage lifecycle)
    stay on, since eliding them must be a named opt-in. They are not all free
    at -O3; see the TODO.md generator-frame perf entry.

    The release build says -g0 because zig emits debug info even at -O3:
    its object cache (or ccache) would otherwise hand a second program an
    object whose debug info names the first program's build dir. g++ and
    clang emit none without -g, so all release builds agree."""
    return ["-g", "-O0"] if args.debug else ["-g0", "-O3"]


# The managed third-party libraries, each with a `--<name>` mode flag. A
# literal rather than the registry's names, so the warm build-cache path does
# not import the build layer; a unit test pins it to the registry.
THIRD_PARTY_LIBS: tuple[str, ...] = ("pcre2", "mbedtls", "date", "zlib")


def _third_party_modes(args: argparse.Namespace) -> dict[str, str]:
    return {name: getattr(args, name) for name in THIRD_PARTY_LIBS}


def _compile_definitions(args: argparse.Namespace) -> list[str]:
    """C++ defines the options select. Every TU of the target must carry
    them, the runtime sources included: the runtime headers change shape
    under them (`TPY_NO_SIGNALS`: runtime/cpp/include/tpy/interrupt.hpp)."""
    return ["TPY_NO_SIGNALS"] if args.no_signals else []


def _resolve_cpp_config(args: argparse.Namespace) -> CppCompilerConfig:
    """The toolchain config of this run, with the options that reach every
    C++ compile folded in. `extra_flags` feeds the PCH cache key and the
    whole-run cache key, so the defines key both."""
    config = CppCompilerConfig.from_env(cxx=args.cxx)
    if args.ccache is not None:
        config.ccache = args.ccache
    config.extra_flags = [*config.extra_flags,
                          *(f"-D{d}" for d in _compile_definitions(args))]
    return config


def _cache_options_key(args: argparse.Namespace, input_path: Path,
                       lib_dirs: list[Path],
                       config: CppCompilerConfig) -> dict:
    """Output-affecting configuration that isn't a tracked input file.

    Must be derivable identically before compilation (warm path) and after
    (record time), so raw args/config only -- no compile results.
    """
    return {
        "tpyc_version": __version__,
        "entry": str(input_path),
        "variant": _build_variant(args),
        "default_int": args.default_int,
        "compiler": list(config.compiler),
        "target_platform": config.target_platform,
        "std": config.std,
        "ccache": config.ccache,
        "extra_flags": list(config.extra_flags),
        "warn_flags": list(config.warn_flags),
        "pch": bool(args.pch),
        "no_main": bool(args.no_main),
        "emit_source": bool(args.emit_source),
        "lib_dirs": [str(d) for d in lib_dirs],
        "third_party": _third_party_modes(args),
    }


def _record_build_manifest(cache_key: dict, build_dir: Path, input_path: Path,
                           compiled_modules: list[CompiledModule],
                           compiler: Compiler, cpp_config: CppCompilerConfig,
                           runtime_dir: Path, runtime_cpp_sources: list[Path],
                           third_party_plan: ThirdPartyBuildPlan,
                           warning_messages: list[str],
                           binary_path: Path) -> None:
    """Write the up-to-date manifest after a successful build.

    Best-effort: failing to record must never fail the build (the next run
    just rebuilds cold).
    """
    from . import build_cache as bc

    # Known blind spot (documented at --rebuild): system-mode third-party
    # libs (-lfoo) resolve at link time outside these inputs, like ccache.
    toolchain = bc.toolchain_entry(cpp_config.compiler[0])
    if toolchain is None:
        return

    files: dict[str, dict] = {}

    def add(path: Path | str) -> bool:
        p = os.path.abspath(str(path))
        if p not in files:
            entry = bc.file_entry(p)
            if entry is None:
                return False
            files[p] = entry
        return True

    macro_reg = compiler.macro_registry
    pkg_dir = Path(__file__).parent
    include_dir = runtime_dir / "cpp" / "include"

    # Source files the compiler consumed use their READ-TIME entries
    # (captured before each read): the manifest must certify the content
    # the binary was built from, not the on-disk state after a
    # multi-second C++ build (a mid-build edit must miss, not warm-hit).
    # Module and macro captures share one table (the macro registry is
    # constructed with the Compiler's dict).
    captured = compiler.input_file_entries
    consumed: list = [input_path]
    consumed += (m.path for m in compiled_modules if m.path is not None)
    consumed += macro_reg.loaded_files.values()
    consumed += macro_reg.probe_rejected
    for p in consumed:
        ap = os.path.abspath(str(p))
        entry = captured.get(ap)
        if entry is None:
            return  # no read-time capture -> don't certify this build
        files.setdefault(ap, entry)

    # Inputs not user-edited mid-build (compiler's own sources, runtime,
    # vendored third-party) are safe to stat/hash post-link.
    inputs: list = []
    inputs += pkg_dir.rglob("*.py")
    inputs += (p for p in include_dir.rglob("*") if p.is_file())
    inputs += runtime_cpp_sources
    inputs += (src for src, _flags in (third_party_plan.c_sources or []))
    for d in (third_party_plan.extra_include_dirs or []):
        inputs += (p for p in Path(d).rglob("*") if p.is_file())
    for p in inputs:
        if not add(p):
            return  # an input vanished mid-build; skip recording

    # Name-set fingerprints catch files *added* to enumerated input sets,
    # which per-file stats can't see.
    listings = [bc.dir_listing_entry(pkg_dir, "*.py"),
                bc.dir_listing_entry(include_dir, "*")]
    runtime_src_dir = runtime_dir / "cpp" / "src"
    if runtime_src_dir.is_dir():
        listings.append(bc.dir_listing_entry(runtime_src_dir, "*"))

    binary_entry = bc.file_entry(os.path.abspath(str(binary_path)))
    if binary_entry is None:
        return
    resolver = compiler.resolver
    manifest = bc.BuildManifest(
        options_key=cache_key,
        toolchain=toolchain,
        files=list(files.values()),
        dir_listings=listings,
        resolver={
            "base_dir": str(resolver.base_dir),
            "extra_dirs": [str(d) for d in resolver.extra_dirs],
            "extra_extensions": list(resolver.extra_extensions),
        },
        resolutions=dict(resolver.resolution_log),
        must_not_exist=list(macro_reg.probe_missing),
        warnings=list(warning_messages),
        binary=binary_entry,
    )
    try:
        bc.write_manifest(build_dir, manifest)
    except OSError:
        pass


class _TempBuildDir:
    """The build directory of a program given with -c or on stdin, which
    has no source directory to put `__tpyc__` next to. Removed when the run
    ends -- successful, failed or interrupted -- unless the run handed out a
    path into it (`tpyc -b -c ...` prints its binary's)."""

    def __init__(self) -> None:
        self.path: str | None = None
        self.keep = False

    def create(self) -> Path:
        self.path = tempfile.mkdtemp(prefix="tpyc_")
        return Path(self.path)

    def remove(self) -> None:
        if self.path is not None and not self.keep:
            shutil.rmtree(self.path, ignore_errors=True)


def _run_cli(is_runner: bool) -> int:
    temp_build_dir = _TempBuildDir()
    try:
        return _run_cli_in(is_runner, temp_build_dir)
    finally:
        temp_build_dir.remove()


def _run_cli_in(is_runner: bool, temp_build_dir: _TempBuildDir) -> int:
    prog_name = "tpy" if is_runner else "tpyc"
    parser = argparse.ArgumentParser(
        prog=prog_name,
        description=(
            "TurboPython - run programs or start an interactive REPL"
            if is_runner else
            "TurboPython Compiler - compiles TurboPython to C++"
        ),
    )
    # NOTE: any new option that affects the emitted C++ or the binary must
    # also be added to _cache_options_key, or the build cache will serve
    # stale binaries across flag changes.
    parser.add_argument("--version", action=_VersionAction, nargs=0,
                        help="show program's version number and exit")
    parser.add_argument("input", nargs="?", help="Input TurboPython source file (.py)")
    if is_runner:
        # tpy: REMAINDER captures everything after the input positional, including
        # flags like -O, matching `python script.py -O`. Limitation: flags that
        # also exist as tpy options (e.g. -j) AND appear *before* the input
        # positional are still consumed by tpy -- with `-c CMD`, there is no
        # input positional to separate them. Use `--` to force forwarding:
        # `tpy -c CMD -- -j arg`.
        parser.add_argument("script_args", nargs=argparse.REMAINDER,
                            help="Arguments forwarded to the running program as sys.argv[1:]")
    # tpyc: no REMAINDER positional -- tpyc's own options must be parseable in
    # any position (including after the input file). Program args for --exec
    # are pre-split off from argv on `--` before parse_args runs below.
    parser.add_argument("-c", dest="cmd", metavar="CMD", help="Execute CMD as a TurboPython program string")
    parser.add_argument("-o", "--output", help="Output directory (default: __tpyc__/ next to source)")
    parser.add_argument("-v", "--verbose", action="count", default=0, help="Verbose output (-v commands+timing, -vv +generated C++)")
    parser.add_argument("-b", "--build", action="store_true", help="Compile C++ to binary after generating")
    parser.add_argument("-x", "--exec", action="store_true", help="Build and run the program")
    parser.add_argument("--debug", action="store_true",
                        help="Build unoptimized with debug info (-g -O0); the default is -O3")
    parser.add_argument("--emit-source", action="store_true", help="Embed Python source as comments in generated C++")
    parser.add_argument("-i", "--repl", action="store_true", help="Start interactive REPL")
    parser.add_argument("--print-types", action="store_true", help="Print API reference (builtins, tplib, bundled stdlib) as markdown")
    parser.add_argument("--install-agent-docs", metavar="DIR",
                        help="Install TPy agent docs (TPY_FOR_AGENTS.md, TPY_LANGUAGE_FEATURES.md, "
                             "TPY_STDLIB_ROADMAP.md, TPY_API_REFERENCE.md) into DIR and print "
                             "an AGENTS.md snippet to stdout")
    parser.add_argument("--dump-code", action="store_true", help="Print generated C++ to stdout")
    parser.add_argument("--dump-thir", action="store_true",
                        help="Print the lowered THIR for every body, naming the rejected ones and why, and exit (debug)")
    parser.add_argument("--dump-mir", action="store_true",
                        help="Print supported MIR control-flow graphs and reasons for uncovered bodies, and exit (debug)")
    parser.add_argument("--explain-send", metavar="TYPE",
                        help="Print the Send derivation tree for TYPE (e.g. 'list[Order]') and exit")
    parser.add_argument("--explain-sync", metavar="TYPE",
                        help="Print the Sync derivation tree for TYPE and exit")
    parser.add_argument("--explain-fact", metavar="SUBJECT.FACT",
                        help="Print where a compiler fact was published and why "
                             "(e.g. 'main.A.nocopy') and exit (compiler debugging)")
    parser.add_argument("--dump-facts", action="store_true",
                        help="Print every compiler fact published for the user's modules "
                             "and exit (compiler debugging)")
    parser.add_argument("--dump-facts-filter", metavar="GLOB",
                        help="Like --dump-facts, for the facts matching GLOB (against "
                             "SUBJECT.FACT or the fact name, any module), or 'seals' for "
                             "the seals in order")
    parser.add_argument(
        "--default-int",
        choices=DEFAULT_INT_CHOICES,
        default="int32",
        help="Default type for unannotated integer literals (default: int32)",
    )
    parser.add_argument(
        "-L", "--lib", action="append", default=None,
        help="Extra library search path (can be repeated)",
    )
    parser.add_argument(
        "--no-stdlib", action="store_true",
        help="Disable standard library (tplib, stdlib modules, tpy protocols)",
    )
    parser.add_argument(
        "--cxx", default="auto",
        help="C++ compiler: auto, list, gcc, gcc-14, clang, clang-19, zig, ... (default: auto)",
    )
    ccache_group = parser.add_mutually_exclusive_group()
    ccache_group.add_argument("--ccache", action="store_true", default=None,
                              help="Force ccache usage")
    ccache_group.add_argument("--no-ccache", dest="ccache", action="store_false",
                              help="Disable ccache")
    parser.add_argument("--no-pch", dest="pch", action="store_false", default=True,
                        help="Disable precompiled header caching")
    parser.add_argument("--rebuild", action="store_true",
                        help="Ignore the up-to-date check and rebuild from scratch, "
                             "precompiled header included (escape hatch, e.g. "
                             "after upgrading a system library)")
    parser.add_argument("--no-bundle-runtime", dest="bundle_runtime",
                        action="store_false", default=True,
                        help="Don't copy runtime headers into the output directory")
    parser.add_argument(
        "--pcre2", choices=["bundled", "system", "auto", "none"], default="bundled",
        help="PCRE2 source for the `re` module: bundled (vendored, default), "
             "system (find_package / -lpcre2-8), auto (system, fall back to "
             "bundled), or none (disabled -- any module that imports `re` "
             "becomes a compile error, useful for embedded targets that want "
             "to strip out regex)",
    )
    parser.add_argument(
        "--mbedtls", choices=["bundled", "system", "auto", "none"], default="bundled",
        help="mbedTLS source for the `ssl` module (HTTPS): bundled (vendored, "
             "default), system (find_package / -lmbedtls -lmbedx509 "
             "-lmbedcrypto), auto (system, fall back to bundled), or none "
             "(disabled -- any module that imports `ssl` becomes a compile "
             "error, useful for targets that want to strip out TLS)",
    )
    parser.add_argument(
        "--date", choices=["bundled", "system", "auto", "none"], default="bundled",
        help="Howard Hinnant date source for the `datetime` module's timezone "
             "backend: bundled (vendored, default), system (find_package / "
             "-ldate-tz), auto (system, fall back to bundled), or none "
             "(disabled -- any module that imports `datetime` becomes a "
             "compile error)",
    )
    parser.add_argument(
        "--zlib", choices=["bundled", "system", "auto", "none"], default="bundled",
        help="zlib source for the `zlib` and `gzip` modules: bundled (vendored, "
             "default), system (find_package / -lz), auto (system, fall back "
             "to bundled), or none (disabled -- any module that imports `zlib` "
             "or `gzip` becomes a compile error)",
    )
    parser.add_argument(
        "--dsl-plugin", action="append", default=None, metavar="SPEC",
        help="Load a frontend plugin (path to .py file or importable module). "
             "Can be repeated.",
    )
    parser.add_argument(
        "--dsl-opt", action="append", default=None, metavar="NAME.KEY=VALUE",
        help="Pass an option to a frontend plugin. Can be repeated.",
    )
    parser.add_argument("-j", "--jobs", type=int, default=None,
                        help="Parallel compile jobs (default: number of CPUs)")
    parser.add_argument("--no-main", dest="no_main", action="store_true",
                        help="Skip main() generation (emit __tpy_main instead, for linking with external C++)")
    parser.add_argument("--no-signals", dest="no_signals", action="store_true",
                        help="Compile the Ctrl-C layer out (builds with -DTPY_NO_SIGNALS): "
                             "no SIGINT handler, no KeyboardInterrupt from a signal, "
                             "no check points. For generated C++ embedded in a host; "
                             "the generated code is unchanged")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="Suppress progress lines (show only errors and program output)")
    parser.add_argument("--info", action="store_true",
                        help="Print compiler version, paths, and environment info")

    if is_runner:
        args = parser.parse_args()
    else:
        # tpyc: program args (for --exec) must follow `--`, so tpyc's own
        # options can appear anywhere -- including after the input file.
        try:
            tpyc_argv, script_args = _split_tpyc_argv(sys.argv[1:])
        except ValueError as e:
            parser.error(str(e))
        args = parser.parse_args(tpyc_argv)
        args.script_args = script_args
    # What `explain_facts` lists: None for nothing, "" for the user's
    # modules, else the filter.
    dump_facts = (args.dump_facts_filter if args.dump_facts_filter is not None
                  else "" if args.dump_facts else None)

    # tpy (runner) default action: bare `tpy` -> REPL; `tpy foo.py` -> run.
    # Explicit actions (-b, -x, --dump-code, -i) and informational flags
    # take precedence -- we only set a default when nothing else was requested.
    # Piped stdin counts as input (matches `python < script.py`).
    if is_runner:
        has_input = bool(args.input or args.cmd) or not sys.stdin.isatty()
        has_action = (
            args.build or args.exec or args.dump_code or args.dump_thir or args.dump_mir or args.repl
            or args.info or args.print_types
            or args.install_agent_docs is not None
            or args.explain_send is not None or args.explain_sync is not None
            or args.explain_fact is not None or dump_facts is not None
            or args.cxx == "list"
        )
        if not has_action:
            if has_input:
                args.exec = True
            else:
                args.repl = True

    # Build library search paths
    lib_dir = get_lib_dir()
    lib_dirs: list[Path] = []
    for extra in (args.lib or []):
        lib_dirs.append(Path(extra).resolve())
    if not args.no_stdlib:
        lib_dirs.append(lib_dir / "tpy")

    # Handle --info
    if args.info:
        _print_info(prog_name)
        return 0

    # Handle --cxx list
    if args.cxx == "list":
        list_compilers()
        return 0

    # Handle REPL mode
    if args.repl:
        if args.no_signals:
            # The REPL resolves its own toolchain config; the flag would be
            # dropped, not applied.
            parser.error("--no-signals does not apply to the REPL")
        from .repl import REPLSession
        preload_files = []
        if args.input:
            # Support multiple files separated by the input arg
            preload_files = [Path(args.input).resolve()]
        return REPLSession(verbose=args.verbose, preload_files=preload_files,
                           lib_dirs=lib_dirs, cxx=args.cxx).run()

    # Handle --install-agent-docs (before --print-types so it's not silently dropped)
    if args.install_agent_docs is not None:
        from .install_docs import install_agent_docs, agents_md_snippet
        target = Path(args.install_agent_docs).resolve()
        try:
            written = install_agent_docs(target)
        except (NotADirectoryError, OSError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        for p in written:
            print(f"Wrote {p}", file=sys.stderr)
        print(agents_md_snippet(Path(args.install_agent_docs)))
        return 0

    # Handle --print-types
    if args.print_types:
        from .dump_types import dump_builtin_types
        dump_builtin_types()
        return 0

    # Handle -c: implies -x unless a dump action or -b is set.
    # With -c, a positional ends up in args.input due to nargs="?" -- prepend
    # it to forwarded script args (matches `python -c CMD a b`). For tpyc,
    # args.script_args may already contain tokens from a post-`--` separator;
    # the input positional precedes them in sys.argv[1:] order.
    if args.cmd is not None:
        if args.input:
            args.script_args = [args.input, *args.script_args]
            args.input = None
        if not (args.dump_code or args.dump_thir or args.dump_mir or args.build
                or args.explain_fact is not None or dump_facts is not None):
            args.exec = True

    # Auto-detect stdin when no input file given and stdin is piped/heredoc
    if not args.cmd and not args.input and not sys.stdin.isatty():
        args.input = "-"

    # Require input file for non-REPL modes
    if not args.cmd and not args.input:
        parser.error("the following arguments are required: input (or -c CMD)")

    # script_args only makes sense when the program is actually run.
    # For tpy (runner), these come from REMAINDER after the input positional.
    # For tpyc, they come either from after a `--` separator or from the -c
    # shuffle above. In compile-only / --build / --dump-code modes, reject
    # them with argparse's native "unrecognized arguments" phrasing.
    if args.script_args and not args.exec:
        parser.error(f"unrecognized arguments: {' '.join(args.script_args)}")

    # Handle inline/stdin source
    reading_from_stdin = args.cmd is not None or args.input == "-"

    # Load frontend plugins, if any, before deriving the module name so
    # that plugin-claimed extensions (e.g. `.pas`) are stripped.
    frontend_registry = None
    if args.dsl_plugin or args.dsl_opt:
        from .frontend_plugin import FrontendPluginError
        try:
            frontend_registry = _build_frontend_registry(
                args.dsl_plugin or [], args.dsl_opt or [])
        except FrontendPluginError as e:
            print(f"error: {e.diagnostic.message}", file=sys.stderr)
            return 1
    plugin_extensions = (frontend_registry.all_extensions()
                         if frontend_registry is not None else frozenset())
    # Plugins may contribute extra library search dirs (e.g. the
    # Pascal frontend ships its stdlib at `pascal/lib/`). Append them
    # before the implicit TPy stdlib so the user doesn't need a `-L`
    # for each plugin-owned directory.
    if frontend_registry is not None:
        plugin_libs: list[Path] = []
        for p in frontend_registry.plugins:
            for d in p.library_paths():
                plugin_libs.append(Path(d).resolve())
        stdlib_pos = len(lib_dirs)
        if not args.no_stdlib:
            # `lib_dirs` ends with the TPy stdlib (`lib/tpy/`) when
            # not --no-stdlib; keep plugin libs ahead of it so they
            # don't shadow stdlib lookups but still come after user
            # `-L` dirs.
            stdlib_pos = len(lib_dirs) - 1
        lib_dirs[stdlib_pos:stdlib_pos] = plugin_libs

    if reading_from_stdin:
        source = args.cmd if args.cmd is not None else sys.stdin.read()
        module_name = "main"
        if args.output:
            output_dir = Path(args.output)
        else:
            output_dir = temp_build_dir.create()
        input_path = None
    else:
        input_path = Path(args.input).resolve()

        if not input_path.exists():
            print(f"Error: Input file not found: {input_path}", file=sys.stderr)
            return 1

        # Determine output directory
        if args.output:
            output_dir = Path(args.output)
        else:
            # Default: __tpyc__/ next to source file
            output_dir = input_path.parent / "__tpyc__"

        # Get module name for output paths
        module_name = get_module_name(input_path, plugin_extensions)

    if args.dump_code and (args.build or args.exec):
        parser.error("--dump-code cannot be combined with --build or --exec")
    if args.dump_thir and (args.build or args.exec):
        parser.error("--dump-thir cannot be combined with --build or --exec")
    if args.dump_mir and (args.build or args.exec or args.dump_code or args.dump_thir):
        parser.error("--dump-mir cannot be combined with --build, --exec, --dump-code or --dump-thir")
    if args.jobs is not None and args.jobs < 1:
        parser.error("-j/--jobs must be a positive integer")
    explain_type = args.explain_send or args.explain_sync
    fact_request = args.explain_fact is not None or dump_facts is not None
    if fact_request and (args.build or args.exec):
        parser.error("--explain-fact / --dump-facts cannot be combined with --build or --exec")
    if args.explain_fact is not None and dump_facts is not None:
        parser.error("--explain-fact cannot be combined with --dump-facts / --dump-facts-filter")
    building = args.build or args.exec
    quiet = (args.dump_code or args.dump_thir or args.dump_mir or args.quiet
             or explain_type is not None or fact_request)
    explicit_output = bool(args.output)
    n_jobs = args.jobs or os.cpu_count() or 1
    progress = ProgressPrinter(enabled=not quiet)

    # Up-to-date check: a binary-producing run whose recorded inputs are all
    # unchanged skips the whole pipeline (front-end, codegen, C++ build) and
    # executes the recorded binary directly. Caching is off for stdin/-c
    # input (fresh temp dir every run), frontend plugins (plugin-side module
    # resolution isn't replayable without loading the plugin), and -vv
    # (wants the generated C++ printed).
    cache_key: dict | None = None
    key_config: CppCompilerConfig | None = None
    if (building and not reading_from_stdin
            and frontend_registry is None and args.verbose < 2):
        from . import build_cache
        try:
            key_config = _resolve_cpp_config(args)
        except (CompilerNotFoundError, ToolchainUnsupportedError):
            key_config = None  # cold path reports the error properly
        if key_config is not None:
            cache_key = _cache_options_key(args, input_path, lib_dirs, key_config)
        # --rebuild skips the check but still falls through to record a
        # fresh manifest, so the *next* plain run can go warm.
        if cache_key is not None and not args.rebuild:
            cache_build_dir = build_cache.compute_build_dir(
                output_dir, module_name,
                _build_variant(args), flat=explicit_output)
            hit = build_cache.check_up_to_date(cache_build_dir, cache_key)
            if hit is not None:
                # Diagnostics stay consistent across warm runs: replay the
                # warnings recorded at build time.
                for msg in hit.warnings:
                    print(msg, file=sys.stderr)
                if args.verbose >= 1:
                    print(f"  cached: {hit.binary} (inputs unchanged)",
                          file=sys.stderr)
                if args.exec:
                    sys.stdout.flush()
                    sys.stderr.flush()
                    try:
                        os.execv(hit.binary, [hit.binary, *args.script_args])
                    except OSError:
                        pass  # binary vanished since the check -> rebuild
                else:
                    label = ("Built extension" if hit.binary.endswith(".so")
                             else "Built")
                    print(f"{label}: {hit.binary}")
                    return 0

    # Heavy imports, deferred past the warm path (see top-of-module note).
    from .parse import ParseError
    from .sema import SemanticError, DiagnosticLevel, format_diagnostics
    from .explain import explain_facts, explain_send_sync
    from .facts import FactError, FactLog
    from .codegen_cpp import (CodeGenOptions, CodeGenError,
                              stamp_codegen_error_file)
    from .compiler import Compiler, CompileError, BuildLayout

    try:
        options = CodeGenOptions(emit_source_comments=args.emit_source,
                                 no_main=args.no_main)
        all_cpp_paths = []

        cpp_config: CppCompilerConfig | None = None
        if building:
            # Reuse the warm-check resolution when it ran: the recorded key
            # and the actual build config stay identical by construction.
            if key_config is not None:
                cpp_config = key_config
            else:
                cpp_config = _resolve_cpp_config(args)
            progress.header(cpp_config, _build_variant(args), n_jobs)
        else:
            progress.header()

        # Create compiler (unified for both stdin and file input)
        t_compile_start = time.monotonic()
        if reading_from_stdin:
            compiler = Compiler.from_source(source, module_name, default_int=args.default_int,
                                            lib_dirs=lib_dirs,
                                            frontend_registry=frontend_registry)
        else:
            compiler = Compiler(input_path, default_int=args.default_int, lib_dirs=lib_dirs,
                                frontend_registry=frontend_registry)

        if fact_request:
            compiler.facts.log = FactLog()
        try:
            compiled_modules = compiler.compile()
        except Exception:
            # The facts published before the error are what explain it; the
            # error itself is still what the compile reports.
            if fact_request:
                try:
                    explain_facts(compiler, args.explain_fact, dump_facts)
                except FactError as e:
                    print(f"--explain-fact / --dump-facts: {e}", file=sys.stderr)
            raise
        t_compile = time.monotonic() - t_compile_start

        n_py = len(compiled_modules)
        user_modules = [m.name for m in compiled_modules if compiler.is_user_module(m)]
        n_stdlib = n_py - len(user_modules)

        # Collect diagnostics: errors abort immediately, warnings are
        # deferred. Errors from the compiler driver itself (frontend plugin
        # parse failures, module-resolution failures, etc.) halt the build
        # the same way analyzer-level errors do -- without that a plugin's
        # parse error surfaces as a downstream C++ compile failure, because
        # the empty-module fallback gets fed into the build pipeline.
        has_errors = False
        warning_messages: list[str] = []
        n_warnings = 0

        def source_name_of(path: Path) -> str:
            # Only the entry module came from stdin; an imported module
            # (a plugin's DSL unit included) has a file of its own.
            if reading_from_stdin and path == compiler.entry_point:
                return "<stdin>"
            return os.path.relpath(path)

        for diag, line in format_diagnostics(
                compiler, compiled_modules, prog_name=prog_name, source_name=source_name_of):
            if diag.level == DiagnosticLevel.ERROR:
                has_errors = True
                print(line, file=sys.stderr)
            else:
                n_warnings += 1
                warning_messages.append(line)

        progress.analyzed(user_modules, n_stdlib, n_warnings, t_compile)

        if fact_request:
            code = explain_facts(compiler, args.explain_fact, dump_facts)
            return 1 if has_errors else code

        if has_errors:
            return 1

        # An ext module builds a CPython extension `.so`, not an
        # executable: there is no main() to emit or run.
        ext_module_build = compiler.is_ext_module_build()
        if ext_module_build:
            if args.exec:
                print("error: cannot --exec an ext module (`\"mod\": \"ext\"`) -- it builds "
                      "an importable .so, not a runnable program", file=sys.stderr)
                return 1
            options.no_main = True

        if explain_type is not None:
            return explain_send_sync(
                compiled_modules, compiler, explain_type,
                send=args.explain_send is not None)

        # Print warnings immediately when not building (no summary to defer to)
        if not building:
            for msg in warning_messages:
                print(msg, file=sys.stderr)

        t_codegen_start = time.monotonic()
        mir_inputs: list[tuple['CompiledModule', 'CodeGenContext']] = []
        if args.dump_mir:
            from .mir.collect import dump_codegen_mir

            collected = []
            for compiled in compiled_modules:
                if not compiler.is_user_module(compiled):
                    continue
                source_name = source_name_of(compiled.path)
                with stamp_codegen_error_file(source_name, compiled.is_entry_point):
                    ctx = compiler.collect_thir(compiled, options, tolerate_reject=True)
                collected.append((compiled, ctx))
            with compiler.mir_analysis(collected) as mir:
                for compiled, ctx in collected:
                    assert compiled.analyzer is not None
                    print(f"// === mir/{compiled.name} ===")
                    print(dump_codegen_mir(compiled.ast, compiled.analyzer, ctx,
                                           compiled.name, mir.definitions,
                                           compiler.thir_reject_by_node, mir.workspace), end="")
            return 0

        for i, compiled in enumerate(compiled_modules, 1):
            source_name = source_name_of(compiled.path)

            if args.dump_thir:
                # User modules only -- the implicit stdlib would bury the
                # user's functions in noise.
                if not compiler.is_user_module(compiled):
                    continue
                from .thir.dump import dump_codegen_thir
                from .codegen_cpp.context import CodeGenOptions
                assert compiled.analyzer is not None
                print(f"// === thir/{compiled.name} ===")
                # Run codegen and read the bodies it actually lowered:
                # resumable bodies only lower at frame emission (their CFG
                # needs live codegen state), so nothing short of a real
                # codegen pass sees every body kind. The C++ is discarded.
                with stamp_codegen_error_file(source_name,
                                              compiled.is_entry_point):
                    ctx = compiler.collect_thir(compiled, CodeGenOptions(),
                                                tolerate_reject=True)
                print(dump_codegen_thir(compiled.ast, compiled.analyzer, ctx,
                                        compiler.thir_reject_by_node), end="")
                continue

            if args.dump_code:
                with stamp_codegen_error_file(source_name,
                                              compiled.is_entry_point):
                    hpp_code, cpp_code, inl_code = compiler.generate_inl_and_code_to_strings(compiled, options=options)
                if hpp_code:
                    print(f"// === include/{compiled.name}.hpp ===")
                    print(hpp_code)
                if inl_code:
                    print(f"// === include/{compiled.name}_inl.hpp ===")
                    print(inl_code)
                if cpp_code:
                    print(f"// === src/{compiled.name}.cpp ===")
                    print(cpp_code)
                continue

            t_file_start = time.monotonic()
            with stamp_codegen_error_file(source_name,
                                          compiled.is_entry_point):
                hpp_path, cpp_path, sources, mod_ctx = compiler.generate_code_and_context(
                    compiled, output_dir, options=options, flat=explicit_output)
            # -vv: show generated C++ inline
            if args.verbose >= 2:
                print(f"// === include/{compiled.name}.hpp ===")
                print(sources.hpp)
                if sources.inl:
                    print(f"// === include/{compiled.name}_inl.hpp ===")
                    print(sources.inl)
                if sources.cpp:
                    print(f"// === src/{compiled.name}.cpp ===")
                    print(sources.cpp)
            if compiler.is_user_module(compiled):
                mir_inputs.append((compiled, mod_ctx))
            t_file = time.monotonic() - t_file_start
            if cpp_path is not None:
                all_cpp_paths.append(cpp_path)
                progress.translated(compiled.name, t_file)

        if args.dump_code or args.dump_thir:
            return 0

        # MIR reads the THIR the emission just lowered.
        mir_warnings = compiler.report_mir_warnings(
            mir_inputs, on_failure=(lambda why: print(f"tpyc: {why}", file=sys.stderr)) if args.verbose >= 1 else None)
        if mir_warnings:
            if not building:
                # Sema's warnings were printed before codegen.
                for compiled, diag in mir_warnings:
                    print(diag.format(source_name_of(compiled.path), source_name_of),
                          file=sys.stderr)
            # The summary and the build cache list every warning in source order.
            warning_messages = [line for diag, line in format_diagnostics(
                compiler, compiled_modules, prog_name=prog_name, source_name=source_name_of)
                if diag.level != DiagnosticLevel.ERROR]

        t_codegen = time.monotonic() - t_codegen_start

        # The CPython extension glue TUs (one per ext_module) are emitted
        # alongside their module .cpp during generate_code but tracked
        # separately; fold them into the link set now.
        if ext_module_build:
            all_cpp_paths.extend(compiler.collect_ext_glue_paths())

        n_cpp = len(all_cpp_paths)

        # Generate sources.cmake for CMake integration
        runtime_dir = get_runtime_dir()
        # The build takes what its target admits; sources.cmake keeps every
        # entry under its platform's CMake condition.
        build_target = cpp_config.target_platform if cpp_config is not None else None

        # Resolve third-party deps (e.g. PCRE2 declared via
        # `{"lib": "pcre2", "managed": True}` in `__tpy__`) into concrete build inputs.
        # DisabledLibError is raised when the user passed `--<lib>=none` but
        # a module in the compile graph needs that lib -- surface it as a
        # clean compile error.
        from .build.third_party import (
            get_lib, resolve_build_plan, DisabledLibError, SystemLibVersionError,
        )
        third_party_modes = _third_party_modes(args)
        try:
            third_party_plan = resolve_build_plan(
                dep_names=compiler.collect_third_party_deps(build_target),
                runtime_cpp_dir=runtime_dir / "cpp",
                modes=third_party_modes,
            )
            cmake_third_party = [
                (get_lib(name, runtime_dir / "cpp"), platform)
                for name, platform in compiler.third_party_entries()]
        except (DisabledLibError, SystemLibVersionError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        from .compiler import discover_runtime_cpp_sources
        runtime_cpp_sources = discover_runtime_cpp_sources(runtime_dir / "cpp")

        cmake_layout = BuildLayout(output_dir, module_name, flat=explicit_output)
        cmake_layout.generate_cmake(
            runtime_include_dir=runtime_dir / "cpp" / "include",
            cpp_files=all_cpp_paths,
            link_libs=compiler.link_entries(),
            bundle_runtime=args.bundle_runtime and not building and explicit_output,
            third_party_libs=cmake_third_party,
            runtime_cpp_sources=runtime_cpp_sources or None,
            compile_definitions=_compile_definitions(args),
        )

        # Build if requested
        if building:
            assert cpp_config is not None
            layout = BuildLayout(output_dir, module_name, build_variant=_build_variant(args),
                                   flat=explicit_output)
            binary_path = layout.so_path() if ext_module_build else layout.binary_path()

            opt_flags = _opt_flags(args)
            cpp_config.link_flags = compiler.collect_link_flags(cpp_config.target_platform)

            # Build or reuse precompiled header. Skipped for ext_module
            # builds: the shared PCH is compiled without -fPIC, and
            # force-including it into the -fPIC extension TUs is a GCC
            # "PCH compiled with different -fPIC" mismatch.
            pch_includes: list[Path] = []
            if args.pch and not ext_module_build:
                t_pch_start = time.monotonic()
                pch_built: list[bool] = []
                pch_path = shared_pch(
                    cpp_config, runtime_dir / "cpp" / "include", opt_flags,
                    force=args.rebuild, on_build=lambda: pch_built.append(True),
                )
                t_pch = time.monotonic() - t_pch_start
                if pch_path:
                    pch_includes.append(pch_path)
                    if pch_built:
                        progress.pch(t_pch)
                    set_pch_ccache_sloppiness(cpp_config)

            step_cwd = build_step_cwd(cpp_config, layout.base_dir)
            compile_cmds = layout.build_cpp_commands(
                runtime_include_dir=runtime_dir / "cpp" / "include",
                cpp_files=all_cpp_paths,
                output=binary_path,
                opt_flags=opt_flags,
                config=cpp_config,
                force_includes=pch_includes or None,
                extra_include_dirs=third_party_plan.extra_include_dirs or None,
                extra_link_flags=third_party_plan.extra_link_flags or None,
                c_sources=third_party_plan.c_sources or None,
                runtime_cpp_sources=runtime_cpp_sources or None,
                shared=ext_module_build,
                step_cwd=step_cwd,
                debug=args.debug,
            )

            compile_steps = compile_cmds[:-1]
            link_step = compile_cmds[-1]

            t_build_start = time.monotonic()

            def _cpp_name(cmd: list[str]) -> str:
                """Extract .cpp filename from a compile command."""
                src = cmd[-1]
                return os.path.basename(src)

            # Compile steps in parallel (or serial for single file / -j1)
            if len(compile_steps) <= 1 or n_jobs <= 1:
                for cmd in compile_steps:
                    if args.verbose >= 1:
                        print(f"  $ {' '.join(cmd)}", file=sys.stderr)
                    t_step = time.monotonic()
                    result = run_build_step(cmd, step_cwd)
                    if result.returncode != 0:
                        print(f"C++ compilation failed:", file=sys.stderr)
                        print(result.stderr, file=sys.stderr)
                        return 1
                    progress.compiled(_cpp_name(cmd), time.monotonic() - t_step)
            else:
                if args.verbose >= 1:
                    for cmd in compile_steps:
                        print(f"  $ {' '.join(cmd)}", file=sys.stderr)
                failed_stderr = ""
                with compile_pool(n_jobs) as pool:
                    futures = {
                        pool.submit(_timed_run, cmd, step_cwd): cmd
                        for cmd in compile_steps
                    }
                    for future in as_completed(futures):
                        r, elapsed = future.result()
                        if r.returncode != 0 and not failed_stderr:
                            failed_stderr = r.stderr
                        else:
                            progress.compiled(_cpp_name(futures[future]), elapsed)
                if failed_stderr:
                    print(f"C++ compilation failed:", file=sys.stderr)
                    print(failed_stderr, file=sys.stderr)
                    return 1

            # Link step
            if args.verbose >= 1:
                print(f"  $ {' '.join(link_step)}", file=sys.stderr)
            t_link = time.monotonic()
            result = run_build_step(link_step, step_cwd)
            if result.returncode != 0:
                print(f"C++ link failed:", file=sys.stderr)
                print(result.stderr, file=sys.stderr)
                return 1
            progress.linked(module_name, time.monotonic() - t_link)
            t_build = time.monotonic() - t_build_start
            # Ages out unused shared-cache entries, at most hourly (the
            # sweep's own stamp); never on the warm path.
            sweep_shared_cache_best_effort(
                lambda msg: print(f"warning: {msg}", file=sys.stderr))

            progress.summary(n_py, t_compile, t_codegen, t_build)

            for msg in warning_messages:
                print(msg, file=sys.stderr)

            if cache_key is not None:
                _record_build_manifest(
                    cache_key, layout.build_dir, input_path, compiled_modules,
                    compiler, cpp_config, runtime_dir, runtime_cpp_sources,
                    third_party_plan, warning_messages, binary_path)

            if not args.exec:
                label = "Built extension" if ext_module_build else "Built"
                print(f"{label}: {binary_path}")
                temp_build_dir.keep = True

            # Run if requested
            if args.exec:
                progress.separator()
                t_run_start = time.monotonic()
                returncode = _run_program([str(binary_path), *args.script_args])
                t_run = time.monotonic() - t_run_start

                if args.verbose >= 1:
                    print(f"  run: {t_run*1000:.0f}ms  total: {(t_compile+t_codegen+t_build+t_run)*1000:.0f}ms",
                          file=sys.stderr)

                return returncode

        return 0

    except (CompilerNotFoundError, ToolchainUnsupportedError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except CompileError as e:
        print(e.format(), file=sys.stderr)
        return 1
    except ParseError as e:
        print(f"Parse error: {e}", file=sys.stderr)
        return 1
    except SemanticError as e:
        error_filename = "<stdin>" if reading_from_stdin else input_path.name
        print(e.format(error_filename), file=sys.stderr)
        return 1
    except CodeGenError as e:
        error_filename = "<stdin>" if reading_from_stdin else input_path.name
        print(e.format(error_filename), file=sys.stderr)
        return 1
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Internal error: {e}", file=sys.stderr)
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1


def _require_python_floor() -> None:
    # requires-python in pyproject gates pip installs only; a source
    # checkout run under an older interpreter would otherwise die with an
    # opaque SyntaxError on PEP-695 syntax in the compiler modules.
    if sys.version_info < (3, 12):
        raise SystemExit(
            "TurboPython requires Python 3.12+ "
            f"(running {sys.version.split()[0]})")


def _main(is_runner: bool) -> int:
    _require_python_floor()
    try:
        return _run_cli(is_runner=is_runner)
    except KeyboardInterrupt:
        # A Ctrl-C during the front end or the C++ build (while the built
        # program runs, _run_program leaves it to the program). One line
        # instead of a traceback, then the exit CPython itself takes for an
        # uncaught KeyboardInterrupt: by SIGINT, so a shell sees status 130
        # and a script stops, not a plain exit code.
        prog_name = "tpy" if is_runner else "tpyc"
        print(f"{prog_name}: interrupted", file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)
        return 130  # only if SIGINT could not end the process


def main_tpyc() -> int:
    """Entry point for the `tpyc` command (compiler mode)."""
    return _main(is_runner=False)


def main_tpy() -> int:
    """Entry point for the `tpy` command (runner mode)."""
    return _main(is_runner=True)


if __name__ == "__main__":
    sys.exit(main_tpyc())
