"""Shared fixtures and utilities for TurboPython tests."""

import concurrent.futures
import contextlib
import dataclasses
import difflib
import fcntl
import fnmatch
import functools
import hashlib
import json
import os
import ast
import atexit
import re
import contextlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from dataclasses import dataclass, field

import pytest

# When set, tests update expected files instead of comparing
UPDATE_EXPECTED = os.environ.get("UPDATE_EXPECTED", "").lower() in ("1", "true")
# Keep linked per-case test binaries after a passing exec phase. Default
# is to delete them: nothing reads a stale binary (exec skips via
# fingerprints or rebuilds from scratch), so the only effect of keeping
# them is ~2.3MB x ~3000 cases of dead executables per worktree.
KEEP_TEST_BINARIES = os.environ.get("TPY_KEEP_TEST_BINARIES", "").lower() in ("1", "true")

# Prefix for harness-emitted terminal lines so they stand out from pytest's
# own output (which owns the unprefixed terminal). Greppable, ASCII.
_LOG_PREFIX = "tpy|"


def _log(msg: str, *, err: bool = False) -> None:
    """Print a harness status/diagnostic line with the shared prefix.
    Flushed, so a line announcing a long build shows before the build."""
    print(f"{_LOG_PREFIX} {msg}", file=sys.stderr if err else sys.stdout, flush=True)


# Import the compiler
sys.path.insert(0, str(Path(__file__).parent.parent))
from tpyc.cli import get_module_name
from tpyc.codegen_cpp import CodeGenOptions, CodeGenError
from tpyc.codegen_cpp.context import ThirRejectError
# The committed cutover gate owns the body/skeleton boundary; a second copy of
# the module list here would drift the moment the boundary moves.
from tpyc.compilation_context import activate_compiler
from tpyc.identity_map import IdentityMap
from tpyc.parse import Parser, ParseError
from tpyc.parse.parser import split_source_lines
from tpyc.parse.module_settings import module_kind
from tpyc.sema import (SemanticAnalyzer, SemanticError, Diagnostic,
                       DiagnosticLevel, format_diagnostics)
from tpyc.compiler import (
    Compiler, CompiledModule, CompileError, BuildLayout, CppCompilerConfig, ModuleSources,
    strict_warn_flags, list_compilers, CompilerNotFoundError,
)
from tpyc.toolchain import (
    hash_files, host_os, mark_cache_entry_used, run_build_step, set_pch_ccache_sloppiness,
    shared_pch, shared_cache_root, sweep_shared_cache_best_effort, third_party_source_driver,
    CACHE_DIRS,
    EXEC_RESULTS_DIR, STDLIB_OBJS_DIR,
)
from tpyc.build.third_party import (
    resolve_build_plan, ThirdPartyMode, THIRD_PARTY_MODES, known_lib_names,
)
from tpyc.thir.faces import THIR_FACES
from tpyc.mir.collect import (
    MIRBodyVerdict, MIRLineFacts, MIRVerdictStatus, MIRWriteKind, enumerate_bodies, line_facts,
)
from tpyc.codegen_cpp.analyzed import AnalyzedModule
from tpyc.mir.nodes import MIRBodyId
import copy_verdict
import settled_compare
import fork_compile
from lowered_operations import check_lowered_operations
from operation_records import check_operation_records

# Default options for tests: emit source comments for easier debugging
TEST_CODEGEN_OPTIONS = CodeGenOptions(emit_source_comments=True, comment_line_numbers=False)

# Shared C++ compiler config (auto-detects ccache).
# Tests run with the strict warning set so regressions in generated code or
# runtime headers fail the build instead of slipping through. End-user CLI
# builds (`tpy`, `tpyc`) keep an empty default -- consumers opt in via their
# own toolchain flags. See _COMMON_WARN_FLAGS / _GCC_ONLY_WARN_FLAGS /
# _CLANG_ONLY_WARN_FLAGS in tpyc/compiler.py for the per-flag rationale.
CPP_CONFIG = CppCompilerConfig.from_env()
CPP_CONFIG.warn_flags = strict_warn_flags(CPP_CONFIG.compiler)

# Third-party dependency mode overrides for the exec build (--dep-mode
# lib=mode), mirroring `tpyc --<lib>=<mode>`. Empty means each lib's
# default_mode (bundled). Filled in pytest_configure before the xdist-worker
# early return -- workers do the per-case compiles, so they parse it too.
# Scope: the tests/cases exec phase; the interop harness builds through the
# real `tpyc -b` CLI and keeps the CLI defaults.
DEP_MODES: dict[str, ThirdPartyMode] = {}


def _parse_dep_modes(specs: list[str]) -> dict[str, ThirdPartyMode]:
    """Parse --dep-mode values ("lib=mode", comma-separable, repeatable) into
    a modes dict for resolve_build_plan. Raises ValueError on an unknown lib
    or mode. Extracted from pytest_configure so it is unit-testable.

    Two tpyc modes are excluded: "none" -- the stdlib prewarm always
    resolves every declared dep (re/ssl are compiled into the shared .o set
    regardless of what a case imports), so a disabled lib can only crash the
    session via DisabledLibError; and "auto" -- once it learns real system
    probing, the probe OUTCOME would not be captured by the stdlib cache key
    (which folds only the mode string), inviting stale caches."""
    allowed = [m for m in THIRD_PARTY_MODES if m not in ("none", "auto")]
    modes: dict[str, ThirdPartyMode] = {}
    for spec in specs:
        for item in spec.split(","):
            item = item.strip()
            if not item:
                continue
            lib, sep, mode = item.partition("=")
            lib, mode = lib.strip(), mode.strip()
            if not sep or lib not in known_lib_names() or mode not in allowed:
                raise ValueError(
                    f"--dep-mode: invalid spec {item!r} (expected <lib>=<mode> "
                    f"with lib in {known_lib_names()} and mode in {allowed})"
                )
            modes[lib] = mode  # type: ignore[assignment]
    return modes

# Paths
TESTS_DIR = Path(__file__).parent
CASES_DIR = TESTS_DIR / "cases"    # All tests (grouped by feature)
INTEROP_DIR = TESTS_DIR / "interop"  # CPython extension ext-exec cases
PROJECT_ROOT = TESTS_DIR.parent
LIB_DIR = PROJECT_ROOT / "lib"
CPY_LIB_DIR = LIB_DIR / "cpy"
TPY_LIB_DIR = LIB_DIR / "tpy"
DEFAULT_LIB_DIRS = [TPY_LIB_DIR]
RUNTIME_DIR = PROJECT_ROOT / "runtime" / "cpp" / "include"
TPYC_DIR = PROJECT_ROOT / "tpyc"


def _run_cxx(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run a C++ compile or link command from the checkout root.

    ccache rewrites the paths under CCACHE_BASEDIR relative to the working
    directory before hashing, so every checkout hashes `runtime/...` and
    `tests/cases/...` alike and worktrees at different paths share entries.
    Regardless of `CPP_CONFIG.shares_build_dir` (`build_step_cwd`): the
    harness has always run its steps from the checkout root, so a relative
    path in $CXX or in a search-path variable already means one under the
    checkout root here.
    """
    return run_build_step(cmd, PROJECT_ROOT)


FAST_LINKERS = ("lld", "mold")


@functools.cache
def fast_linker_flags() -> tuple[str, ...]:
    """`-fuse-ld=` for the first fast linker that links with this toolchain.

    Each case binary links the whole stdlib .o set, and GNU ld spends most of
    a warm case's build there. Being installed is not enough: mold rejects
    the linker script some gcc builds put on every link, so each candidate
    must pass a trial link with the configured compiler.
    """
    with tempfile.TemporaryDirectory(prefix="tpy-ld-probe-") as d:
        src = Path(d) / "probe.cpp"
        src.write_text("int main() { return 0; }\n")
        for ld in FAST_LINKERS:
            flag = f"-fuse-ld={ld}"
            try:
                probe = subprocess.run(
                    [*CPP_CONFIG.compiler, flag, "-o", str(Path(d) / "probe"), str(src)],
                    capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if probe.returncode == 0:
                return (flag,)
    return ()


# ---------------------------------------------------------------------------
# Pre-compiled stdlib cache
# ---------------------------------------------------------------------------
# Compiles the implicit stdlib .o files once per session so that the exec
# phase only needs to compile each test's unique main.cpp.

@dataclass
class _StdlibCache:
    """Pre-compiled stdlib object files shared across all exec-phase runs."""
    objects: list[str]          # absolute paths to .o files
    cpp_relpaths: set[str]      # relative paths (under src/) to exclude from per-test compile
    # Hash of the generated C++ for the WHOLE stdlib set (every module, not
    # just the ones a given case imports). Every case binary links this full
    # `.o` set with no dead-stripping, so an unimported-but-linked module's
    # codegen still determines the binary -- a case's exec fingerprint must
    # fold this in or a change there would be a stale-green skip.
    output_hash: str = ""
    # Link flags for third-party deps resolved in system mode (--dep-mode):
    # their .o are then NOT compiled into the cache, but stdlib .o still
    # reference their symbols, so every case linking the cache needs these
    # flags -- imported-or-not. Empty in bundled mode.
    link_flags: list[str] = field(default_factory=list)


_stdlib_cache: _StdlibCache | None = None
_stdlib_cache_initialized = False


def _discover_stdlib_imports() -> list[str]:
    """Enumerate every importable runtime module under lib/tpy/ for the stub.

    Walks lib/tpy/ and returns dotted module names for files that produce
    runtime code. Skips:
      - __init__.py (parent package import brings these in)
      - _-prefixed path components (private; e.g. _macro_helpers, tpy._bootstrap)
      - __pycache__ directories
      - `"mod": "macro"` modules (compile-time only, no runtime code)

    Output is deterministic (sorted) so the stub hashes stably.
    """
    modules: list[str] = []
    for p in sorted(TPY_LIB_DIR.rglob("*.py")):
        if p.name == "__init__.py":
            continue
        rel = p.relative_to(TPY_LIB_DIR)
        parts = rel.with_suffix("").parts
        if any(part.startswith("_") or part == "__pycache__" for part in parts):
            continue
        if module_kind(p) == "macro":
            continue
        modules.append(".".join(parts))
    return modules


def _setup_stdlib_cache(cache_dir: Path) -> _StdlibCache:
    """Generate and compile stdlib .o files into *cache_dir*.

    Stub imports every runtime module discovered under lib/tpy/ so the
    compiler emits .hpp/.cpp for each, which we then precompile into .o
    files that per-case builds link against instead of recompiling per
    test. Macro-only modules are filtered out during discovery.
    """
    stub_src = cache_dir / "_stub.py"
    imports = _discover_stdlib_imports()
    stub_src.write_text("\n".join(f"import {m}" for m in imports) + "\n")

    from tpyc.compilation_context import activate_compiler

    compiler = Compiler(stub_src, default_int="int32", lib_dirs=DEFAULT_LIB_DIRS)
    compiled_modules = compiler.compile()
    entry = next(m for m in compiled_modules if m.is_entry_point)

    build_dir = cache_dir / "build"
    build_dir.mkdir()
    # `generate_code` and `layout.cpp_path` both consult the active
    # compiler's `include_path_map` to honor `__tpy__` "includes" overrides
    # (e.g. lib/tpy/re.py -> `tpystd/re.hpp`). The path comparison below
    # needs the same override resolution as the writer used, so both
    # passes happen under the same `activate_compiler` block.
    with activate_compiler(compiler):
        for mod in compiled_modules:
            compiler.generate_code(mod, build_dir,
                                   entry_module_name=entry.name,
                                   options=TEST_CODEGEN_OPTIONS)

        layout = BuildLayout(build_dir, entry.name, build_variant="debug")

        # Collect non-local (stdlib) generated C++. The .cpp become .o; the
        # .hpp matter too -- both feed `output_hash`, the identity of the
        # full stdlib set every case links against.
        stdlib_cpps: list[Path] = []
        stdlib_gen_files: list[Path] = []
        for mod in compiled_modules:
            if mod.is_entry_point:
                continue
            cpp = layout.cpp_path(mod.name)
            if cpp.exists():
                stdlib_cpps.append(cpp)
                stdlib_gen_files.append(cpp)
            for hdr in (layout.hpp_path(mod.name),
                        layout.inl_hpp_path(mod.name)):
                if hdr.exists():
                    stdlib_gen_files.append(hdr)

    if not stdlib_cpps:
        return _StdlibCache(objects=[], cpp_relpaths=set())

    # Compile each stdlib .cpp -> .o.
    # Parallelized across CPU cores; uses PCH (when available) so each
    # compile skips re-parsing the runtime headers.
    obj_dir = cache_dir / "obj"
    obj_dir.mkdir()

    pch_header = get_pch_header()
    pch_include = [] if pch_header is None else ["-include", str(pch_header)]

    # Add include dirs for any third-party deps declared by stdlib modules
    # (e.g. the managed "pcre2" link in _bindings/pcre2.py needs the
    # PCRE2 header on -I). Modes come from --dep-mode (default: each lib's
    # default_mode, bundled); _stdlib_cache_key folds any overrides so
    # per-mode caches never collide.
    third_party_plan = resolve_build_plan(
        dep_names=compiler.collect_third_party_deps(CPP_CONFIG.target_platform),
        runtime_cpp_dir=RUNTIME_DIR.parent,
        modes=DEP_MODES,
    )
    # Driver and flags of each bundled third-party compile (no -c/-o).
    third_party_compiles = [
        (c_src, [*third_party_source_driver(c_src, CPP_CONFIG.compiler, CPP_CONFIG.std),
                 *CPP_CONFIG.extra_flags, *c_flags])
        for c_src, c_flags in third_party_plan.c_sources
    ]
    third_party_includes: list[str] = []
    for d in third_party_plan.extra_include_dirs:
        third_party_includes += ["-I", str(d)]

    common_flags = [
        *CPP_CONFIG.compiler, f"-std={CPP_CONFIG.std}",
        *CPP_CONFIG.extra_flags,
        *CPP_CONFIG.warn_flags,
        "-I", str(RUNTIME_DIR),
        "-I", str(layout.include_dir),
        *third_party_includes,
    ]

    from tpyc.compiler import discover_runtime_cpp_sources
    runtime_cpp_sources = discover_runtime_cpp_sources(RUNTIME_DIR.parent)

    # Every compile that builds the linked .o set, as (source, flags); the
    # command run adds only ccache, the PCH and -c/-o. The PCH stays out of
    # the hash: the exec fingerprint covers what it is built from.
    stdlib_compiles = [(cpp, common_flags) for cpp in stdlib_cpps]
    runtime_compiles = [(rt, common_flags) for rt in runtime_cpp_sources]
    output_hash = _stdlib_output_hash(
        stdlib_gen_files, build_dir,
        [[*flags, str(src)]
         for src, flags in (*stdlib_compiles, *third_party_compiles, *runtime_compiles)])

    def _compile_cmd(src: Path, flags: list[str], obj_path: Path,
                     pch: list[str]) -> list[str]:
        prefix = ["ccache"] if CPP_CONFIG.ccache else []
        return [*prefix, *flags, *pch, "-c", "-o", str(obj_path), str(src)]

    def _compile_one(compile: tuple[Path, list[str]]) -> tuple[str, str]:
        """Compile a single stdlib .cpp to .o; raise on failure."""
        cpp, flags = compile
        rel = str(cpp.relative_to(layout.src_dir))
        obj_name = rel.replace(os.sep, "_").removesuffix(".cpp") + ".o"
        obj_path = obj_dir / obj_name
        cmd = _compile_cmd(cpp, flags, obj_path, pch_include)
        result = _run_cxx(cmd)
        if result.returncode != 0:
            raise RuntimeError(
                f"stdlib pre-compilation failed for {rel}:\n{result.stderr}"
            )
        return rel, str(obj_path)

    # Cap thread count to the cgroup CPU quota so we don't over-subscribe
    # when run inside Docker --cpus=N.
    max_workers = _cgroup_cpu_quota() or os.cpu_count() or 8
    max_workers = max(1, min(max_workers, len(stdlib_cpps)))

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
            # list() forces evaluation and propagates the first exception
            results = list(ex.map(_compile_one, stdlib_compiles))
    except RuntimeError as exc:
        _log(f"WARNING: {exc}", err=True)
        return _StdlibCache(objects=[], cpp_relpaths=set())

    relpaths = {rel for rel, _ in results}
    objects = [obj for _, obj in results]

    # Also pre-compile bundled third-party deps (e.g. PCRE2 .c files, date's
    # tz.cpp). These are referenced by stdlib .o files (e.g. re.o links
    # against pcre2_*), so any test linking the stdlib cache needs them
    # available -- even tests that don't import the relevant module, because
    # the cache .o set is shared. Per-file driver via the same
    # `third_party_source_driver` that `build_cpp_commands` uses.
    #
    # No opt_flags applied here, mirroring the .cpp pre-compile above:
    # tests always run a single shared cache regardless of build variant.
    # End-user `tpyc -xO` builds go through `BuildLayout.build_cpp_commands`
    # (not this cache) and DO get -O3 on the same sources.
    if third_party_compiles:
        for c_src, argv in third_party_compiles:
            obj_path = obj_dir / (c_src.stem + ".o")
            cmd = _compile_cmd(c_src, argv, obj_path, [])
            result = _run_cxx(cmd)
            if result.returncode != 0:
                raise RuntimeError(
                    f"third-party pre-compilation failed for {c_src.name}:\n"
                    f"{result.stderr}"
                )
            objects.append(str(obj_path))

    # TPy-owned runtime .cpp files (e.g. socket / getaddrinfo helper). Always
    # pre-compiled and linked into every test binary -- same rationale as the
    # stdlib .o above: avoids recompiling per-case. Cache key is invalidated
    # via _runtime_hash() which includes runtime/cpp/src/. Parallelized the
    # same way as the stdlib compile above; errors handled the same way too
    # -- one bad runtime source degrades the whole cache to empty with a
    # warning, matching the stdlib-failure path, rather than propagating an
    # uncaught RuntimeError to pytest.
    if runtime_compiles:
        rt_src_root = RUNTIME_DIR.parent / "src"

        def _compile_runtime_one(compile: tuple[Path, list[str]]) -> str:
            """Compile a single runtime .cpp to .o; raise on failure."""
            rt_cpp, flags = compile
            try:
                rel = rt_cpp.relative_to(rt_src_root)
                obj_name = "rt_" + str(rel).replace(os.sep, "_").removesuffix(".cpp") + ".o"
            except ValueError:
                obj_name = "rt_" + rt_cpp.stem + ".o"
            obj_path = obj_dir / obj_name
            cmd = _compile_cmd(rt_cpp, flags, obj_path, pch_include)
            result = _run_cxx(cmd)
            if result.returncode != 0:
                raise RuntimeError(
                    f"runtime .cpp pre-compilation failed for "
                    f"{rt_cpp.name}:\n{result.stderr}"
                )
            return str(obj_path)

        rt_max = max(1, min(max_workers, len(runtime_compiles)))
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=rt_max) as ex:
                rt_objs = list(ex.map(_compile_runtime_one, runtime_compiles))
        except RuntimeError as exc:
            _log(f"WARNING: {exc}", err=True)
            return _StdlibCache(objects=[], cpp_relpaths=set())
        objects.extend(rt_objs)

    return _StdlibCache(objects=objects, cpp_relpaths=relpaths, output_hash=output_hash,
                        link_flags=list(third_party_plan.extra_link_flags))


def _shared_cache_root() -> Path:
    """Root dir for shared caches -- the compiler's derivation
    ($TPYC_SHARED_CACHE_DIR override, else XDG / %LOCALAPPDATA%)."""
    return shared_cache_root()


@functools.cache
def _libtpy_hash() -> str:
    """Hash of all .py files under lib/tpy/ (the stdlib source). Session-cached."""
    files = sorted(TPY_LIB_DIR.rglob("*.py"))
    return hash_files(files, PROJECT_ROOT)


@functools.cache
def _tpyc_hash() -> str:
    """Hash of all .py files under tpyc/ (the compiler source). Session-cached.

    Compiler changes can mutate the C++ emitted for a given stdlib source
    (auto-readonly inference of `*args` slots, codegen-rendering tweaks,
    new coercions) without touching `lib/tpy/`. Without this in the cache
    key, stale .o files with the previous signature would silently linger
    and break linking against newly-compiled test mains.
    """
    files = sorted(TPYC_DIR.rglob("*.py"))
    return hash_files(files, PROJECT_ROOT)


def _stdlib_output_hash(gen_files: list[Path], build_dir: Path,
                        recipe: list[list[str]]) -> str:
    """The stdlib cache's `output_hash`, which every exec fingerprint folds
    in: the generated C++ and every compile command that builds the linked
    .o set, over build-dir- and checkout-relative paths, so the same set
    hashes the same in any cache dir or worktree."""
    h = hashlib.sha256()
    h.update(hash_files(sorted(gen_files), build_dir).encode())
    # The commands carry what no generated C++ does: flags and source lists
    # from tpyc/build/ and this harness, and the runtime .cpp selection.
    # Source contents outside the build dir are in _runtime_hash.
    roots = sorted([(str(build_dir), "<build>"), (str(PROJECT_ROOT), "<root>")],
                   key=lambda r: len(r[0]), reverse=True)

    def relative(arg: str) -> str:
        for path, name in roots:
            arg = arg.replace(path, name)
        return arg

    h.update(repr([[relative(a) for a in args] for args in recipe]).encode())
    return h.hexdigest()


@functools.cache
def _stdlib_cache_key() -> str:
    """Content-addressed key for the persistent stdlib .o cache.

    Captures everything that affects the produced .o files: runtime headers,
    stdlib Python source, compiler source (tpyc/), and C++ build config.
    """
    h = hashlib.sha256()
    h.update(_runtime_hash().encode())
    h.update(b"\0")
    h.update(_libtpy_hash().encode())
    h.update(b"\0")
    h.update(_tpyc_hash().encode())
    h.update(b"\0")
    h.update(repr((
        CPP_CONFIG.compiler,
        CPP_CONFIG.target_platform,
        CPP_CONFIG.std,
        CPP_CONFIG.extra_flags,
        CPP_CONFIG.warn_flags,
    )).encode())
    # Dep-mode overrides change the .o set (bundled third-party .c compiled
    # in vs. left to the system lib). Folded only when non-empty so default
    # (bundled) runs keep their existing cache keys.
    if DEP_MODES:
        h.update(b"\0dep-modes:")
        h.update(repr(sorted(DEP_MODES.items())).encode())
    return h.hexdigest()


def _load_persistent_stdlib_cache(cache_dir: Path) -> _StdlibCache | None:
    """Read a previously-built persistent cache from disk.

    Returns None when metadata is missing/corrupt OR when any referenced .o
    file is missing on disk (e.g. an aggressive /tmp cleaner removed individual
    files but left the directory). In that case the caller rebuilds.
    """
    metadata = cache_dir / "metadata.json"
    try:
        data = json.loads(metadata.read_text())
        objects = list(data["objects"])
        if not all(Path(p).is_file() for p in objects):
            return None
        return _StdlibCache(
            objects=objects,
            cpp_relpaths=set(data["cpp_relpaths"]),
            # Empty fallbacks for pre-output_hash / pre-link_flags metadata are
            # safe: this dir is content-addressed by _stdlib_cache_key, so
            # legacy .o are reused only while byte-identical -- any change
            # re-keys and rebuilds (and legacy dirs are all bundled-mode, whose
            # link_flags are genuinely empty).
            output_hash=data.get("output_hash", ""),
            link_flags=list(data.get("link_flags", [])),
        )
    except (OSError, KeyError, json.JSONDecodeError, TypeError):
        return None


def _build_persistent_stdlib_cache(cache_dir: Path) -> _StdlibCache | None:
    """Build the stdlib .o cache atomically into cache_dir.

    Compiles into a sibling tempdir, then renames the produced obj/ dir into
    place. Writes metadata.json with the path/relpath info. Touches .ready
    when complete -- readers gate on this marker.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    build_tmp = Path(tempfile.mkdtemp(prefix=".build_", dir=cache_dir))
    try:
        cache = _setup_stdlib_cache(build_tmp)
        if cache is None or not cache.objects:
            return None

        # Move .o files into place. _setup_stdlib_cache writes them into
        # build_tmp/obj/. Rename obj/ into cache_dir/obj/ atomically.
        obj_src = build_tmp / "obj"
        obj_dst = cache_dir / "obj"
        if obj_dst.exists():
            shutil.rmtree(obj_dst)
        obj_src.rename(obj_dst)

        # Rewrite paths to point at the final location
        rebased_objects = [str(obj_dst / Path(p).name) for p in cache.objects]

        metadata = {
            "objects": rebased_objects,
            "cpp_relpaths": sorted(cache.cpp_relpaths),
            "output_hash": cache.output_hash,
            "link_flags": cache.link_flags,
        }
        (cache_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
        (cache_dir / ".ready").touch()
        return _StdlibCache(objects=rebased_objects, cpp_relpaths=cache.cpp_relpaths,
                            output_hash=cache.output_hash, link_flags=cache.link_flags)
    finally:
        if build_tmp.exists():
            shutil.rmtree(build_tmp, ignore_errors=True)


def _get_or_build_persistent_stdlib_cache(root: Path) -> _StdlibCache | None:
    """Get-or-build the shared stdlib cache. Coordinated via fcntl.flock."""
    cache_dir = root / STDLIB_OBJS_DIR / _stdlib_cache_key()
    ready_marker = cache_dir / ".ready"
    # before reading it, so a concurrent sweep sees the entry in use
    mark_cache_entry_used(cache_dir)

    # Fast path: already built
    if ready_marker.exists():
        loaded = _load_persistent_stdlib_cache(cache_dir)
        if loaded is not None:
            return loaded

    cache_dir.mkdir(parents=True, exist_ok=True)
    lock_path = cache_dir / ".lock"
    with open(lock_path, "w") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        # Re-check: another worker/process may have built while we waited
        if ready_marker.exists():
            loaded = _load_persistent_stdlib_cache(cache_dir)
            if loaded is not None:
                return loaded
        _log("stdlib cache: building the stdlib .o files (keyed on the toolchain, "
             "the runtime, the stdlib and the compiler source: the first run on a "
             "machine and the first run after a tpyc edit wait here)...")
        t0 = time.monotonic()
        cache = _build_persistent_stdlib_cache(cache_dir)
        if cache is not None:
            _log(
                f"stdlib cache: built {len(cache.objects)} .o "
                f"({time.monotonic() - t0:.1f}s)"
            )
        return cache


# ---------------------------------------------------------------------------
# Persistent PCH (precompiled header) cache
# ---------------------------------------------------------------------------
# Builds tpy_pch.hpp.gch once per session (per content key) so that every
# per-case main.cpp compile reuses the precompiled runtime headers instead
# of re-parsing the entire tpy.hpp template chain. Major win on cold ccache.

_pch_path: Path | None = None
_pch_initialized: bool = False


def get_pch_header() -> Path | None:
    """Return path to the cached PCH header for tests, building or reusing as needed.

    The .gch file lives next to the .hpp; passing the .hpp via -include lets
    the compiler discover the .gch automatically. Shared with the CLI and the
    REPL through `shared_pch` (an entry per flag set under
    $TPYC_SHARED_CACHE_DIR/pch/<key>/). Returns None if PCH building fails or
    the shared cache root is unwritable -- per-case compiles then fall back
    to parsing the runtime headers from scratch.
    """
    global _pch_path, _pch_initialized
    if _pch_initialized:
        return _pch_path
    _pch_initialized = True

    built: list[float] = []  # the build's start, when one ran

    def on_build() -> None:
        built.append(time.monotonic())
        _log("PCH: building tpy_pch.hpp.gch (once per toolchain and runtime)...")

    try:
        _pch_path = shared_pch(CPP_CONFIG, RUNTIME_DIR, [], on_build=on_build)
    except Exception as exc:
        # Catch broadly (matches get_stdlib_cache): a PCH failure must not
        # abort the worker -- per-case compiles will fall back to parsing
        # the runtime headers from scratch.
        _log(f"WARNING: PCH cache unavailable ({exc}); compiling without PCH", err=True)
        _pch_path = None
    if _pch_path is not None:
        if built:
            _log(f"PCH: built tpy_pch.hpp.gch ({time.monotonic() - built[0]:.1f}s)")
        set_pch_ccache_sloppiness(CPP_CONFIG)
    elif built:
        _log("WARNING: PCH build failed; compiling without PCH", err=True)
    return _pch_path


def get_stdlib_cache() -> _StdlibCache | None:
    """Return the pre-compiled stdlib cache, building or reusing as needed.

    Persists across pytest invocations and is shared across xdist workers via
    a content-addressed dir under $TPYC_SHARED_CACHE_DIR/stdlib-objs/<key>/
    (default $XDG_CACHE_HOME/tpyc/stdlib-objs/<key>/, i.e. ~/.cache/tpyc/
    stdlib-objs/<key>/ on Linux/macOS; %LOCALAPPDATA%\\tpyc\\cache\\stdlib-objs\\
    <key>\\ on Windows). Cache key invalidates when runtime headers, lib/tpy
    stdlib, or C++ build config change. Falls back to a per-process tempdir if
    the shared root is unwritable.
    """
    global _stdlib_cache, _stdlib_cache_initialized
    if _stdlib_cache_initialized:
        return _stdlib_cache
    _stdlib_cache_initialized = True

    try:
        _stdlib_cache = _get_or_build_persistent_stdlib_cache(_shared_cache_root())
        if _stdlib_cache is not None:
            return _stdlib_cache
    except OSError as exc:
        _log(
            f"WARNING: persistent stdlib cache unavailable ({exc}); "
            f"falling back to ephemeral",
            err=True,
        )

    # Fallback: ephemeral per-process build
    cache_dir = Path(tempfile.mkdtemp(prefix="tpyc_stdlib_"))
    atexit.register(shutil.rmtree, str(cache_dir), True)
    try:
        _stdlib_cache = _setup_stdlib_cache(cache_dir)
    except Exception as exc:
        _log(f"WARNING: stdlib pre-compilation failed: {exc}", err=True)
        _stdlib_cache = None
    return _stdlib_cache


@contextlib.contextmanager
def _scratch_cwd():
    """A fresh, empty working directory for one program run.

    Cases write their fixture files by relative name, so this is what keeps
    two cases -- or the exec and cpy runs of one case -- from ever sharing a
    file: every run gets its own directory and nothing it leaves behind is
    seen by the next one.
    """
    d = tempfile.mkdtemp(prefix="tpy-case-")
    try:
        yield Path(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# A hung program would hold its worker, and the rest of the session with it,
# indefinitely; no case runs for more than a few seconds on an idle machine.
RUN_TIMEOUT_S = 300


def _run_program(cmd: list[str], stdin_input: str | None,
                 env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run one case program in a scratch cwd; fail the test if it hangs."""
    with _scratch_cwd() as cwd:
        # Its own process group, so a kill also reaches what it spawned.
        with subprocess.Popen(
                cmd, stdin=subprocess.PIPE if stdin_input is not None else None,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env=env, cwd=str(cwd), start_new_session=True) as proc:
            try:
                stdout, stderr = proc.communicate(stdin_input, timeout=RUN_TIMEOUT_S)
            except BaseException as exc:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                if not isinstance(exc, subprocess.TimeoutExpired):
                    raise
                pytest.fail(
                    f"{cmd[-1]} did not finish within {RUN_TIMEOUT_S}s and was killed.\n"
                    f"--- stdout (tail) ---\n{_output_tail(exc.stdout)}\n"
                    f"--- stderr (tail) ---\n{_output_tail(exc.stderr)}",
                    pytrace=False)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def _output_tail(data: bytes | str | None) -> str:
    # A timeout's partial output is undecoded bytes, possibly cut mid-character.
    if isinstance(data, bytes):
        data = data.decode(errors="replace")
    return (data or "")[-2000:]


def run_cpython(src_file: Path) -> str:
    """Run a TurboPython file with CPython using the test harness."""
    env = os.environ.copy()
    # Only the source dir (for multi-module imports): `tpy` and `tplib` come
    # from the installed tpy-lang, as for a user -- an editable install
    # reaches lib/cpy through its path entry. CPython uses its own stdlib.
    src_dir = src_file.parent
    env["PYTHONPATH"] = str(src_dir)
    # Parity is against exact mode, whatever a developer's shell exports.
    env.pop("TPY_CPYTHON_FAST", None)
    # Pin terminal width so CPython argparse (and any other terminal-aware
    # stdlib code) wraps at the same column we pre-render against. Without
    # this, the cpy phase is non-deterministic across developer terminals.
    env["COLUMNS"] = "80"

    # Same `src/input.txt` stdin fixture the exec phase pipes in, so a case
    # that reads stdin can have a CPython phase at all.
    stdin_input = None
    case_input = src_dir / "input.txt"
    if case_input.exists():
        stdin_input = case_input.read_text()

    result = _run_program([sys.executable, str(src_file)], stdin_input, env)

    if result.returncode != 0:
        stderr_text = _filter_lib_traceback(result.stderr)
        pytest.fail(
            f"CPython execution failed for {src_file} (exit code {result.returncode}).\n"
            f"--- stderr ---\n{stderr_text}",
            pytrace=False,
        )

    return result.stdout


@dataclass
class CompileResult:
    """Result of compiling a TurboPython file."""
    success: bool
    diagnostics: str  # Full diagnostic output
    hpp_path: Path | None = None
    cpp_path: Path | None = None
    # For multi-module compilation: list of (module_name, hpp_path, cpp_path, is_local) tuples
    # is_local=True for modules from the test's src/ dir, False for library modules
    # hpp_path is None for a native_module, cpp_path too unless its init does work
    # This is what exec builds.
    all_modules: list[tuple[str, Path | None, Path | None, bool]] = field(default_factory=list)
    # Non-local modules the case ALSO snapshots (options.json
    # `snapshot_lib_modules`), resolved against what actually compiled. Kept
    # apart from is_local on purpose.
    snapshot_lib_modules: frozenset[str] = frozenset()
    # Failures of the comp-only annotations (# tpyc: type(...), non_null,
    # bounds_safe, is_send, frame_send, mir(...), the per-line MIR facts, ...)
    # of every local module, checked against compiler objects where the
    # compile runs (a forked one returns plain data only).
    annotation_errors: list[str] = field(default_factory=list)
    # Linker flags from `__tpy__` "links"
    link_flags: list[str] = field(default_factory=list)
    # Third-party (link_third_party) build inputs: include dirs for the C
    # bindings, extra link flags (system mode), and bundled C source files
    # to compile into the test binary (e.g. PCRE2 .c files in bundled mode).
    third_party_include_dirs: list[Path] = field(default_factory=list)
    third_party_link_flags: list[str] = field(default_factory=list)
    third_party_c_sources: list[tuple[Path, list[str]]] = field(default_factory=list)
    # Bodies lowered through THIR and the per-face witness counts, for the
    # session's THIR tally (`record_thir_routed` / `record_thir_faces`). A
    # compile that raises fails its case and is not tallied: the tally reads
    # coverage off a green run.
    thir_bodies: int = 0
    thir_faces: dict[str, int] = field(default_factory=dict)
    # `expected/mir.txt`: rendered where the compile ran, since the verdicts
    # themselves do not cross a forked compile's pipe.
    mir_text: str = ""
    # How many operations the check against their records compared
    # (`lowered_operations`), for the session's tally.
    operations: dict[str, int] = field(default_factory=dict)

def _validate_default_int_name(name: str) -> str:
    allowed = {"int32", "int64", "BigInt"}
    if name not in allowed:
        pytest.fail(
            f"Invalid default int '{name}'. Expected one of: {', '.join(sorted(allowed))}"
        )
    return name


_ALLOWED_OPTIONS_KEYS = {"default_int", "plugin", "dsl_opts",
                         "snapshot_lib_modules"}


def _parse_options_file(path: Path) -> dict:
    """Read and validate one options.json file. Returns {} when the
    file is absent. Schema: `default_int` (str), `plugin` (str path
    relative to PROJECT_ROOT), `dsl_opts` (dict[str, str] passed to
    the frontend plugin), `snapshot_lib_modules` (list[str] of glob
    patterns over library module names this case also snapshots)."""
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        pytest.fail(f"{path}: invalid JSON ({e.msg})")
    if not isinstance(raw, dict):
        pytest.fail(f"{path}: expected JSON object")
    unknown = sorted(k for k in raw if k not in _ALLOWED_OPTIONS_KEYS)
    if unknown:
        pytest.fail(f"{path}: unsupported keys: {', '.join(unknown)}")
    if "default_int" in raw:
        if not isinstance(raw["default_int"], str):
            pytest.fail(f"{path}: 'default_int' must be a string")
        _validate_default_int_name(raw["default_int"])
    if "plugin" in raw and not isinstance(raw["plugin"], str):
        pytest.fail(f"{path}: 'plugin' must be a string path")
    if "dsl_opts" in raw:
        if not isinstance(raw["dsl_opts"], dict):
            pytest.fail(f"{path}: 'dsl_opts' must be a dict")
        for k, v in raw["dsl_opts"].items():
            if not isinstance(v, str):
                pytest.fail(
                    f"{path}: dsl_opts {k!r} must be a string value")
    if "snapshot_lib_modules" in raw:
        mods = raw["snapshot_lib_modules"]
        if not isinstance(mods, list) or not all(isinstance(m, str)
                                                 for m in mods):
            pytest.fail(
                f"{path}: 'snapshot_lib_modules' must be a list of "
                f"module-name glob patterns")
    return raw


def load_case_options(case_dir: Path) -> dict:
    """Resolve the effective options for a test case.

    Settings are gathered by walking up from `case_dir` to
    `CASES_DIR`, layering options.json files so that ancestor
    declarations act as defaults and the per-case file overrides
    them. Typical layout: a `tests/cases/<group>/options.json`
    declares the frontend plugin once for every case in the group;
    individual cases drop their own options.json only when they
    need to override a setting (e.g. `default_int`).
    """
    layers: list[Path] = []
    cur = case_dir.resolve()
    stop = CASES_DIR.resolve()
    while True:
        layers.append(cur / "options.json")
        if cur == stop:
            break
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    merged: dict = {}
    # Walk from ancestor to case dir so the case overrides defaults.
    for layer in reversed(layers):
        cfg = _parse_options_file(layer)
        for k, v in cfg.items():
            if k == "dsl_opts" and "dsl_opts" in merged:
                # Merge dsl_opts dicts key-wise so a per-case
                # options.json can override a single key without
                # repeating the rest of the group's settings.
                combined = dict(merged["dsl_opts"])
                combined.update(v)
                merged["dsl_opts"] = combined
            else:
                merged[k] = v
    return merged


def get_case_default_int(case_dir: Path) -> str:
    """Resolve default integer mode for a test case."""
    options = load_case_options(case_dir)
    return _validate_default_int_name(options.get("default_int", "int32"))


def get_case_snapshot_lib_modules(case_dir: Path) -> frozenset[str]:
    """Glob patterns selecting library modules whose generated C++ this
    case ALSO snapshots.

    A bare `import` of a stdlib module never instantiates its generics
    or resumable frames -- those lower at emission time -- so a case
    that USES a module emits richer C++ for it, at that case's own
    options. Naming the module here records that emission next to the
    case. `"*"` takes everything the case compiles, which is how the
    whole library's render is committed.

    Always an explicit declaration, never inferred from the import
    graph: adding an import must not silently start snapshotting a
    module.
    """
    options = load_case_options(case_dir)
    return frozenset(options.get("snapshot_lib_modules", ()))


def snapshot_lib_pattern_hits(mod_name: str,
                              patterns: frozenset[str]) -> set[str]:
    """The patterns `mod_name` satisfies. A name with no metacharacter is
    its own glob, so exact names and patterns take one code path."""
    return {p for p in patterns if fnmatch.fnmatchcase(mod_name, p)}


def plugin_extensions_for(src_file: Path) -> frozenset[str]:
    """Return the source extensions claimed by the frontend plugin
    declared for the test that owns `src_file`, or an empty
    frozenset for plain-Python cases. Used by `tests/test_case.py`
    to strip plugin-claimed extensions when computing the module
    name -- mirrors the logic the CLI runs internally."""
    reg, _ = _frontend_registry_for(src_file)
    if reg is None:
        return frozenset()
    return reg.all_extensions()


def _frontend_registry_for(src_file: Path):
    """Return (registry, extra_lib_dirs) for the test that owns
    `src_file`, or (None, []) for ordinary plain-Python cases.

    The plugin and its options come from the case's effective
    options.json (with walk-up merging from ancestor options.json
    files). Library paths come from the plugin's `library_paths()`
    hook -- conftest no longer hard-codes a frontend.
    """
    cfg = load_case_options(src_file.parent.parent)
    plugin_spec = cfg.get("plugin")
    if not plugin_spec:
        return None, []
    from tpyc.frontend_plugin import FrontendRegistry, load_plugin
    plugin_path = (PROJECT_ROOT / plugin_spec).resolve()
    if not plugin_path.is_file():
        pytest.fail(
            f"plugin file not found at {plugin_path} "
            f"(declared in options.json for {src_file})")
    plugin = load_plugin(str(plugin_path), dict(cfg.get("dsl_opts", {})))
    reg = FrontendRegistry()
    reg.register(plugin)
    extra_lib_dirs = [Path(p).resolve() for p in plugin.library_paths()]
    return reg, extra_lib_dirs


def _accumulated_warnings(compiler) -> list[str]:
    """The warnings sema recorded before a failing compile raised, in the
    order the success path formats them.

    A failure path that returned only the exception would hide them, and a
    case that STARTS failing then reads as a case that lost its warnings --
    which is exactly how a THIR reject was once misread as a vanished copy
    warning. `tpyc --dump-code` prints these ahead of a codegen reject, so a
    reject case's diag.txt matches the CLI again; on the paths where the CLI
    itself drops them (BUGS.md, the fatal-error abort) the snapshot is the
    stricter record. Errors are left out: the raised exception is the case's
    error line, and a recorded copy of it would double up."""
    if compiler is None:
        return []
    # The modules a compile that DIED mid-flight got through, reconstructed
    # from the compiler's own order; the success path passes the modules it
    # returned instead.
    modules = []
    for name in getattr(compiler, "compile_order", None) or ():
        module = getattr(compiler, "modules", {}).get(name)
        if module is not None:
            modules.append(module)
    return [line for diag, line in format_diagnostics(compiler, modules)
            if diag.level != DiagnosticLevel.ERROR]


def _failed(compiler, error_line: str) -> CompileResult:
    """A failed compile's diagnostics: the warnings sema got to first, then
    the error that stopped it."""
    lines = _accumulated_warnings(compiler) + [error_line]
    return CompileResult(success=False, diagnostics="\n".join(lines) + "\n")


def _mir_verdicts(compiler, local_contexts, lib_contexts) -> tuple[
        dict[str, tuple[dict[tuple[int, str], tuple[MIRBodyVerdict, ...]],
                        dict[MIRBodyId, MIRLineFacts | None]]], str,
        dict[str, AnalyzedModule], list]:
    """MIR over the case's own modules, the program `--dump-mir` sees, with
    each local module's keyed verdicts and per-line facts (by module name),
    the `expected/mir.txt` text, each local module's `AnalyzedModule` (the
    printer's input) and the MIR warnings, held for `emit_program` to add
    to the modules' diagnostics once every module printed. The library
    modules the case snapshots get verdicts in a workspace of their own, so
    snapshotting one changes neither the case's verdicts nor its warnings.

    Runs for every case, annotated or not, so a MIR exception surfaces on the
    whole corpus; it propagates as the case's failure (with its traceback),
    never as a compile diagnostic: a MIR defect is not a warning the compiler
    reports. Refusal, incompleteness and conflicts are
    verdicts, checked only where an annotation asks."""
    local: dict[str, tuple[dict[tuple[int, str], tuple[MIRBodyVerdict, ...]],
                           dict[MIRBodyId, MIRLineFacts | None]]] = {}
    per_module: dict[str, tuple[MIRBodyVerdict, ...]] = {}
    try:
        # The phase the build runs, strict: a MIR exception fails the case
        # instead of silently dropping a verdict or the warnings.
        analyzed_modules, held = compiler.mir_verdicts(local_contexts, certify_storage=True,
                                                         strict=True)
        # Field kinds read this compilation's TypeDefs, so the facts are taken
        # with it active.
        with activate_compiler(compiler):
            for mod, _lowered in local_contexts:
                bodies = per_module[mod.name] = analyzed_modules[mod.name].verdicts
                local[mod.name] = (key_mir_verdicts(bodies),
                                   {verdict.body: line_facts(verdict) for verdict in bodies})
        if lib_contexts:
            with compiler.mir_analysis(lib_contexts) as mir:
                for mod, lowered in lib_contexts:
                    per_module[mod.name] = enumerate_bodies(
                        mod.ast, mod.analyzer, lowered, mod.name, mir.definitions, compiler.thir_reject_by_node,
                        mir.workspace)
    except (CompileError, SemanticError, ParseError, CodeGenError) as e:
        # The caller's handlers turn these four into a failed compile with a
        # diagnostic; a MIR failure must stay a test failure.
        raise AssertionError(f"MIR raised a compiler error: {e!r}") from e
    return local, render_mir_text(per_module), analyzed_modules, held


def render_mir_text(per_module: Mapping[str, Iterable[MIRBodyVerdict]]) -> str:
    """`expected/mir.txt`: one line per emitted body, modules by name, each
    module's bodies in `--dump-mir` order."""
    return "".join(f"{v.body.module}::{v.body.declaration}: {v.describe()}\n"
                   for name in sorted(per_module) for v in per_module[name])


def key_mir_verdicts(bodies) -> dict[tuple[int, str], tuple[MIRBodyVerdict, ...]]:
    """Verdicts by (def line, bare name). A def can emit several bodies (an
    `@auto_readonly` clone pair shares its line and name), and an annotation
    on that line must hold for every one of them, so none is dropped."""
    keyed: dict[tuple[int, str], tuple[MIRBodyVerdict, ...]] = {}
    for v in bodies:
        if v.line is not None:
            keyed[(v.line, v.name)] = keyed.get((v.line, v.name), ()) + (v,)
    return keyed


@dataclass(frozen=True)
class CaseRequest:
    """One case's compile as plain data: everything `compile_case` reads
    besides the compiler, so a forked compile server (which runs no pytest
    configuration) gets the switches this process resolved."""
    src_file: Path
    output_dir: Path
    default_int: str = "int32"
    snapshot_lib_modules: frozenset[str] = frozenset()
    update: bool = False
    dep_modes: dict[str, ThirdPartyMode] = field(default_factory=dict)
    codegen_options: CodeGenOptions = field(default_factory=lambda: TEST_CODEGEN_OPTIONS)
    cwd: str = ""


def case_request(src_file: Path, output_dir: Path, default_int: str | None = None,
                 snapshot_lib_modules: frozenset[str] = frozenset()) -> CaseRequest:
    return CaseRequest(
        src_file=src_file, output_dir=output_dir,
        default_int=_validate_default_int_name(default_int or "int32"),
        snapshot_lib_modules=frozenset(snapshot_lib_modules),
        update=UPDATE_EXPECTED, dep_modes=dict(DEP_MODES),
        codegen_options=TEST_CODEGEN_OPTIONS, cwd=os.getcwd())


def compile_with_diagnostics(
        src_file: Path, output_dir: Path, default_int: str | None = None,
        snapshot_lib_modules: frozenset[str] = frozenset()) -> CompileResult:
    """Compile a TurboPython file in this process and capture diagnostics.

    Returns CompileResult with success status, diagnostics, and output paths.
    Warnings are collected but don't cause failure. Errors cause failure.
    Uses Compiler for multi-module support.

    `snapshot_lib_modules` holds glob patterns over the non-local modules the
    caller additionally snapshots; passed in rather than read here so this
    stays usable from harness tests that have no case directory to resolve
    options against.
    """
    return _compile_in_process(
        case_request(src_file, output_dir, default_int, snapshot_lib_modules))


def _compile_in_process(req: CaseRequest) -> CompileResult:
    frontend_registry, extra_lib_dirs = _frontend_registry_for(req.src_file)
    # Plugin libraries come ahead of the implicit TPy stdlib so the
    # search order matches what the CLI uses (`cli._run_cli` slots
    # plugin lib dirs in front of the stdlib for the same reason).
    # Without this, a plugin-shipped module that happens to share a
    # name with a stdlib module would resolve differently under
    # `tpyc foo.pas` vs. `pytest`.
    lib_dirs = list(extra_lib_dirs) + list(DEFAULT_LIB_DIRS)
    compiler = Compiler(req.src_file, default_int=req.default_int, lib_dirs=lib_dirs,
                        frontend_registry=frontend_registry)
    return _tallied(compile_case(compiler, compiler.compile, req))


def _tallied(result: CompileResult) -> CompileResult:
    record_thir_routed(result.thir_bodies)
    record_thir_faces(result.thir_faces)
    _operations.update(result.operations)
    return result


def case_fork_request(req: CaseRequest) -> dict:
    """`compile_case` over `req` as a fork_compile request."""
    return fork_compile.request(compile_case, req.src_file, (req,), cwd=req.cwd,
                                default_int=req.default_int, lib_dirs=DEFAULT_LIB_DIRS)


def compile_for_case(src_file: Path, output_dir: Path, config,
                     default_int: str | None = None,
                     snapshot_lib_modules: frozenset[str] = frozenset()) -> CompileResult:
    """`compile_with_diagnostics` for a test case, forked from a compile
    server holding the analyzed stdlib when that applies (see
    tests/fork_compile.py), in this process otherwise."""
    options = load_case_options(src_file.parent.parent)
    req = case_request(src_file, output_dir, default_int, snapshot_lib_modules)
    if (fork_compile.enabled(config)
            and "plugin" not in options and "dsl_opts" not in options):
        reply = fork_compile.compile_forked(case_fork_request(req))
        if reply is not None:
            return _tallied(fork_compile.result(reply))
    return _compile_in_process(req)


REVIEW_SCRIPTS_DIR = PROJECT_ROOT / "scripts" / "thir_migration" / "review"


def import_program_compile():
    """scripts/thir_migration/review/program_compile.py, the sweeps' compile
    seam. The scripts import it by this name from their own directory, so
    this is the module object they call."""
    if str(REVIEW_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(REVIEW_SCRIPTS_DIR))
    import program_compile
    return program_compile


@pytest.fixture(scope="session")
def sweep_compiles(request):
    """The sweeps' program compiles go through the compile servers, as
    `test_case`'s do; a standalone script run installs no runner and stays
    in-process. Once a sweep module requests it, the runner stays installed
    for the rest of the worker's session."""
    program_compile = import_program_compile()
    program_compile.use(fork_compile.program_runner(request.config))
    yield
    program_compile.use(None)


@dataclass(frozen=True)
class ModuleEmission:
    """One library module's generated sources and the THIR face witnesses
    their generation added."""
    sources: ModuleSources
    faces: dict[str, int]


@dataclass(frozen=True)
class LibraryEmission:
    """A compile server's template library modules, generated once (see
    tests/fork_compile.py), with the program state their C++ depends on
    beyond the modules themselves; `compile_case` writes them instead of
    generating them again when the case's compile has that same state."""
    options: CodeGenOptions
    # Set when a diagnostic reported while generating left `modules` empty.
    diagnostic: str | None
    include_paths: dict[str, str | None]
    return_exception_names: frozenset[str]
    modules: dict[str, ModuleEmission]


def emit_library(compiler: Compiler, run: Callable[[], list[CompiledModule]]) -> LibraryEmission:
    """Generate every library module of the program `run()` analyzes (a
    compile server's empty program: its template's modules) as
    `compile_case` would, and keep the C++ in memory."""
    modules = run()

    def all_diagnostics() -> list[Diagnostic]:
        return [*compiler.diagnostics, *(d for m in modules if m.analyzer is not None
                                         for d in m.analyzer.diagnostics)]

    emitted: dict[str, ModuleEmission] = {}
    before_generating = {id(d) for d in all_diagnostics()}
    for mod in modules:
        if mod.is_entry_point:
            continue
        before = dict(compiler._thir_face_witnesses)
        sources = compiler.generate_module_sources(mod, options=TEST_CODEGEN_OPTIONS)
        faces = {face: n - before.get(face, 0)
                 for face, n in compiler._thir_face_witnesses.items()
                 if n != before.get(face, 0)}
        emitted[mod.name] = ModuleEmission(sources=sources, faces=faces)
    # A diagnostic reported while generating would be missing from a case that
    # writes the stored files instead, so such a template reuses nothing.
    new = [d for d in all_diagnostics() if id(d) not in before_generating]
    if new:
        emitted = {}
    return LibraryEmission(
        options=TEST_CODEGEN_OPTIONS,
        diagnostic=new[0].message if new else None,
        include_paths={name: compiler.include_path_map.get(name) for name in emitted},
        return_exception_names=frozenset(compiler.return_exception_names),
        modules=emitted)


def _reusable_emission(compiler: Compiler, req: CaseRequest) -> dict[str, ModuleEmission]:
    """The stored library modules this case's compile may write instead of
    generating, when it runs in a compile server's child: none unless the
    program left everything their C++ depends on as the server had it."""
    emission = fork_compile.library_emission()
    if emission is None or req.codegen_options != emission.options:
        return {}
    # A program module whose header path collided with a template module's
    # renames it (`Compiler._build_include_path_map`).
    if any(compiler.include_path_map.get(name) != path
           for name, path in emission.include_paths.items()):
        return {}
    # Keyed by bare name and read by sema (BUGS.md#return-exception-bare-name),
    # which analyzed the template's library modules before these names.
    if not compiler.return_exception_names <= emission.return_exception_names:
        return {}
    return emission.modules


def _write_emission(stored: ModuleEmission, layout: BuildLayout, mod_name: str,
                    compiler: Compiler) -> tuple[Path | None, Path | None]:
    """`generate_code`'s effect for a stored library module."""
    paths = compiler.write_module_sources(stored.sources, layout, mod_name)
    # Only the face witnesses are replayed: `compile_case` reads the routed
    # body count before the library modules, so it never counted theirs.
    for face, n in stored.faces.items():
        compiler._thir_face_witnesses[face] = compiler._thir_face_witnesses.get(face, 0) + n
    return paths


def compile_case(compiler: Compiler, run: Callable[[], list[CompiledModule]],
                 req: CaseRequest) -> CompileResult:
    """The body of one case's compile, in this process or in a forked child:
    `run()` analyzes the program and returns its modules; then diagnostics,
    codegen into `req.output_dir`, MIR, and the annotation checks that read
    live compiler objects (their errors are returned for the caller to raise
    where it raises the others)."""
    src_file, output_dir = req.src_file, req.output_dir
    thir_bodies = 0
    thir_faces: dict[str, int] = {}
    try:
        compiled_modules = run()

        # Collect diagnostics from compiler and all analyzers
        reported = format_diagnostics(compiler, compiled_modules)
        all_diags = [line for _, line in reported]
        # The verdict comes off the SAME set that is reported, driver
        # diagnostics included: a frontend-plugin parse error is an ERROR on
        # `compiler.diagnostics` and does not raise (`compiler.compile()`
        # records it and returns), so counting only the module analyzers read
        # a plugin syntax error as a successful compile and walked on into
        # codegen.
        has_errors = any(d.level == DiagnosticLevel.ERROR for d, _ in reported)
        diagnostics = "\n".join(all_diags) + "\n" if all_diags else ""

        if has_errors:
            return CompileResult(success=False, diagnostics=diagnostics)

        # The emitted C++ feeds exec and is byte-compared to the COMMITTED
        # snapshot -- that snapshot is the oracle.
        entry_module = next(m for m in compiled_modules if m.is_entry_point)
        src_dir = src_file.parent.resolve()
        local_mods = []
        lib_mods = []
        for mod in compiled_modules:
            try:
                mod.path.resolve().relative_to(src_dir)
            except ValueError:
                lib_mods.append(mod)
            else:
                local_mods.append(mod)

        reusable = _reusable_emission(compiler, req)
        layout = BuildLayout(output_dir, entry_module.name)
        hits_of = {mod.name: snapshot_lib_pattern_hits(mod.name, req.snapshot_lib_modules)
                   for mod in lib_mods}
        # A snapshotted module is generated, so its snapshot pins this
        # program's own generation.
        generated_libs = [mod for mod in lib_mods
                          if reusable.get(mod.name) is None or hits_of[mod.name]]
        local_names = {mod.name for mod in local_mods}
        mir_out: dict = {}
        operations: dict[str, int] = {}

        def run_mir(compiler, lowered):
            # The case's own modules, and the snapshotted library modules
            # in a workspace of their own.
            check_operation_records([m for m, _low in lowered])
            operations.update(check_lowered_operations(
                lowered, "/".join(src_file.parts[-4:-2]), local_names))
            local_contexts = [(m, low) for m, low in lowered if m.name in local_names]
            lib_contexts = [(m, low) for m, low in lowered
                            if m.name not in local_names and hits_of.get(m.name)]
            (mir_out["by_module"], mir_out["text"], analyzed_modules,
             held) = _mir_verdicts(compiler, local_contexts, lib_contexts)
            return analyzed_modules, held

        # Every module this case generates lowers, in dependency order, MIR
        # analyzes them, then every one prints.
        generated = local_names | {mod.name for mod in generated_libs}
        try:
            with copy_verdict.recording():
                emission = compiler.emit_program(
                    [mod for mod in compiled_modules if mod.name in generated],
                    req.codegen_options, mir=run_mir,
                    keep=lambda m: m.name in local_names or bool(hits_of.get(m.name)))
        finally:
            done = compiler.program_emission
            thir_bodies = sum(m.lowered.stats.routed_bodies
                              for m in (done.modules if done is not None else ())
                              if m.compiled.name in local_names and m.lowered is not None)
        emitted = {m.compiled.name: m for m in emission.modules}
        all_modules = []
        for mod in local_mods:
            # A native_module emits no header; a .cpp only when its init does work
            hpp_path, cpp_path = compiler.write_module_sources(
                emitted[mod.name].sources, layout, mod.name)
            all_modules.append((mod.name, hpp_path, cpp_path, True))
        snapshot_lib: set[str] = set()
        matched_patterns: set[str] = set()
        lib_paths: dict[str, tuple[Path | None, Path | None]] = {}
        for mod in lib_mods:
            hits = hits_of[mod.name]
            if mod.name in emitted:
                hpp_path, cpp_path = compiler.write_module_sources(
                    emitted[mod.name].sources, layout, mod.name)
            else:
                hpp_path, cpp_path = _write_emission(reusable[mod.name], layout, mod.name, compiler)
            all_modules.append((mod.name, hpp_path, cpp_path, False))
            lib_paths[mod.name] = (hpp_path, cpp_path)
            if hits:
                snapshot_lib.add(mod.name)
                matched_patterns |= hits

        # A pattern that matched nothing would silently stop snapshotting the
        # modules it meant -- a rename must break the case, not quietly narrow
        # its coverage.
        unresolved = sorted(set(req.snapshot_lib_modules) - matched_patterns)
        if unresolved:
            local_names = [n for n, _h, _c, loc in all_modules if loc]
            hit_local = any(snapshot_lib_pattern_hits(n, frozenset(unresolved))
                            for n in local_names)
            hint = ("; it matches a module of this case, already snapshotted"
                    if hit_local else
                    "; this case compiles no library module by that name")
            pytest.fail(
                f"options.json snapshot_lib_modules has "
                f"{', '.join(unresolved)}, which matched no library module "
                f"compiled for {src_file}{hint}",
                pytrace=False)

        # Read after the library emit so a library module's faces count too.
        thir_faces = dict(compiler._thir_face_witnesses)

        mir_by_module, mir_text = mir_out["by_module"], mir_out["text"]
        # MIR's warnings joined sema's: the diagnostics are read again.
        diagnostics = "".join(f"{line}\n" for _, line in format_diagnostics(compiler, compiled_modules))

        # Return paths for the entry point module
        hpp_path = layout.hpp_path(entry_module.name)
        cpp_path = layout.cpp_path(entry_module.name)
        # The checks over facts held by compiler objects run here, where the
        # objects are; they feed no snapshot, so update mode skips them. Every
        # local module is checked against its own facts, as the ok/error/
        # warning annotations are checked in every file.
        annotation_errors: list[str] = []
        if not req.update:
            # is_send()/is_sync() consult the active compiler's dynamic
            # TypeDef view, so the walk must run inside the compiler context.
            with activate_compiler(compiler):
                for mod in local_mods:
                    verdicts, line_facts_ = mir_by_module.get(mod.name, ({}, {}))
                    annotation_errors.extend(validate_module_annotations(
                        mod.path.resolve(), src_dir,
                        mod.analyzer.ctx if mod.analyzer else None,
                        verdicts, line_facts_))
                case = src_dir.parent
                annotation_errors.extend(copy_verdict.check_emission(
                    [m for name, m in emitted.items()
                     if name in local_names or hits_of[name]],
                    case.relative_to(CASES_DIR).as_posix()
                    if case.is_relative_to(CASES_DIR) else case.name))
                annotation_errors.extend(settled_compare.check_emission(
                    [m for name, m in emitted.items()
                     if name in local_names or hits_of[name]]))
        link_flags = compiler.collect_link_flags(CPP_CONFIG.target_platform)
        # Resolve third-party deps for this case's own imports; modes come
        # from --dep-mode (default: bundled).
        tp_plan = resolve_build_plan(
            dep_names=compiler.collect_third_party_deps(CPP_CONFIG.target_platform),
            runtime_cpp_dir=RUNTIME_DIR.parent,
            modes=req.dep_modes,
        )
        return CompileResult(success=True, diagnostics=diagnostics, hpp_path=hpp_path, cpp_path=cpp_path,
                             snapshot_lib_modules=frozenset(snapshot_lib),
                             all_modules=all_modules,
                             annotation_errors=annotation_errors,
                             link_flags=link_flags,
                             third_party_include_dirs=list(tp_plan.extra_include_dirs),
                             third_party_link_flags=list(tp_plan.extra_link_flags),
                             third_party_c_sources=list(tp_plan.c_sources),
                             thir_bodies=thir_bodies, thir_faces=thir_faces, mir_text=mir_text,
                             operations=operations)

    except (CompileError, SemanticError, ParseError, CodeGenError) as e:
        if isinstance(e, (SemanticError, CodeGenError)) and e.filename is not None:
            # The compiler stamps an imported module's error with a
            # cwd-relative path; diag.txt and the annotations name the
            # bare basename on every host.
            e.filename = Path(e.filename).name
        line = e.format() if isinstance(e, CompileError) else e.format(src_file.name)
        # A codegen error in a library module may come after the case's
        # own bodies were lowered, and those count.
        return dataclasses.replace(_failed(compiler, line),
                                   thir_bodies=thir_bodies, thir_faces=thir_faces)


@dataclass
class RunResult:
    """Result of running a compiled program."""
    success: bool      # exit code == 0
    stdout: str
    stderr: str
    returncode: int
    cpp_build_failed: bool = False


def pytest_addoption(parser):
    """Register custom pytest options."""
    parser.addoption(
        "--force-exec",
        action="store_true",
        default=False,
        help="Run exec and cpython phases unconditionally, bypassing fingerprint-based auto-skip.",
    )
    parser.addoption(
        "--no-exec",
        action="store_true",
        default=False,
        help=(
            "Skip the exec phase (C++ build + run) entirely; comp and cpy "
            "phases still run. Fast iteration when only diagnostics/codegen "
            "matter. Mutually exclusive with --force-exec."
        ),
    )
    parser.addoption(
        "--no-cpy",
        action="store_true",
        default=False,
        help=(
            "Skip the CPython-parity phase (comp + exec still run). CPython "
            "output is toolchain-independent, so the nightly's C++-toolchain "
            "rows pass this and let a dedicated CPython-version axis own "
            "parity instead of re-checking it on every toolchain."
        ),
    )
    parser.addoption(
        "--build-only",
        action="store_true",
        default=False,
        help=(
            "Build (compile+link) every case's binary but skip the run, the "
            "output/panic compare, and the cpy phase. Never reads or writes "
            "the exec-results cache. Engages AUTOMATICALLY when the --cxx "
            "toolchain targets a different OS (cross builds cannot run "
            "here); the flag is the manual just-check-it-links mode. "
            "Mutually exclusive with --no-exec and --update-snapshots."
        ),
    )
    parser.addoption(
        "--clean",
        action="store_true",
        default=False,
        help=(
            "Wipe shared PCH and stdlib object caches before running. Implies --force-exec. "
            "Use to recover from suspected cache corruption or to re-verify runtime builds."
        ),
    )
    parser.addoption(
        "--update-snapshots",
        action="store_true",
        default=False,
        help=(
            "Regenerate expected files (diag.txt, generated code, output.txt, .fingerprints) "
            "instead of comparing. Implies --force-exec. Equivalent to UPDATE_EXPECTED=1."
        ),
    )
    parser.addoption(
        "--no-ccache",
        action="store_true",
        default=False,
        help="Do not invoke ccache for this run. Does not wipe the ccache store.",
    )
    parser.addoption(
        "--cxx",
        default="auto",
        help=(
            "C++ toolchain for the exec phase (mirrors `tpyc --cxx`): auto, "
            "list, gcc, gcc-14, clang, clang-19, zig, ... (default: auto). "
            "Switching toolchain re-keys the stdlib/PCH/exec caches, so the "
            "next run re-verifies under the new compiler."
        ),
    )
    parser.addoption(
        "--no-fork-compile",
        action="store_true",
        default=False,
        help=(
            "Compile every case in the worker process instead of forking it "
            "from a compile server that holds the analyzed stdlib "
            "(tests/fork_compile.py). Forking is Linux-only."
        ),
    )
    parser.addoption(
        "--dep-mode",
        action="append",
        default=[],
        metavar="LIB=MODE",
        help=(
            "Third-party dependency mode override for the exec build, "
            "mirroring `tpyc --<lib>=<mode>`: e.g. --dep-mode pcre2=system. "
            "Repeat or comma-separate for multiple libs. Modes: bundled, "
            "system (default: each lib's default, bundled). "
            "Applies to tests/cases; the interop harness keeps CLI defaults."
        ),
    )


def _cgroup_cpu_quota() -> int | None:
    """Return the effective CPU quota from cgroup v2, or None if unlimited/unavailable.

    Docker --cpus=N sets /sys/fs/cgroup/cpu.max to "<quota> <period>" where
    quota / period is the fractional CPU allowance. os.cpu_count() ignores
    this, so pytest-xdist's "-n auto" over-provisions workers in containers.
    """
    try:
        content = Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        return None
    parts = content.split()
    if len(parts) != 2 or parts[0] == "max":
        return None
    try:
        quota = int(parts[0])
        period = int(parts[1])
    except ValueError:
        return None
    if quota <= 0 or period <= 0:
        return None
    # Round up: e.g. quota=150000, period=100000 -> 2 CPUs
    return max(1, (quota + period - 1) // period)


def _exec_flag_conflict(*, no_exec: bool, build_only: bool, force_exec: bool,
                        clean: bool, updating: bool) -> str | None:
    """Return the error message for a conflicting exec-flag combination, or
    None. Extracted from pytest_configure so the flag-conflict logic is
    unit-testable. `updating` is the resolved --update-snapshots /
    UPDATE_EXPECTED state."""
    if no_exec and (force_exec or clean or updating):
        return "--no-exec conflicts with --force-exec/--clean/--update-snapshots"
    if build_only and no_exec:
        return "--build-only conflicts with --no-exec (one builds, one skips building)"
    if build_only and updating:
        return ("--build-only conflicts with --update-snapshots: regenerating "
                "output.txt/panic.txt requires running the binaries")
    return None


def resolve_update_flag(config, *, is_master: bool, env_set: bool) -> bool:
    """Whether this process updates snapshots. On the controller an
    UPDATE_EXPECTED env var becomes the typed --update-snapshots flag, so the
    workers xdist starts from the invocation args (local and remote alike)
    receive it; every process then answers from the flag it was given, or
    from the env var a local worker still inherits."""
    typed = bool(config.getoption("--update-snapshots"))
    if is_master and env_set and not typed:
        config.option.update_snapshots = True
        # invocation_params is a plain attribute of Config, so it can be
        # replaced with a copy that carries the flag.
        params = config.invocation_params
        config.invocation_params = pytest.Config.InvocationParams(
            args=(*params.args, "--update-snapshots"), plugins=params.plugins, dir=params.dir)
        typed = True
    return typed or env_set


def _sweep_shared_cache() -> None:
    """Best effort: the run goes on whether or not the sweep could run."""
    sweep = sweep_shared_cache_best_effort(lambda msg: _log(msg, err=True),
                                           _shared_cache_root())
    if sweep is None:
        return
    if sweep.removed or sweep.markers:
        _log(f"cache sweep: removed {sweep.removed} entries unused for "
             f"{sweep.entry_age // 86400}+ days and {sweep.markers} exec markers unused "
             f"for {sweep.marker_age // 86400}+ days ({sweep.freed / 1e9:.1f} GB)")
    if sweep.failed:
        _log(f"cache sweep: could not remove {len(sweep.failed)} entries "
             f"(e.g. {sweep.failed[0]})", err=True)


def pytest_configure(config):
    """Print ccache status; manage session fingerprint file."""
    global UPDATE_EXPECTED  # assigned below; declared here so the guard can read it

    is_master = os.environ.get("PYTEST_XDIST_WORKER") is None
    # Switches a worker needs travel as typed command-line args: that is all
    # xdist hands a worker (its config is rebuilt from invocation_params.args;
    # option values set here do not ship), and os.environ reaches only the
    # local popen workers, never one on a remote host. So the env-var form
    # of --update-snapshots is turned into the typed flag on the controller,
    # and each process derives its own state from the flag it received.
    updating = resolve_update_flag(config, is_master=is_master, env_set=UPDATE_EXPECTED)
    UPDATE_EXPECTED = updating

    # Parsed before the xdist-worker early return -- workers do the
    # per-case compiles, so they need the same modes and switches.
    try:
        dep_modes = _parse_dep_modes(config.getoption("--dep-mode"))
    except ValueError as exc:
        pytest.exit(str(exc), returncode=1)
    DEP_MODES.clear()
    DEP_MODES.update(dep_modes)
    if config.getoption("--no-ccache"):
        # Every compile path is gated on CPP_CONFIG.ccache, so flipping it
        # to False is sufficient -- we stop prepending `ccache` entirely
        # rather than spawning it with CCACHE_DISABLE=1 as a pass-through.
        CPP_CONFIG.ccache = False

    # Every process resolves --cxx by name against its own toolchains, so a
    # session is one toolchain everywhere or fails on the host lacking it
    # (a worker on a remote host cannot use a compiler path resolved here).
    cxx_opt = config.getoption("--cxx")
    if cxx_opt == "list":
        list_compilers()
        pytest.exit("--cxx list", returncode=0)
    if cxx_opt != "auto":
        try:
            chosen = CppCompilerConfig.from_env(cxx=cxx_opt)
        except CompilerNotFoundError as exc:
            pytest.exit(str(exc), returncode=1)
        chosen.warn_flags = strict_warn_flags(chosen.compiler)
        # Mutate in place so every module-level CPP_CONFIG reference sees it.
        CPP_CONFIG.use_compiler(chosen.compiler)
        CPP_CONFIG.std = chosen.std
        CPP_CONFIG.extra_flags = chosen.extra_flags
        CPP_CONFIG.ccache = chosen.ccache and not config.getoption("--no-ccache")
        CPP_CONFIG.warn_flags = chosen.warn_flags
        # The cache-key memoizers read CPP_CONFIG; drop any value computed
        # against the pre-mutation toolchain so the new --cxx re-keys cleanly.
        _stdlib_cache_key.cache_clear()
        fast_linker_flags.cache_clear()

    # Every process, so a remote worker sweeps its own host's cache; the
    # sweep's hourly stamp and lock keep it to one per machine.
    if not config.getoption("--clean"):
        _sweep_shared_cache()

    if not is_master:
        return

    exec_conflict = _exec_flag_conflict(
        no_exec=config.getoption("--no-exec"),
        build_only=config.getoption("--build-only"),
        force_exec=config.getoption("--force-exec"),
        clean=config.getoption("--clean"),
        updating=updating,
    )
    if exec_conflict:
        pytest.exit(exec_conflict, returncode=1)

    # After --cxx resolution so the probe sees the final compiler.
    if exec_is_cross() and updating:
        pytest.exit("cannot --update-snapshots with a cross toolchain: the "
                    "binaries cannot run here to produce output.txt",
                    returncode=1)

    if config.getoption("--clean"):
        root = _shared_cache_root()
        wiped = []
        for sub in CACHE_DIRS:
            target = root / sub
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
                wiped.append(sub)
        if wiped:
            _log(f"--clean: wiped {root}/{{{','.join(wiped)}}}")
        else:
            _log(f"--clean: no cache dirs to wipe under {root}")

    if UPDATE_EXPECTED:
        # Refresh the single source-of-truth session fingerprint file once on
        # the master process. Workers see it via the file system.
        write_session_fingerprints(compute_session_fingerprints())
        return

    # Normal mode: warn when the recorded cpy-stub fingerprint is stale so the
    # user refreshes -- the CPython phase is still gated on committed
    # fingerprints, so a stale stub hash makes it re-run for every applicable
    # case. The exec phase is gated on the local exec cache now, so runtime /
    # libtpy drift no longer forces re-runs here. Skipped silently when no
    # session file exists (first-ever bootstrap).
    recorded = read_session_fingerprints()
    if recorded and compute_session_fingerprints()["cpy_stubs"] != recorded.get("cpy_stubs"):
        # This start-of-session line scrolls off the top of a long run, so also
        # record it for the end-of-run banner (surfaced in terminal_summary).
        _session_stale["cpy_stubs"] = True
        _log(
            "WARNING: cpy-stub fingerprint stale; the CPython phase will re-run "
            "for every applicable case. Refresh via update_snapshots.py.",
            err=True,
        )

    # Pre-warm persistent caches on master before workers spawn so each
    # worker hits the on-disk fast path immediately rather than serializing
    # on LOCK_EX. Without this, the first exec-phase test in each worker
    # would appear to take ~cache-build-time (~20s cold) even though the
    # actual test is quick. --no-exec runs no exec phase, so skip the build
    # (and every other exec-cache path below) -- it then needs no C++
    # toolchain at all, so a --no-exec-only run can omit the compiler.
    no_exec = config.getoption("--no-exec")
    if not no_exec:
        get_pch_header()
        get_stdlib_cache()

    # Forced modes re-verify every case by flag (the report header says so),
    # so only announce a shared-input change in normal mode -- but always
    # refresh the recorded signature so the next run has a baseline.
    forced = config.getoption("--force-exec") or config.getoption("--clean")
    if should_record_exec_env(no_exec=no_exec,
                              build_only=config.getoption("--build-only"),
                              is_cross=exec_is_cross()):
        report_exec_env_change(announce=not forced)


def pytest_report_header(config):
    """Static toolchain / build-mode summary, under the session-starts bar.

    Runs after pytest_configure (so CPP_CONFIG reflects --cxx / --no-ccache)
    and once on the xdist controller -- no manual worker guard needed. Live
    build progress stays in pytest_configure since it must print as it happens.
    """
    # Each line: current state first, then the flag that changes it.
    if config.getoption("--no-ccache"):
        ccache_state = "ccache disabled via --no-ccache"
    elif CPP_CONFIG.ccache:
        ccache_state = "using ccache  (--no-ccache to disable)"
    else:
        ccache_state = "ccache not found (install for faster re-runs)"

    if config.getoption("--no-exec"):
        exec_state = "skipped via --no-exec (comp + cpy only)"
    elif exec_is_cross():
        exec_state = (f"build-only, no run/compare/cpy (toolchain targets "
                      f"{exec_target_os()}; binaries cannot run here)")
    elif config.getoption("--build-only"):
        exec_state = "build-only: compile+link every case, no run/compare/cpy"
    elif config.getoption("--update-snapshots"):
        exec_state = "regenerating snapshots"
    elif config.getoption("--clean"):
        exec_state = "caches wiped, re-verifying every case"
    elif config.getoption("--force-exec"):
        exec_state = "re-verifying every case (forced)"
    else:
        exec_state = "verify-once-then-cache per case"

    # Short lines (hints on their own indented lines) so nothing wraps at ~80 cols.
    dep_mode_lines = []
    if DEP_MODES:
        modes = ", ".join(f"{lib}={mode}" for lib, mode in sorted(DEP_MODES.items()))
        dep_mode_lines = [f"{_LOG_PREFIX} dep modes: {modes} (via --dep-mode)"]
    return [
        f"{_LOG_PREFIX} toolchain: {CPP_CONFIG.compiler_name}",
        f"{_LOG_PREFIX}   --cxx=<gcc|clang|gcc-14|zig|...> or --cxx=list to enumerate",
        *dep_mode_lines,
        f"{_LOG_PREFIX} C++ compilation: {ccache_state}",
        f"{_LOG_PREFIX} exec: {exec_state}",
        f"{_LOG_PREFIX}   --force-exec re-run all / --no-exec skip / --clean wipe caches",
        f"{_LOG_PREFIX}   --update-snapshots regenerate expected",
    ]


def pytest_xdist_auto_num_workers(config):
    """Cap '-n auto' to the cgroup v2 CPU quota.

    Under Docker --cpus=N, /sys/fs/cgroup/cpu.max enforces fractional CPU
    allowance but os.cpu_count() (which xdist uses by default) ignores it.
    Without this cap, xdist spawns one worker per visible core and they
    fight over the smaller quota, adding context-switch overhead.
    Returning None falls back to xdist's default behavior.
    """
    quota_cpus = _cgroup_cpu_quota()
    if quota_cpus is None:
        return None
    visible = os.cpu_count() or 1
    if quota_cpus < visible:
        _log(
            f"xdist: capping workers to {quota_cpus} "
            f"(cgroup v2 CPU quota; {visible} cores visible)"
        )
        return quota_cpus
    return None


def find_extra_src_files(case_dir: Path) -> list[Path]:
    """Find extra C++ source files in the test's src/ directory.

    These are compiled alongside the generated C++ to provide stub
    implementations for native functions.
    """
    src_dir = case_dir / "src"
    return sorted(src_dir.glob("*.cpp"))


def find_extra_include_dirs(case_dir: Path) -> list[Path]:
    """Find extra include directories for C++ compilation.

    If the test's src/ directory contains .h files (e.g., native type
    definitions for interop tests), returns it as an include directory.
    """
    src_dir = case_dir / "src"
    if any(src_dir.glob("*.hpp")) or any(src_dir.glob("*.h")):
        return [src_dir]
    return []


def find_force_includes(case_dir: Path) -> list[Path]:
    """Find headers to force-include before all generated code.

    Returns .h files from the test's src/ directory. These are injected
    via -include so that native type definitions are visible in generated
    headers without needing `__tpy__` "includes".
    """
    src_dir = case_dir / "src"
    return sorted(src_dir.glob("*.hpp"))


# ---------------------------------------------------------------------------
# Fingerprint helpers
# ---------------------------------------------------------------------------
# Fingerprints record what inputs produced the expected runtime output. They
# split into two layers:
#
# Session-level (tests/.session_fingerprints.json, single source of truth):
#   - runtime    -- hash of runtime/cpp/include/** (affects every binary)
#   - libtpy     -- hash of lib/tpy/**             (stdlib source compiled into
#                                                   every binary; the user's
#                                                   main.cpp snapshot won't
#                                                   reflect stdlib-only codegen
#                                                   changes, so exec must re-run)
#   - cpy_stubs  -- hash of lib/cpy/tpy/**         (affects every CPython run)
#
# Per-case (tests/cases/<case>/expected/.fingerprints, optional keys):
#   - extra_src  -- hash of hand-written case_dir/src/*.{cpp,hpp,h} files
#                   (native-interop companion sources; omitted when there are none)
#   - main       -- hash of main.py
#   - cpy_src    -- hash of the case's other *.py under src/ (recursively) and
#                   src/input.txt (omitted when there are none)
#
# Skip exec when: runtime + libtpy + extra_src all match recorded AND output exists.
# Skip cpy  when: cpy_stubs + main + cpy_src all match recorded AND output.txt exists.
# Generated code is verified to match expected/include + expected/src in the
# comp phase, so the binary derived from those would be identical too.

_FINGERPRINT_FILE = ".fingerprints"
SESSION_FINGERPRINT_FILE = TESTS_DIR / ".session_fingerprints.json"


@functools.cache
def _runtime_hash() -> str:
    """Hash of all runtime headers under runtime/cpp/include/, TPy-owned
    runtime .cpp files under runtime/cpp/src/, and vendored third_party/
    source trees. Session-cached.

    Including third_party/ ensures that bumping a vendored library version
    (PCRE2 etc.) invalidates the stdlib .o cache automatically, so the
    next test run rebuilds with the new sources. Including src/ does the
    same for TPy-owned runtime helpers.
    """
    files = sorted(p for p in RUNTIME_DIR.rglob("*") if p.is_file())
    runtime_src_dir = RUNTIME_DIR.parent / "src"
    if runtime_src_dir.is_dir():
        files += sorted(p for p in runtime_src_dir.rglob("*") if p.is_file())
    third_party_dir = RUNTIME_DIR.parent / "third_party"
    if third_party_dir.is_dir():
        files += sorted(p for p in third_party_dir.rglob("*") if p.is_file())
    return hash_files(files, PROJECT_ROOT)


@functools.cache
def _cpy_stubs_hash() -> str:
    """Hash of the CPython stub tree: lib/cpy/tpy/** plus any root-level
    lib/cpy/*.py. Session-cached. Both feed every CPython run, so a change
    to either must re-key the cpy fingerprints."""
    stubs = sorted((CPY_LIB_DIR / "tpy").rglob("*.py"))
    stubs += sorted(CPY_LIB_DIR.glob("*.py"))
    return hash_files(stubs, PROJECT_ROOT)


def compute_session_fingerprints() -> dict[str, str]:
    """Compute current session-level fingerprints (runtime + libtpy + cpy stubs)."""
    return {
        "runtime": _runtime_hash(),
        "libtpy": _libtpy_hash(),
        "cpy_stubs": _cpy_stubs_hash(),
    }


def read_session_fingerprints() -> dict[str, str]:
    """Read tests/.session_fingerprints.json. Returns empty dict when missing/malformed."""
    if not SESSION_FINGERPRINT_FILE.exists():
        return {}
    try:
        data = json.loads(SESSION_FINGERPRINT_FILE.read_text())
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def write_session_fingerprints(fingerprints: dict[str, str]) -> None:
    """Atomically write the session fingerprint file."""
    payload = json.dumps(fingerprints, indent=2, sort_keys=True) + "\n"
    tmp = SESSION_FINGERPRINT_FILE.with_suffix(".json.tmp")
    tmp.write_text(payload)
    tmp.replace(SESSION_FINGERPRINT_FILE)


def compute_extra_src_fingerprint(case_dir: Path) -> str | None:
    """Hash of hand-written C++ files in case_dir/src/ (native-interop companions).

    Picks up the same .cpp/.hpp/.h files as find_extra_src_files / find_force_includes.
    Returns None when there are no such files (most cases).
    """
    src_dir = case_dir / "src"
    inputs: list[Path] = []
    for pattern in ("*.cpp", "*.hpp", "*.h"):
        inputs.extend(src_dir.glob(pattern))
    if not inputs:
        return None
    inputs.sort()
    return hash_files(inputs, PROJECT_ROOT)


def compute_cpy_fingerprints(main_src: Path) -> dict[str, str]:
    """The per-case keys of every source the CPython run reads: `main` is the
    sha256 of the entry module; `cpy_src` hashes the case's other `*.py`
    modules under src/ (recursively) and the `src/input.txt` stdin fixture,
    and is omitted when there are none (most cases)."""
    src_dir = main_src.parent
    others = sorted(set(src_dir.rglob("*.py")) - {main_src})
    stdin_fixture = src_dir / "input.txt"
    if stdin_fixture.exists():
        others.append(stdin_fixture)
    fps = {"main": hashlib.sha256(main_src.read_bytes()).hexdigest()}
    if others:
        fps["cpy_src"] = hash_files(others, src_dir)
    return fps


def read_fingerprints(case_dir: Path) -> dict[str, str]:
    """Read expected/.fingerprints. Returns empty dict when missing/malformed."""
    path = case_dir / "expected" / _FINGERPRINT_FILE
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def write_fingerprints(case_dir: Path, fingerprints: dict[str, str]) -> None:
    """Write expected/.fingerprints as JSON, or remove it when empty."""
    path = case_dir / "expected" / _FINGERPRINT_FILE
    if not fingerprints:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fingerprints, indent=2, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# Local exec-pass cache (gitignored, content-addressed)
# ---------------------------------------------------------------------------
# Exec skip is local, not committed: a committed fingerprint records what
# produced a snapshot, not whether the C++ build+run passes on THIS toolchain.
# A marker named by the full input set (toolchain + runtime + stdlib +
# generated code + companions + link flags + stdin fixture) means "this exact
# build ran green here". Pure content-addressing makes it safe to share across
# worktrees -- identical cases dedup, divergent ones can't collide.

def _exec_results_dir() -> Path:
    return _shared_cache_root() / EXEC_RESULTS_DIR


def merge_link_flags(case_flags: list[str], cache_flags: list[str]) -> list[str]:
    """Case-own third-party link flags + the stdlib cache's (system-mode)
    flags, order-preserving and deduped. Every case links the full cache .o
    set, so the cache's flags apply imported-or-not."""
    return list(case_flags) + [f for f in cache_flags if f not in case_flags]


def exec_target_os() -> str:
    """OS the exec-phase toolchain targets."""
    return CPP_CONFIG.target_platform


def exec_is_cross() -> bool:
    """True when exec builds target a different OS than the host: the
    binaries cannot run here, so the exec phase auto-degrades to
    build-only."""
    return exec_target_os() != host_os()


def plan_exec_phase(*, no_exec: bool, build_only: bool, force_exec: bool,
                    expected_exists: bool, marker_hit: bool) -> str:
    """Pure per-case exec-phase decision: 'disabled' | 'skipped' | 'build' |
    'build+run'.

    'build' (--build-only) compiles+links but never runs; it ignores the
    marker cache in BOTH directions -- no skip on a hit (the mode's answer
    must be current) and no pass recorded (built != ran green) -- and it
    outranks --force-exec (redundant but allowed). 'disabled' (--no-exec)
    outranks everything; the no_exec+build_only combination is rejected by
    _exec_flag_conflict before this is reached."""
    if no_exec:
        return "disabled"
    if build_only:
        return "build"
    if not force_exec and expected_exists and marker_hit:
        return "skipped"
    return "build+run"


def cpy_phase_applicable(*, build_only: bool, no_cpy: bool, is_panic: bool,
                         no_cpython_marker: bool, output_exists: bool) -> bool:
    """Pure per-case CPython-parity-phase decision (mirrors plan_exec_phase
    so the multi-flag gate is unit-testable). Skipped for: build-only / cross
    (toolchain check only, parity covered by ordinary runs), --no-cpy (the
    nightly's C++-toolchain rows, where a dedicated CPython-version axis owns
    parity), a panic case (compared against panic.txt, not output.txt), a
    no_cpython.txt marker, or a case with no committed output.txt."""
    return (not build_only and not no_cpy and not is_panic
            and not no_cpython_marker and output_exists)


def should_record_exec_env(*, no_exec: bool, build_only: bool,
                           is_cross: bool) -> bool:
    """Pure decision: does this run record/announce the shared exec-env
    signature (which itself builds the stdlib cache via _exec_shared_env)?
    Only when the run actually exercises exec -- --no-exec / --build-only / a
    cross toolchain neither read nor write exec state. Recording there would,
    for --no-exec, defeat the toolchain-free skip, and for build-only make the
    NEXT normal run announce a spurious whole-suite re-verify."""
    return not no_exec and not build_only and not is_cross


def compute_exec_fingerprint(
    case_dir: Path,
    all_modules: list[tuple[str, Path | None, Path | None, bool]],
    link_flags: list[str],
    third_party_link_flags: list[str],
    stdlib_output_hash: str = "",
) -> str:
    """Hash everything that determines a case's binary and its stdout.

    Keyed on compiler *output*, not *source*: the generated C++ for every
    module the case pulls in, the build environment (runtime headers via
    `_runtime_hash`, which also covers `third_party/`; and the toolchain),
    plus per-case companions/link-flags/`src/input.txt`. `_tpyc_hash`/
    `_libtpy_hash` are deliberately NOT folded in -- compiler/stdlib source
    reaches the binary only through the generated C++ hashed here and the
    stdlib compile commands in `stdlib_output_hash`, so an edit that leaves
    both identical reuses the cache.

    `stdlib_output_hash` pins the WHOLE precompiled stdlib set: every binary
    links that full `.o` set with no dead-stripping, so an unimported module's
    change still alters the binary -- without this it would be a stale-green
    skip. Empty when no cache is used (the case then compiles+links only its
    imports, which `all_modules` already covers).

    System-mode third-party libs (--dep-mode) are captured only via their
    link FLAGS -- a system-lib upgrade does not re-key, so a system-mode run
    can stale-green skip across it (the nightly neutralizes this with
    --force-exec).
    """
    h = hashlib.sha256()
    h.update(_runtime_hash().encode())
    h.update(b"\0")
    h.update(stdlib_output_hash.encode())
    h.update(b"\0")
    h.update(repr((
        CPP_CONFIG.compiler,
        CPP_CONFIG.target_platform,
        CPP_CONFIG.std,
        CPP_CONFIG.extra_flags,
        CPP_CONFIG.warn_flags,
        fast_linker_flags(),
    )).encode())
    h.update(b"\0")
    gen_files: list[Path] = []
    for _name, hpp, cpp, _is_local in all_modules:
        # `<mod>_inl.hpp` holds generator bodies, so it shapes the binary too.
        inl = hpp.with_name(hpp.stem + "_inl.hpp") if hpp is not None else None
        for p in (hpp, inl, cpp):
            if p is not None and p.exists():
                gen_files.append(p)
    gen_files.sort()
    h.update(hash_files(gen_files, PROJECT_ROOT).encode())
    h.update(b"\0")
    h.update((compute_extra_src_fingerprint(case_dir) or "").encode())
    h.update(b"\0")
    h.update(repr((list(link_flags), list(third_party_link_flags))).encode())
    h.update(b"\0")
    input_txt = case_dir / "src" / "input.txt"
    if input_txt.exists():
        h.update(input_txt.read_bytes())
    return h.hexdigest()


def exec_pass_is_cached(fingerprint: str) -> bool:
    """True when a green-exec marker for this fingerprint exists locally. A
    hit refreshes the marker's mtime: the cache sweep ages markers by it; a
    marker that cannot be refreshed (a read-only cache) is still a hit."""
    marker = _exec_results_dir() / fingerprint
    try:
        os.utime(marker)
        return True
    except OSError:
        try:
            return marker.exists()
        except OSError:
            return False


def record_exec_pass(fingerprint: str, case_id: str) -> None:
    """Record that the build+run for this fingerprint passed on this machine.

    Best-effort: a cache that can't be written just means exec re-runs next
    time, never a failure. The marker stores the case id for debuggability;
    written via a pid-tagged temp + atomic rename so concurrent xdist workers
    don't clobber each other.
    """
    try:
        d = _exec_results_dir()
        d.mkdir(parents=True, exist_ok=True)
        marker = d / fingerprint
        if marker.exists():
            return
        tmp = d / f"{fingerprint}.{os.getpid()}.tmp"
        tmp.write_text(case_id + "\n")
        tmp.replace(marker)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# CPython interop (ext-exec) cases
# ---------------------------------------------------------------------------
# Cases under tests/interop/<case>/: a `"mod": "ext"` source plus a
# driver.py (and optional ext_checks.py). The ext-exec harness builds the
# source into an importable .so, runs driver.py under CPython against it, and
# asserts the SAME driver over the TPy source (lib/cpy stubs) matches.

def discover_interop_cases() -> list[tuple[str, Path, Path | None]]:
    """Discover (name, case_dir, module_py) for every ext-exec interop case.

    A case is any tests/interop/<case>/ directory whose src/ holds a
    driver.py; the module source is the lone `"mod": "ext"` .py beside
    it (driver.py and ext_checks.py are excluded). Inputs live under src/,
    mirroring tests/cases; expected/ and the gitignored __tpyc__/ build
    output stay at the case root. A case with no ext module keeps
    `module_py` None so its tests fail instead of the case vanishing.
    """
    cases: list[tuple[str, Path, Path | None]] = []
    if not INTEROP_DIR.is_dir():
        return cases
    for case_dir in sorted(p for p in INTEROP_DIR.iterdir() if p.is_dir()):
        src_dir = case_dir / "src"
        if not (src_dir / "driver.py").exists():
            continue
        mod_py: Path | None = None
        for py in sorted(src_dir.glob("*.py")):
            if py.name in ("driver.py", "ext_checks.py"):
                continue
            if module_kind(py) == "ext":
                mod_py = py
                break
        cases.append((case_dir.name, case_dir, mod_py))
    return cases


def compute_ext_exec_fingerprint(
    gen_cpp_files: list[Path], companion_files: list[Path]
) -> str:
    """Hash everything that determines an ext-exec case's .so and its driver
    output: the generated module + glue C++, the runtime (which includes the
    `tpy/interop/` facade + marshallers via `_runtime_hash`), the toolchain,
    and the driver.py / ext_checks.py companions. Compiler/stdlib source reach
    the .so only through the generated C++ hashed here, so an edit that leaves
    the emission identical reuses the marker -- same contract as
    `compute_exec_fingerprint`."""
    h = hashlib.sha256()
    h.update(_runtime_hash().encode())
    h.update(b"\0")
    h.update(repr((
        CPP_CONFIG.compiler, CPP_CONFIG.std,
        CPP_CONFIG.extra_flags, CPP_CONFIG.warn_flags,
    )).encode())
    h.update(b"\0")
    h.update(hash_files(sorted(p for p in gen_cpp_files if p.exists()), PROJECT_ROOT).encode())
    h.update(b"\0")
    h.update(hash_files(sorted(p for p in companion_files if p.exists()), PROJECT_ROOT).encode())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Wholesale-reverify cause diagnostic
# ---------------------------------------------------------------------------
# Three inputs are shared by EVERY case's exec fingerprint -- toolchain,
# runtime headers, and the full stdlib output (the whole .o set is linked
# into every binary). When any changes, all markers re-key and the entire
# suite rebuilds. We record this signature per-checkout and, at the next
# normal run, name what changed so a wholesale re-verify isn't a mystery.

_EXEC_ENV_LABELS = {
    "runtime": "runtime headers",
    "toolchain": "toolchain",
    "stdlib_output": "stdlib output",
}


def _exec_shared_env() -> dict[str, str]:
    cache = get_stdlib_cache()
    return {
        "runtime": _runtime_hash(),
        "toolchain": repr((
            CPP_CONFIG.compiler, CPP_CONFIG.std,
            CPP_CONFIG.extra_flags, CPP_CONFIG.warn_flags,
        )),
        "stdlib_output": cache.output_hash if cache else "",
    }


def _exec_env_record_path() -> Path:
    # Per-checkout (not shared across worktrees): "since the last run" should
    # mean this tree's last run, not a sibling worktree with different output.
    key = hashlib.sha256(str(PROJECT_ROOT).encode()).hexdigest()[:16]
    return _shared_cache_root() / f"exec-env-{key}.json"


def report_exec_env_change(announce: bool) -> None:
    """Name a shared-input change that invalidates every exec marker.

    Best-effort: always refreshes the recorded signature (so the next run has
    a baseline), but only emits the `tpy|` line when *announce* -- forced
    modes re-verify by flag and the report header already says so.
    """
    path = _exec_env_record_path()
    current = _exec_shared_env()
    try:
        prior = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        prior = {}
    if announce and isinstance(prior, dict) and prior:
        changed = [_EXEC_ENV_LABELS[k] for k in _EXEC_ENV_LABELS
                   if prior.get(k) != current[k]]
        if changed:
            _log(f"exec: {' + '.join(changed)} changed since last run "
                 f"-> every case re-verifies (build+run)")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # temp + rename so a concurrent run in this checkout can't read a torn file
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
        tmp.replace(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Exec-phase tally (reported in the terminal summary)
# ---------------------------------------------------------------------------
# Each test increments one bucket. Under xdist each worker tallies into its
# own process-local dict, ships it home via `workeroutput` at session end, and
# the controller folds the per-worker dicts into `_exec_tally_agg`. The
# terminal summary (controller-side) sums both: under xdist the controller's
# own `_exec_tally` stays at zero (it runs no tests), and without xdist the
# aggregate stays zero -- so the sum is correct either way.

_exec_tally = {"ran": 0, "skipped": 0, "disabled": 0, "built": 0}
_exec_tally_agg = {"ran": 0, "skipped": 0, "disabled": 0, "built": 0}


def record_exec_outcome(outcome: str) -> None:
    """Tally one case's exec-phase outcome: 'ran', 'skipped', 'disabled',
    or 'built' (--build-only: linked, not run)."""
    if outcome in _exec_tally:
        _exec_tally[outcome] += 1


# Cases whose committed cpy fingerprint was stale (forced a cpy re-run). A
# plain warnings.warn is easy to miss mid-run and leaves the session GREEN, so
# these are also tallied and surfaced as a bold-yellow banner at session end.
_stale_fp: list[str] = []
_stale_fp_agg: list[str] = []

# Session-global stale-fingerprint flags (currently just the cpy-stub hash).
# Set in pytest_configure, read by the end-of-run banner. Unlike the per-case
# tally these need no worker->controller plumbing: pytest_configure and
# pytest_terminal_summary both run on the controller, so the value set there is
# the one the banner reads.
_session_stale = {"cpy_stubs": False}


def record_stale_fingerprint(case_id: str) -> None:
    """Tally one case whose committed cpy fingerprint was stale."""
    _stale_fp.append(case_id)


def stale_fingerprint_cases() -> list[str]:
    """Sorted, de-duplicated union of this process's and folded workers' stale cases."""
    return sorted(set(_stale_fp) | set(_stale_fp_agg))


# THIR routed-body tally -- how many bodies the run lowered.
_thir_tally = {"bodies": 0, "cases": 0}
_thir_tally_agg = {"bodies": 0, "cases": 0}


def record_thir_routed(bodies: int) -> None:
    """Tally one case's count of function bodies lowered through THIR."""
    _thir_tally["bodies"] += bodies
    if bodies:
        _thir_tally["cases"] += 1


# Zero-witness faces listed in full up to this many; see the summary block.
_FACE_LIST_MAX = 40


# THIR per-face witness tally (tpyc/thir/faces.py) -- byte-diff green only
# proves the ROUTED code matched; a face no corpus case reaches is invisible
# to it, so the summary names registered faces with zero witnesses across the
# run. Aggregated worker -> controller like the tallies above.
_thir_faces: dict[str, int] = {}
_thir_faces_agg: dict[str, int] = {}


def record_thir_faces(witnesses: dict[str, int]) -> None:
    """Fold one case's per-face witness counts (empty when the flag is off)."""
    for face, n in witnesses.items():
        _thir_faces[face] = _thir_faces.get(face, 0) + n


# Operations compared with their records (`lowered_operations`).
_operations: Counter[str] = Counter()
_operations_agg: Counter[str] = Counter()


# Compile-server failures, one reason per worker that stopped forking.
_fork_fallbacks_agg: list[str] = []
# Cases whose forked child refused the prepared stdlib, with the reason.
_fork_refusals_agg: list[str] = []


def pytest_sessionfinish(session):
    """xdist worker: ship this process's tallies to the controller."""
    workeroutput = getattr(session.config, "workeroutput", None)
    if workeroutput is not None:
        workeroutput["exec_tally"] = dict(_exec_tally)
        workeroutput["thir_tally"] = dict(_thir_tally)
        workeroutput["thir_faces"] = dict(_thir_faces)
        workeroutput["operations"] = dict(_operations)
        workeroutput["stale_fp"] = list(_stale_fp)
        workeroutput["fork_fallback"] = fork_compile.fallback_reason()
        workeroutput["fork_refusals"] = fork_compile.refusals()


def pytest_testnodedown(node, error):
    """xdist controller: fold a finished worker's tallies into the totals."""
    wo = getattr(node, "workeroutput", {})
    tally = wo.get("exec_tally")
    if tally:
        for k in _exec_tally_agg:
            _exec_tally_agg[k] += tally.get(k, 0)
    thir = wo.get("thir_tally")
    if thir:
        for k in _thir_tally_agg:
            _thir_tally_agg[k] += thir.get(k, 0)
    for face, n in wo.get("thir_faces", {}).items():
        _thir_faces_agg[face] = _thir_faces_agg.get(face, 0) + n
    _operations_agg.update(wo.get("operations", {}))
    _stale_fp_agg.extend(wo.get("stale_fp", []))
    if wo.get("fork_fallback"):
        _fork_fallbacks_agg.append(wo["fork_fallback"])
    _fork_refusals_agg.extend(wo.get("fork_refusals", []))


def _emit_stale_fingerprint_banner(terminalreporter):
    """Emit the bold-yellow STALE FINGERPRINTS banner (a no-op when nothing is
    stale). Stale committed fingerprints only warn (the session stays GREEN) and
    the signals scatter -- the cpy-stub line scrolls off the top at session
    start, the per-case warnings hide in the warnings summary -- so one banner
    collects both, and a stale fingerprint can't be missed whichever kind fired.

    Kept standalone (not inline in pytest_terminal_summary) so it can be tested
    against a fake reporter in isolation: driving the whole summary would also
    emit the exec/thir tally lines from shared session state, coupling any
    banner assertion to unrelated globals.
    """
    stale_cases = stale_fingerprint_cases()
    if not (_session_stale["cpy_stubs"] or stale_cases):
        return
    terminalreporter.write_sep(
        "=", "STALE FINGERPRINTS", yellow=True, bold=True)
    if _session_stale["cpy_stubs"]:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} cpy-stub fingerprint stale -- the CPython phase "
            f"re-ran for every applicable case. Refresh the whole suite:",
            yellow=True, bold=True)
        terminalreporter.write_line(
            f"{_LOG_PREFIX}   uv run python tests/update_snapshots.py",
            yellow=True)
    if stale_cases:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} {len(stale_cases)} case(s) re-ran cpy on a stale "
            f"committed fingerprint -- refresh individually:",
            yellow=True, bold=True)
        for c in stale_cases:
            terminalreporter.write_line(
                f"{_LOG_PREFIX}   uv run python "
                f"tests/update_snapshots.py -k {c}",
                yellow=True)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    _emit_stale_fingerprint_banner(terminalreporter)

    fallbacks = _fork_fallbacks_agg + ([fork_compile.fallback_reason()]
                                       if fork_compile.fallback_reason() else [])
    if fallbacks:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} WARNING: forked compiles stopped on {len(fallbacks)} "
            f"worker(s), which compiled the rest of their cases in-process: "
            f"{fallbacks[0]}", yellow=True)
    # A refusal is legitimate for a program that shadows a prepared module, but
    # a reuse check refusing everything would keep the suite green and slow.
    refusals = _fork_refusals_agg + fork_compile.refusals()
    if refusals:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} forked compiles: {len(refusals)} case(s) compiled in-process "
            f"because the prepared stdlib could not be reused, e.g. {refusals[0]}")

    total = {k: _exec_tally[k] + _exec_tally_agg[k] for k in _exec_tally}
    considered = total["ran"] + total["skipped"]
    if total["disabled"]:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} exec: disabled via --no-exec "
            f"({total['disabled']} cases not built/run)"
        )
    elif total["built"]:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} exec: {total['built']} built without running "
            f"({'cross target' if exec_is_cross() else '--build-only'})"
        )
    elif considered:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} exec: {total['ran']} built+run, "
            f"{total['skipped']} skipped via cache ({considered} cases)"
        )

    bodies = _thir_tally["bodies"] + _thir_tally_agg["bodies"]
    cases = _thir_tally["cases"] + _thir_tally_agg["cases"]
    if bodies:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} thir: {bodies} bodies lowered across {cases} cases"
        )
    operations = _operations + _operations_agg
    if operations:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} operation records: {operations['compared']} compared, "
            f"{operations['operator only']} by operator and types only, "
            f"{operations['not matched']} not matched; lowered without a "
            f"record: {operations['unrecorded']}, "
            f"{operations['no location']} more with no location")
    # Per-face coverage: byte-diffing the emitted code against its snapshot
    # only proves the code a case REACHES matched, so a face no case reaches is
    # invisible to it. Unconditional -- a coverage line behind a flag is a
    # coverage line nobody reads.
    hit = set(_thir_faces) | set(_thir_faces_agg)
    zero = sorted(THIR_FACES - hit)
    if not zero:
        terminalreporter.write_line(
            f"{_LOG_PREFIX} thir faces: all {len(THIR_FACES)} witnessed")
    else:
        # The names are the report; the count alone says nothing actionable.
        # Elided past a threshold because a run that compiles little (a unit
        # subset, the interop harness) reports nearly the whole registry, and
        # a screen of face names there buries the rest of the summary.
        names = (", ".join(zero) if len(zero) <= _FACE_LIST_MAX
                 else ", ".join(zero[:_FACE_LIST_MAX])
                 + f", ... and {len(zero) - _FACE_LIST_MAX} more")
        terminalreporter.write_line(
            f"{_LOG_PREFIX} thir faces: "
            f"{len(THIR_FACES) - len(zero)}/{len(THIR_FACES)} witnessed; "
            f"zero-witness: {names}"
        )


def case_binary_path(build_dir: Path, module_name: str) -> Path:
    """Path where a case's linked debug binary lives (existing or not)."""
    return BuildLayout(build_dir, module_name, build_variant="debug").binary_path()


def build_and_run(build_dir: Path, module_name: str,
                  all_cpp_files: list[Path] | None = None,
                  extra_src_files: list[Path] | None = None,
                  extra_include_dirs: list[Path] | None = None,
                  force_includes: list[Path] | None = None,
                  link_flags: list[str] | None = None,
                  build_variant: str = "debug",
                  precompiled_objects: list[str] | None = None,
                  exclude_cpp_relpaths: set[str] | None = None,
                  extra_link_flags: list[str] | None = None,
                  c_sources: list[tuple[Path, list[str]]] | None = None,
                  run: bool = True) -> RunResult:
    """Compile generated C++ and run, capturing all output (including panics).

    Args:
        build_dir: Directory containing generated C++ files.
        module_name: Name of the entry point module.
        all_cpp_files: List of all C++ files to compile (for multi-module).
                       If None, compiles only the entry module.
        extra_src_files: Additional C++ source files to include in the build
                         (e.g., stub implementations for native functions).
        extra_include_dirs: Additional include directories for C++ compilation
                            (e.g., directories containing native type headers).
        force_includes: Headers to force-include via -include before all source
                        (e.g., native type definitions for interop tests).
        link_flags: Extra linker flags from `__tpy__` "links".
        build_variant: Build variant ("debug" or "release").
        precompiled_objects: Pre-compiled .o files to link (e.g. stdlib objects).
        exclude_cpp_relpaths: Relative paths (under src/) to skip compiling
                              when using precompiled_objects.
        run: False (--build-only) returns success right after the link --
             for toolchains whose binaries cannot execute on this host.
    """
    layout = BuildLayout(build_dir, module_name, build_variant=build_variant)

    # Determine C++ files to compile
    if all_cpp_files is None:
        cpp_files = [layout.cpp_path(module_name)]
    else:
        cpp_files = list(all_cpp_files)

    if extra_src_files:
        cpp_files.extend(extra_src_files)

    # Filter out pre-compiled stdlib .cpp files
    if exclude_cpp_relpaths and precompiled_objects:
        cpp_files = [f for f in cpp_files
                     if not _matches_stdlib_relpath(f, layout.src_dir, exclude_cpp_relpaths)]

    # Apply per-test link flags if provided
    config = CPP_CONFIG
    if link_flags:
        config = dataclasses.replace(config, link_flags=link_flags)

    # Prepend the cached PCH header (if available) so each per-case main.cpp
    # picks up tpy_pch.hpp.gch via -include rather than re-parsing tpy.hpp.
    pch_header = get_pch_header()
    all_force_includes: list[Path] = []
    if pch_header is not None:
        all_force_includes.append(pch_header)
    if force_includes:
        all_force_includes.extend(force_includes)

    # Compile C++ with include path for cross-module references
    compile_cmds = layout.build_cpp_commands(
        runtime_include_dir=RUNTIME_DIR,
        cpp_files=cpp_files,
        config=config,
        extra_objects=precompiled_objects,
        extra_include_dirs=extra_include_dirs or None,
        force_includes=all_force_includes or None,
        extra_link_flags=[*fast_linker_flags(), *(extra_link_flags or [])] or None,
        c_sources=c_sources or None,
        step_cwd=PROJECT_ROOT,
    )
    for cmd in compile_cmds:
        result = _run_cxx(cmd)
        if result.returncode != 0:
            return RunResult(
                success=False,
                stdout="",
                stderr=result.stderr,
                returncode=result.returncode,
                cpp_build_failed=True,
            )

    if not run:
        # --build-only: linked successfully; nothing to execute.
        return RunResult(success=True, stdout="", stderr="", returncode=0)

    # Run and capture output. If a `src/input.txt` fixture exists in
    # the case directory (one level above `build_dir`), pipe it to the
    # binary's stdin -- enables snapshot-testing programs that read
    # from stdin (M8 number guesser, etc.).
    exe_file = layout.binary_path()
    stdin_input = None
    case_input = build_dir.parent / "src" / "input.txt"
    if case_input.exists():
        stdin_input = case_input.read_text()
    result = _run_program([str(exe_file)], stdin_input)
    return RunResult(
        success=(result.returncode == 0),
        stdout=result.stdout,
        stderr=result.stderr,
        returncode=result.returncode,
    )


def _matches_stdlib_relpath(cpp_file: Path, src_dir: Path, relpaths: set[str]) -> bool:
    """Check if cpp_file's path relative to src_dir is in the stdlib set."""
    try:
        rel = str(cpp_file.relative_to(src_dir))
        return rel in relpaths
    except ValueError:
        return False


@dataclass
class Annotation:
    """A diagnostic annotation from source code."""
    line: int
    level: str  # "error", "warning", "ok"
    pattern: str | None  # Regex pattern (None for "ok")


def parse_annotations(source: str) -> list[Annotation]:
    """Parse # tpyc: annotations from source code.

    Supports:
      # tpyc: error(/pattern/)
      # tpyc: warning(/pattern/)
      # tpyc: ok

    Multiple annotations per line: # tpyc: warning(/a/) warning(/b/)
    Inline annotations (after code) apply to their own line.
    Standalone annotations (comment-only lines) apply to the next line.
    """
    annotations = []
    # Matches the first annotation (with # tpyc: prefix) to locate the start
    prefix_re = re.compile(r'#\s*tpyc:\s')
    # Matches each annotation item (no prefix needed)
    item_re = re.compile(r'\b(error|warning|ok)\b(?:\s*\(\s*/(.+?)/\s*\))?')

    standalone_re = re.compile(r'^#\s*tpyc:\s')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            # Standalone annotation (e.g. "# tpyc: warning(...)") applies to next line
            if standalone_re.match(stripped):
                m = prefix_re.search(line)
                tail = line[m.end():]
                for match in item_re.finditer(tail):
                    level = match.group(1)
                    regex = match.group(2)
                    annotations.append(Annotation(line=lineno + 1, level=level, pattern=regex))
            # Skip other comment-only lines (e.g. commented-out code)
            continue
        m = prefix_re.search(line)
        if m:
            tail = line[m.end():]
            for match in item_re.finditer(tail):
                level = match.group(1)
                regex = match.group(2)
                annotations.append(Annotation(line=lineno, level=level, pattern=regex))

    return annotations


def error_case_annotation_problems(src_dir: Path) -> list[str]:
    """Why an `error_` case's annotations cannot be trusted, empty when they can.

    Compilation stops at the first error, so a `# tpyc: ok` in an error case
    is satisfied by a line the phase never reached: a line after the reject is
    never lowered, a line before it renders into no snapshot. `warning` and
    `error` legs are not vacuous (they fail when unobserved), so only `ok` is
    refused -- and at least one `error` leg must name the rejection. `mir(...)`
    / `mir_summary(...)` and the line-level facts (`mir_owned(...)`, ...) are
    refused for the same reason: nothing reaches MIR in a case that does not
    compile. So is `copy_gap(...)`: nothing is lowered to compare."""
    has_error_annotation = False
    vacuous_ok: list[str] = []
    vacuous_mir: list[str] = []
    vacuous_gaps: list[str] = []
    vacuous_settled: list[str] = []
    for src_file in sorted(src_dir.rglob("*.py")):
        source = src_file.read_text()
        for ann in parse_annotations(source):
            if ann.level == "error":
                has_error_annotation = True
            elif ann.level == "ok":
                vacuous_ok.append(f"{src_file.name}:{ann.line}")
        mir_lines = {ann.line for ann in parse_mir_annotations(source)}
        mir_lines.update(ann.line for ann in parse_mir_fact_annotations(source))
        vacuous_mir.extend(f"{src_file.name}:{line}" for line in sorted(mir_lines))
        vacuous_gaps.extend(f"{src_file.name}:{line}"
                            for line, *_gap in copy_verdict.parse_gaps(source))
        vacuous_settled.extend(f"{src_file.name}:{line}"
                               for line in settled_compare.parse_pins(source))
    problems: list[str] = []
    if not has_error_annotation:
        problems.append(
            "Error test must have at least one '# tpyc: error(...)' annotation")
    if vacuous_ok:
        problems.append(
            "'# tpyc: ok' in an error case asserts nothing -- compilation "
            "stops at the first error, so this line either never lowered "
            "or rendered into no snapshot: "
            + ", ".join(vacuous_ok)
            + ". Move the claim to a normal case (or a section of one), or "
            "drop the leg with a pointer to where it is already pinned.")
    if vacuous_mir:
        problems.append(
            "'# tpyc: mir(...)' / 'mir_summary(...)' / 'mir_<fact>(...)' in an error case asserts "
            "nothing -- compilation stops at the first error, so no body "
            "reaches MIR: "
            + ", ".join(vacuous_mir)
            + ". Move the claim to a normal case (or a section of one).")
    if vacuous_settled:
        problems.append(
            "'# tpyc: settled(...)' in an error case asserts nothing -- "
            "no module publishes its settled types: "
            + ", ".join(vacuous_settled)
            + ". Move the claim to a normal case (or a section of one).")
    if vacuous_gaps:
        problems.append(
            "'# tpyc: copy_gap(...)' in an error case asserts nothing -- "
            "no C++ is built to hold the record against: "
            + ", ".join(vacuous_gaps)
            + ". Move the claim to a normal case (or a section of one).")
    return problems


def fail_annotations(request, errors: list[str]) -> None:
    """Fail the item on annotation errors.

    In update mode the failure waits for the item's teardown, so every
    snapshot the run rewrites lands first: failing mid-phase would leave
    the case with its tree wiped and only a fresh diag.txt beside the wrong
    annotation it reported. A plain run fails on the spot."""
    if not errors:
        return
    message = "\n".join(errors)
    if not UPDATE_EXPECTED:
        pytest.fail(message, pytrace=False)
    request.addfinalizer(lambda: pytest.fail(message, pytrace=False))


def validate_annotations(src_file: Path, diagnostics: str) -> list[str]:
    """Validate that diagnostics match inline annotations.

    Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_annotations(source)
    errors = []

    # Parse diagnostics into (line, level, message) tuples
    diag_pattern = re.compile(rf'^{re.escape(src_file.name)}:(\d+):\s*(error|warning):\s*(.+)$', re.MULTILINE)
    diag_by_line: dict[int, list[tuple[str, str]]] = {}
    for match in diag_pattern.finditer(diagnostics):
        line = int(match.group(1))
        level = match.group(2)
        message = match.group(3)
        diag_by_line.setdefault(line, []).append((level, message))

    # Check each annotation
    for ann in annotations:
        line_diags = diag_by_line.get(ann.line, [])

        if ann.level == "ok":
            # Expect no diagnostics on this line
            if line_diags:
                errors.append(f"{src_file.name}:{ann.line}: expected no diagnostics but got: {line_diags}")
        else:
            # Expect a matching diagnostic
            found = False
            for level, message in line_diags:
                if level == ann.level:
                    if ann.pattern is None or re.search(ann.pattern, message):
                        found = True
                        break
            if not found:
                errors.append(
                    f"{src_file.name}:{ann.line}: expected {ann.level}(/{ann.pattern}/) but got: {line_diags or 'nothing'}"
                )

    return errors


@dataclass
class TypeAnnotation:
    """A type annotation from source code (# tpyc: type(...))."""
    line: int
    expected_type: str


def parse_type_annotations(source: str) -> list[TypeAnnotation]:
    """Parse # tpyc: type(...) annotations from source code."""
    annotations = []
    pattern = re.compile(r'#\s*tpyc:\s*type\(\s*(.+?)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        match = pattern.search(line)
        if match:
            annotations.append(TypeAnnotation(line=lineno, expected_type=match.group(1)))

    return annotations


_VAR_NAME_RE = re.compile(r'\s*(\w+)\s*(?::\s*[\w\[\], .|]+\s*)?(?:\s*,\s*\w+)*\s*=')
_FOR_LOOP_VAR_RE = re.compile(r'\s*for\s+(\w+)(?:\s*,\s*\w+)*\s+in\b')


def validate_type_annotations(
    src_file: Path,
    declared_var_types: dict[tuple[int, str], object],
) -> list[str]:
    """Validate # tpyc: type(...) annotations against compiler-resolved types.

    Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_type_annotations(source)
    errors = []

    for ann in annotations:
        # Extract variable name from the source line. Supports vardecl /
        # tuple-unpack (`x = ...`, `a, b = ...`) and for-loop forms
        # (`for n in xs:`, `for u, v in pairs:`). For tuple targets the first
        # name is checked -- targets of the same unpack share the resolved
        # element type, so one is sufficient.
        line_text = split_source_lines(source)[ann.line - 1]
        var_match = _VAR_NAME_RE.match(line_text) or _FOR_LOOP_VAR_RE.match(line_text)
        if not var_match:
            errors.append(f"Line {ann.line}: could not extract variable name from line")
            continue
        var_name = var_match.group(1)

        key = (ann.line, var_name)
        actual_type = declared_var_types.get(key)
        if actual_type is None:
            errors.append(
                f"Line {ann.line}: no declared type found for '{var_name}'"
            )
            continue

        actual_str = str(actual_type)
        expected = ann.expected_type

        if expected.startswith('/') and expected.endswith('/'):
            # Regex match
            if not re.search(expected[1:-1], actual_str):
                errors.append(
                    f"Line {ann.line}: expected type matching /{expected[1:-1]}/ "
                    f"for '{var_name}' but got '{actual_str}'"
                )
        else:
            if actual_str != expected:
                errors.append(
                    f"Line {ann.line}: expected type '{expected}' "
                    f"for '{var_name}' but got '{actual_str}'"
                )

    return errors


@dataclass
class NonNullAnnotation:
    """A non-null annotation from source code (# tpyc: non_null/nullable(var))."""
    line: int
    var_name: str
    expected_non_null: bool  # True for non_null, False for nullable


def parse_non_null_annotations(source: str) -> list[NonNullAnnotation]:
    """Parse # tpyc: non_null(var) and # tpyc: nullable(var) annotations."""
    annotations = []
    pattern = re.compile(r'#\s*tpyc:\s*(non_null|nullable)\(\s*([\w.]+)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        match = pattern.search(line)
        if match:
            kind = match.group(1)
            var_name = match.group(2)
            annotations.append(NonNullAnnotation(
                line=lineno,
                var_name=var_name,
                expected_non_null=(kind == "non_null"),
            ))

    return annotations


def validate_non_null_annotations(
    src_file: Path,
    ptr_deref_facts: dict[tuple[int, str], bool],
) -> list[str]:
    """Validate # tpyc: non_null/nullable annotations against compiler facts.

    Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_non_null_annotations(source)
    errors = []

    for ann in annotations:
        key = (ann.line, ann.var_name)
        actual = ptr_deref_facts.get(key)
        if actual is None:
            errors.append(
                f"Line {ann.line}: no ptr dereference found for '{ann.var_name}'"
            )
            continue
        if ann.expected_non_null and not actual:
            errors.append(
                f"Line {ann.line}: expected '{ann.var_name}' to be non_null "
                f"but deref_check is used"
            )
        elif not ann.expected_non_null and actual:
            errors.append(
                f"Line {ann.line}: expected '{ann.var_name}' to be nullable "
                f"but deref_check is skipped (proven non-null)"
            )

    return errors


@dataclass
class BoundsSafeAnnotation:
    """A bounds annotation from source code (# tpyc: bounds_safe/bounds_checked)."""
    line: int
    var_name: str
    expected_safe: bool  # True for bounds_safe, False for bounds_checked


def parse_bounds_annotations(source: str) -> list[BoundsSafeAnnotation]:
    """Parse # tpyc: bounds_safe and # tpyc: bounds_checked annotations."""
    annotations = []
    pattern = re.compile(r'#\s*tpyc:\s*(bounds_safe|bounds_checked)\(\s*(\w+)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        match = pattern.search(line)
        if match:
            kind = match.group(1)
            var_name = match.group(2)
            annotations.append(BoundsSafeAnnotation(
                line=lineno,
                var_name=var_name,
                expected_safe=(kind == "bounds_safe"),
            ))

    return annotations


def validate_bounds_annotations(
    src_file: Path,
    subscript_bounds_facts: dict[tuple[int, str], bool],
) -> list[str]:
    """Validate # tpyc: bounds_safe/bounds_checked annotations against compiler facts.

    Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_bounds_annotations(source)
    errors = []

    for ann in annotations:
        key = (ann.line, ann.var_name)
        actual = subscript_bounds_facts.get(key)
        if actual is None:
            errors.append(
                f"Line {ann.line}: no subscript access found for '{ann.var_name}'"
            )
            continue
        if ann.expected_safe and not actual:
            errors.append(
                f"Line {ann.line}: expected '{ann.var_name}' subscript to be bounds_safe "
                f"but bounds check is used"
            )
        elif not ann.expected_safe and actual:
            errors.append(
                f"Line {ann.line}: expected '{ann.var_name}' subscript to be bounds_checked "
                f"but bounds check is skipped (proven safe)"
            )

    return errors


@dataclass
class DivSafeAnnotation:
    """A division annotation from source code (# tpyc: div_safe/div_checked)."""
    line: int
    var_name: str
    expected_safe: bool  # True for div_safe, False for div_checked


def parse_div_annotations(source: str) -> list[DivSafeAnnotation]:
    """Parse # tpyc: div_safe and # tpyc: div_checked annotations."""
    annotations = []
    pattern = re.compile(r'#\s*tpyc:\s*(div_safe|div_checked)\(\s*(\w+)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        match = pattern.search(line)
        if match:
            kind = match.group(1)
            var_name = match.group(2)
            annotations.append(DivSafeAnnotation(
                line=lineno,
                var_name=var_name,
                expected_safe=(kind == "div_safe"),
            ))

    return annotations


def validate_div_annotations(
    src_file: Path,
    div_zero_facts: dict[tuple[int, str], bool],
) -> list[str]:
    """Validate # tpyc: div_safe/div_checked annotations against compiler facts.

    Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_div_annotations(source)
    errors = []

    for ann in annotations:
        key = (ann.line, ann.var_name)
        actual = div_zero_facts.get(key)
        if actual is None:
            errors.append(
                f"Line {ann.line}: no division/modulo found for '{ann.var_name}'"
            )
            continue
        if ann.expected_safe and not actual:
            errors.append(
                f"Line {ann.line}: expected '{ann.var_name}' divisor to be div_safe "
                f"but zero check is used"
            )
        elif not ann.expected_safe and actual:
            errors.append(
                f"Line {ann.line}: expected '{ann.var_name}' divisor to be div_checked "
                f"but zero check is skipped (proven non-zero)"
            )

    return errors


@dataclass
class CastSafeAnnotation:
    """A cast annotation from source code (# tpyc: cast_safe/cast_checked)."""
    line: int
    type_name: str
    expected_safe: bool  # True for cast_safe, False for cast_checked


def parse_cast_annotations(source: str) -> list[CastSafeAnnotation]:
    """Parse # tpyc: cast_safe and # tpyc: cast_checked annotations."""
    annotations = []
    pattern = re.compile(r'#\s*tpyc:\s*(cast_safe|cast_checked)\(\s*(\w+)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        match = pattern.search(line)
        if match:
            kind = match.group(1)
            type_name = match.group(2)
            annotations.append(CastSafeAnnotation(
                line=lineno,
                type_name=type_name,
                expected_safe=(kind == "cast_safe"),
            ))

    return annotations


def validate_cast_annotations(
    src_file: Path,
    cast_safe_facts: dict[tuple[int, str], bool],
) -> list[str]:
    """Validate # tpyc: cast_safe/cast_checked annotations against compiler facts.

    Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_cast_annotations(source)
    errors = []

    for ann in annotations:
        key = (ann.line, ann.type_name)
        actual = cast_safe_facts.get(key)
        if actual is None:
            errors.append(
                f"Line {ann.line}: no int cast to '{ann.type_name}' found"
            )
            continue
        if ann.expected_safe and not actual:
            errors.append(
                f"Line {ann.line}: expected cast to '{ann.type_name}' to be cast_safe "
                f"but range check is used"
            )
        elif not ann.expected_safe and actual:
            errors.append(
                f"Line {ann.line}: expected cast to '{ann.type_name}' to be cast_checked "
                f"but range check is skipped (proven safe)"
            )

    return errors


@dataclass
class SendSyncAnnotation:
    """A Send/Sync annotation from source code (# tpyc: is_send/is_sync(yes|no))."""
    line: int
    trait: str  # "is_send" or "is_sync"
    expected: bool


def parse_send_sync_annotations(source: str) -> list[SendSyncAnnotation]:
    """Parse # tpyc: is_send(yes|no) and # tpyc: is_sync(yes|no) annotations.

    Both may appear in one comment: # tpyc: is_send(yes) is_sync(no)
    """
    annotations = []
    comment_re = re.compile(r'#\s*tpyc:(.*)$')
    trait_re = re.compile(r'\b(is_send|is_sync)\(\s*(yes|no)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        comment = comment_re.search(line)
        if not comment:
            continue
        for match in trait_re.finditer(comment.group(1)):
            annotations.append(SendSyncAnnotation(
                line=lineno,
                trait=match.group(1),
                expected=(match.group(2) == "yes"),
            ))

    return annotations


def validate_send_sync_annotations(
    src_file: Path,
    send_sync_facts: dict[tuple[int, str], tuple[bool, bool]],
) -> list[str]:
    """Validate # tpyc: is_send/is_sync annotations against the declared
    variable's computed traits.

    The annotation sits on a variable declaration (or for-loop) line, like
    # tpyc: type(...). Returns list of validation errors (empty if all pass).
    """
    source = src_file.read_text()
    annotations = parse_send_sync_annotations(source)
    errors = []

    for ann in annotations:
        line_text = split_source_lines(source)[ann.line - 1]
        var_match = _VAR_NAME_RE.match(line_text) or _FOR_LOOP_VAR_RE.match(line_text)
        if not var_match:
            errors.append(f"Line {ann.line}: could not extract variable name from line")
            continue
        var_name = var_match.group(1)

        facts = send_sync_facts.get((ann.line, var_name))
        if facts is None:
            errors.append(
                f"Line {ann.line}: no declared type found for '{var_name}'"
            )
            continue

        actual = facts[0] if ann.trait == "is_send" else facts[1]
        if actual != ann.expected:
            errors.append(
                f"Line {ann.line}: expected {ann.trait}({'yes' if ann.expected else 'no'}) "
                f"for '{var_name}' but compiler says "
                f"{ann.trait}({'yes' if actual else 'no'})"
            )

    return errors


_DEF_NAME_RE = re.compile(r'\s*(?:async\s+)?def\s+(\w+)')


def parse_frame_annotations(source: str) -> list[SendSyncAnnotation]:
    """Parse # tpyc: frame_send(yes|no) / frame_sync(yes|no) annotations
    (on async def / generator def lines)."""
    annotations = []
    comment_re = re.compile(r'#\s*tpyc:(.*)$')
    trait_re = re.compile(r'\b(frame_send|frame_sync)\(\s*(yes|no)\s*\)')

    for lineno, line in enumerate(split_source_lines(source), start=1):
        stripped = line.lstrip()
        if stripped.startswith('#'):
            continue
        comment = comment_re.search(line)
        if not comment:
            continue
        for match in trait_re.finditer(comment.group(1)):
            annotations.append(SendSyncAnnotation(
                line=lineno,
                trait=match.group(1),
                expected=(match.group(2) == "yes"),
            ))

    return annotations


def validate_frame_annotations(
    src_file: Path,
    frame_facts: dict[tuple[int, str], tuple[bool, bool]],
) -> list[str]:
    """Validate # tpyc: frame_send/frame_sync annotations against the
    function's computed FrameType traits. The annotation sits on the
    `def` / `async def` line. Returns list of validation errors.
    """
    source = src_file.read_text()
    annotations = parse_frame_annotations(source)
    errors = []

    for ann in annotations:
        line_text = split_source_lines(source)[ann.line - 1]
        def_match = _DEF_NAME_RE.match(line_text)
        if not def_match:
            errors.append(f"Line {ann.line}: could not extract function name from line")
            continue
        fn_name = def_match.group(1)

        facts = frame_facts.get((ann.line, fn_name))
        if facts is None:
            errors.append(
                f"Line {ann.line}: no frame recorded for '{fn_name}' "
                f"(only async / generator defs carry frames)"
            )
            continue

        actual = facts[0] if ann.trait == "frame_send" else facts[1]
        if actual != ann.expected:
            errors.append(
                f"Line {ann.line}: expected {ann.trait}({'yes' if ann.expected else 'no'}) "
                f"for '{fn_name}' but compiler says "
                f"{ann.trait}({'yes' if actual else 'no'})"
            )

    return errors


@dataclass
class MirAnnotation:
    """`# tpyc: mir(verdict [/regex/])` or `mir_summary(state [/regex/])` on a def line."""
    line: int
    family: str  # "mir" | "mir_summary"
    verdict: str
    pattern: str | None


_MIR_ITEM_RE = re.compile(r'\b(mir|mir_summary)\(\s*(\w+)(?:\s+/(.+?)/)?\s*\)')
_MIR_VERDICTS = {"uncovered", "incomplete", "covered", "certified", "conflict"}
_MIR_SUMMARY_STATES = {"known", "opaque"}


def parse_mir_annotations(source: str) -> list[MirAnnotation]:
    """Parse # tpyc: mir(...) / mir_summary(...) annotations (on def lines)."""
    annotations = []
    comment_re = re.compile(r'#\s*tpyc:(.*)$')
    for lineno, line in enumerate(split_source_lines(source), start=1):
        if line.lstrip().startswith('#'):
            continue
        comment = comment_re.search(line)
        if not comment:
            continue
        for match in _MIR_ITEM_RE.finditer(comment.group(1)):
            annotations.append(MirAnnotation(line=lineno, family=match.group(1),
                                             verdict=match.group(2), pattern=match.group(3)))
    return annotations


def _mir_verdict_problem(ann: MirAnnotation, verdict: MIRBodyVerdict) -> str | None:
    """Why `verdict` does not satisfy `ann`, or None when it does."""
    def matches(text: str | None) -> bool:
        return ann.pattern is None or (text is not None and re.search(ann.pattern, text) is not None)

    status = verdict.status
    if ann.family == "mir_summary":
        summary = verdict.summary
        if summary is None:
            return "no summary recorded"
        state = summary.state.name.lower()
        if state != ann.verdict or not matches(summary.reason):
            return f"MIR summary is {state}" + (f" ({summary.reason})" if summary.reason else "")
        return None
    lowered = status is not MIRVerdictStatus.UNCOVERED
    match ann.verdict:
        case "uncovered":
            ok = status is MIRVerdictStatus.UNCOVERED and matches(verdict.reason)
        case "incomplete":
            ok = status is MIRVerdictStatus.INCOMPLETE and matches(verdict.reason)
        case "covered":
            ok = status in (MIRVerdictStatus.COVERED, MIRVerdictStatus.CERTIFIED) and not verdict.conflicts
        case "certified":
            ok = status is MIRVerdictStatus.CERTIFIED and not verdict.conflicts
        case _:  # conflict
            ok = lowered and any(matches(kind) for kind in verdict.conflicts)
    return None if ok else f"MIR says {verdict.describe()}"


def validate_mir_annotations(
    src_file: Path,
    verdicts: dict[tuple[int, str], tuple[MIRBodyVerdict, ...]],
) -> list[str]:
    """Validate # tpyc: mir(...) / mir_summary(...) annotations against the
    MIR verdicts of the bodies the def emits; the annotation must hold for
    every one of them. The annotation sits on the `def` line; a method is
    named by its bare name, a constructor by `__init__`. Returns list of
    validation errors."""
    source = src_file.read_text()
    errors = []
    for ann in parse_mir_annotations(source):
        known = _MIR_SUMMARY_STATES if ann.family == "mir_summary" else _MIR_VERDICTS
        spelled = f"{ann.family}({ann.verdict}{f' /{ann.pattern}/' if ann.pattern else ''})"
        if ann.verdict not in known:
            errors.append(f"Line {ann.line}: unknown {spelled}; expected one of "
                          f"{', '.join(sorted(known))}")
            continue
        if ann.pattern is not None and ann.verdict in ("covered", "certified", "known"):
            errors.append(f"Line {ann.line}: {spelled} takes no /regex/")
            continue
        line_text = split_source_lines(source)[ann.line - 1]
        def_match = _DEF_NAME_RE.match(line_text)
        if not def_match:
            errors.append(f"Line {ann.line}: could not extract function name from line")
            continue
        fn_name = def_match.group(1)
        bodies = verdicts.get((ann.line, fn_name), ())
        if not bodies:
            errors.append(f"Line {ann.line}: no MIR body recorded for '{fn_name}'")
            continue
        for verdict in bodies:
            problem = _mir_verdict_problem(ann, verdict)
            if problem is None:
                continue
            body = f" ({verdict.body.declaration})" if len(bodies) > 1 else ""
            errors.append(f"Line {ann.line}: expected {spelled} for '{fn_name}'{body} but {problem}")
    return errors


@dataclass
class MirFactAnnotation:
    """`# tpyc: mir_owned(x)` and its siblings on a statement line: an exact
    MIR fact about the statements on that line (`MIRLineFacts`)."""
    line: int
    family: str  # the item name, known or not
    text: str  # the item as written, for messages
    # The held or written name, and for mir_borrows the referent set; None
    # when the item is malformed (`problem` says why).
    name: str | None
    referents: tuple[str, ...] = ()
    problem: str | None = None


_MIR_FACT_FAMILIES = ("mir_borrowed", "mir_borrows", "mir_copy", "mir_owned", "mir_write")
_MIR_FACT_START_RE = re.compile(r'\b(mir_\w+)\(')
# A source name, optionally under a selector, then the binding line that tells
# apart storages one name bound (`r@13`), then field and member projections.
_MIR_FACT_NAME_RE = re.compile(r'(?:(param|local)\(\s*(\w+)\s*\)|(\w+))(@\d+)?((?:\.\w+|\[\w+\])*)')


def _mir_fact_item(line: int, family: str, args: str) -> MirFactAnnotation:
    text = f"{family}({args.strip()})"
    def malformed(why: str) -> MirFactAnnotation:
        return MirFactAnnotation(line, family, text, None, problem=why)

    if family not in _MIR_FACT_FAMILIES:
        return malformed(f"unknown {family}(...); expected one of {', '.join(_MIR_FACT_FAMILIES)}")
    if '/' in args:
        return malformed(f"{family} takes no /regex/: MIR facts are exact")
    parts = [part.strip() for part in args.split(',')]
    arity = 2 if family == "mir_borrows" else 1
    if len(parts) != arity or not all(parts):
        shape = "(holder, referent|referent...)" if arity == 2 else "(name)"
        return malformed(f"{family} takes {shape}")
    if not _MIR_FACT_NAME_RE.fullmatch(parts[0]):
        return malformed(f"'{parts[0]}' is no name, param(name), local(name) or a field path of one")
    referents: list[str] = []
    if arity == 2:
        for token in (t.strip() for t in parts[1].split('|')):
            if token != "static" and not _MIR_FACT_NAME_RE.fullmatch(token):
                return malformed(f"'{token}' is no referent: a name, a field path or static")
            referents.append(token)
    return MirFactAnnotation(line, family, text, parts[0], tuple(referents))


def parse_mir_fact_annotations(source: str) -> list[MirFactAnnotation]:
    """Parse the line-level MIR fact items (every `mir_<x>(...)` but
    mir_summary) from inline `# tpyc:` comments; an unknown or malformed item
    is kept with its problem, so a misspelling fails instead of passing."""
    annotations = []
    comment_re = re.compile(r'#\s*tpyc:(.*)$')
    for lineno, line in enumerate(split_source_lines(source), start=1):
        if line.lstrip().startswith('#'):
            continue
        comment = comment_re.search(line)
        if not comment:
            continue
        tail = comment.group(1)
        for match in _MIR_FACT_START_RE.finditer(tail):
            family = match.group(1)
            if family == "mir_summary":
                continue
            # Selectors nest parentheses inside the item.
            depth, end = 1, match.end()
            while end < len(tail) and depth:
                depth += {'(': 1, ')': -1}.get(tail[end], 0)
                end += 1
            if depth:
                annotations.append(MirFactAnnotation(lineno, family, tail[match.start():].strip(), None,
                                                     problem="unbalanced parentheses"))
                continue
            annotations.append(_mir_fact_item(lineno, family, tail[match.end():end - 1]))
    return annotations


def _enclosing_def(tree: ast.Module, line: int) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """The innermost def whose body spans `line`."""
    found = None
    for node in ast.walk(tree):
        if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.lineno <= line <= (node.end_lineno or node.lineno)
                and (found is None or node.lineno > found.lineno)):
            found = node
    return found


def _resolve_mir_name(token: str, facts: MIRLineFacts) -> tuple[str | None, str | None]:
    """The canonical `MIRLineFacts` spelling of an annotation name, or why it
    has none. A bare name with slots under two selectors is refused, never
    guessed."""
    if token == "static":
        return token, None
    match = _MIR_FACT_NAME_RE.fullmatch(token)
    assert match is not None
    selector, selected, bare, binding, path = match.groups()
    path = (binding or "") + path
    name = selected or bare
    spellings = facts.names.get(name)
    if not spellings:
        return None, f"no slot named '{name}'"
    if selector is not None:
        if selector not in spellings:
            return None, f"no {'parameter' if selector == 'param' else 'local'} named '{name}'"
        resolved = spellings[selector] + path
    elif len(spellings) > 1:
        both = " and ".join(sorted(spellings.values()))
        return None, f"'{name}' names {both} (ambiguous: use {' or '.join(sorted(spellings.values()))})"
    else:
        resolved = next(iter(spellings.values())) + path
    # A field name two owners declare (a shadowed inherited field) is spelled with its owner.
    owners = facts.ambiguous.get(resolved)
    if owners:
        return None, f"'{token}' names {' and '.join(owners)} (ambiguous: use {' or '.join(owners)})"
    return resolved, None


def _mir_fact_problem(ann: MirFactAnnotation, facts: MIRLineFacts) -> str | None:
    """Why `facts` do not satisfy `ann`, or None when they do."""
    assert ann.name is not None
    name, problem = _resolve_mir_name(ann.name, facts)
    if problem is not None:
        return problem
    referents: set[str] = set()
    for token in ann.referents:
        resolved, problem = _resolve_mir_name(token, facts)
        if problem is not None:
            return problem
        referents.add(resolved)
    if ann.line not in facts.lines:
        return f"no MIR statement on line {ann.line}"
    line = ann.line
    match ann.family:
        case "mir_owned" | "mir_borrowed" | "mir_copy":
            writes = facts.writes.get((line, name), ())
            if not writes:
                return f"no MIR statement on line {line} writes {name}"
            if ann.family == "mir_copy":
                return None if any(w.copy for w in writes) else f"no write of {name} on line {line} is a copy"
            want = MIRWriteKind.OWNED if ann.family == "mir_owned" else MIRWriteKind.BORROWED
            kinds = sorted({w.kind.name.lower() if w.kind is not None else "no value kind" for w in writes})
            return None if all(w.kind is want for w in writes) else f"MIR writes {name} as {', '.join(kinds)}"
        case "mir_write":
            if facts.events_gap is not None:
                return f"storage not covered: {facts.events_gap}"
            if facts.events.get((line, name)):
                return None
            others = sorted(spelled for (at, spelled) in facts.events if at == line)
            return (f"no write event on line {line} replaces {name}"
                    + (f" (events replace {', '.join(others)})" if others else ""))
        case _:  # mir_borrows
            if facts.borrows_gap is not None:
                return f"dependencies not covered: {facts.borrows_gap}"
            if name not in facts.holders:
                return f"{name} holds no loan"
            states = facts.borrows.get((line, name), ())
            if not states:
                return f"no reachable MIR statement on line {line}"
            wrong = [s for s in states if s.referents != referents]
            if not wrong:
                return None
            return "; ".join(f"{name} borrows {{{'|'.join(sorted(s.referents))}}} after line {line} in bb{s.block}"
                             for s in wrong)


def validate_module_annotations(
    src_file: Path,
    src_dir: Path,
    ctx,
    verdicts: dict[tuple[int, str], tuple[MIRBodyVerdict, ...]],
    facts: dict[MIRBodyId, MIRLineFacts | None],
) -> list[str]:
    """Every comp-only annotation kind of one local module, against that
    module's own sema facts (`ctx`, None for a module with no analyzer) and
    MIR verdicts. Each error names the file, since line numbers alone are
    ambiguous across a case's modules. Runs inside `activate_compiler`."""
    from tpyc.sema.frame_traits import frame_traits_of_function
    errors: list[str] = []
    if ctx is not None:
        declared = ctx.declared_var_types
        errors += validate_type_annotations(src_file, declared)
        errors += validate_non_null_annotations(src_file, ctx.ptr_deref_facts)
        errors += validate_bounds_annotations(src_file, ctx.subscript_bounds_facts)
        errors += validate_div_annotations(src_file, ctx.div_zero_facts)
        errors += validate_cast_annotations(src_file, ctx.cast_safe_facts)
        errors += validate_send_sync_annotations(
            src_file, {key: (t.is_send(), t.is_sync()) for key, t in declared.items()})
        errors += validate_frame_annotations(
            src_file, {key: frame_traits_of_function(fi) for key, fi in ctx.frame_fact_fns.items()})
    errors += validate_mir_annotations(src_file, verdicts)
    errors += validate_mir_fact_annotations(src_file, verdicts, facts)
    try:
        label = src_file.relative_to(src_dir).as_posix()
    except ValueError:
        label = src_file.name
    return [f"{label}: {e}" for e in errors]


def validate_mir_fact_annotations(
    src_file: Path,
    verdicts: dict[tuple[int, str], tuple[MIRBodyVerdict, ...]],
    facts: dict[MIRBodyId, MIRLineFacts | None],
) -> list[str]:
    """Validate the line-level MIR fact family against the facts of every body
    the enclosing def emits; the fact must hold in each. Returns list of
    validation errors."""
    source = src_file.read_text()
    annotations = parse_mir_fact_annotations(source)
    if not annotations:
        return []
    tree = ast.parse(source)
    errors = []
    for ann in annotations:
        if ann.problem is not None:
            errors.append(f"Line {ann.line}: {ann.text}: {ann.problem}")
            continue
        node = _enclosing_def(tree, ann.line)
        if node is None:
            errors.append(f"Line {ann.line}: {ann.text} is not inside a def")
            continue
        bodies = verdicts.get((node.lineno, node.name), ())
        if not bodies:
            errors.append(f"Line {ann.line}: no MIR body recorded for '{node.name}'")
            continue
        for verdict in bodies:
            body_facts = facts.get(verdict.body)
            problem = (f"body not lowered: {verdict.reason}" if body_facts is None
                       else _mir_fact_problem(ann, body_facts))
            if problem is None:
                continue
            body = f" ({verdict.body.declaration})" if len(bodies) > 1 else ""
            errors.append(f"Line {ann.line}: expected {ann.text} in '{node.name}'{body} but {problem}")
    return errors


def module_to_expected_path(expected_dir: Path, mod_name: str,
                            ext: str) -> Path:
    """Snapshot path for one module's generated file, under `expected_dir`.

    Dots become directories, so the mapping round-trips: a module name cannot
    contain `/` and a path component cannot contain `.`, and a package `a`
    lands on the file `a.hpp` beside the directory `a/` its submodules use.

    Recognizes the `.hpp` / `.cpp` extensions, the `_fwd.hpp` cycle-peer
    forward-declaration header suffix and the `_inl.hpp` inline-generator-body
    header suffix (both live under include/).
    """
    subdir = "src" if ext == ".cpp" else "include"
    parts = mod_name.split('.')
    if len(parts) == 1:
        return expected_dir / subdir / f"{parts[0]}{ext}"
    rel_dir = '/'.join(parts[:-1])
    return expected_dir / subdir / rel_dir / f"{parts[-1]}{ext}"


def check_or_update(actual: str, expected_file: Path, description: str,
                    *, compare_only: bool = False,
                    name_function: bool = False) -> None:
    """Compare actual with expected, or update expected if UPDATE_EXPECTED is set.

    In update mode, creates parent directories and writes the file.
    In test mode, asserts that actual matches expected (missing file = empty expected).

    Pass ``compare_only=True`` to always compare and never write -- used by the
    cpy phase to verify CPython output against the canonical output.txt
    produced by the exec phase, even in update mode.

    ``name_function`` (generated-code snapshots) prefixes the failure with the
    function enclosing the first divergent hunk, so a diff deep in a large file
    names what changed without reading the hunk.
    """
    if UPDATE_EXPECTED and not compare_only:
        expected_file.parent.mkdir(parents=True, exist_ok=True)
        expected_file.write_text(actual)
    else:
        exists = expected_file.exists()
        expected = expected_file.read_text() if exists else ""
        if actual != expected:
            diff = _format_unified_diff(expected, actual, fromfile=str(expected_file), tofile="actual")
            # An absent snapshot diffs as an all-additions hunk, which reads
            # like a content change; say which it is.
            missing = "" if exists else " (no such file -- nothing snapshotted)"
            where = ""
            if name_function:
                where = f"diverges {_divergence_site(expected, actual)}\n"
            pytest.fail(
                f"{description} differs: {expected_file}{missing}\n"
                f"{where}{diff}",
                pytrace=False,
            )


_DEF_MARKER_RE = re.compile(r"^\s*// def (\w+)\(")
_CLASS_MARKER_RE = re.compile(r"^\s*// class (\w+)")


def first_divergent_line(expected: str, actual: str) -> int | None:
    """0-based index into `actual`'s lines of the first divergence, or None."""
    sm = difflib.SequenceMatcher(a=expected.splitlines(),
                                 b=actual.splitlines(), autojunk=False)
    for tag, _i1, _i2, j1, _j2 in sm.get_opcodes():
        if tag != "equal":
            return j1
    return None


def enclosing_function(lines: list[str], idx: int) -> str | None:
    """Name the function enclosing generated-code line `idx` by scanning
    backwards for the `// def name(...)` source marker codegen emits before
    every function/method body. A `// class` marker hit first means the
    divergence sits in the record declaration itself (field layout etc.);
    ctor markers (`__init__` sits inside the struct) qualify with the record
    name.
    """
    for i in range(min(idx, len(lines) - 1), -1, -1):
        m = _DEF_MARKER_RE.match(lines[i])
        if m:
            name = m.group(1)
            if name != "__init__":
                return name
            for k in range(i - 1, -1, -1):
                cm = _CLASS_MARKER_RE.match(lines[k])
                if cm:
                    return f"{cm.group(1)}.__init__"
            return name
        cm = _CLASS_MARKER_RE.match(lines[i])
        if cm:
            return f"class {cm.group(1)}"
    return None


def _divergence_site(expected: str, actual: str) -> str:
    idx = first_divergent_line(expected, actual)
    if idx is None:
        return "in whitespace / the trailing newline only"
    # Anchor on whichever side names an enclosing function: an emit that DROPS
    # lines can put actual's divergence point before any marker while the
    # expected side still sits inside one.
    fn = (enclosing_function(actual.splitlines(), idx)
          or enclosing_function(expected.splitlines(),
                                first_divergent_expected_line(expected, actual)))
    if fn is None:
        return f"outside any function marker (line {idx + 1})"
    return f"in `{fn}`"


def first_divergent_expected_line(expected: str, actual: str) -> int:
    """0-based index into `expected`'s lines of the first divergence (0 when
    the texts are equal -- callers only reach this on a known mismatch)."""
    sm = difflib.SequenceMatcher(a=expected.splitlines(),
                                 b=actual.splitlines(), autojunk=False)
    for tag, i1, _i2, _j1, _j2 in sm.get_opcodes():
        if tag != "equal":
            return i1
    return 0


def _format_unified_diff(expected: str, actual: str, fromfile: str, tofile: str, context: int = 3) -> str:
    """Return a readable unified diff for expected vs actual text."""
    diff_lines = list(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile=fromfile,
            tofile=tofile,
            lineterm="",
            n=context,
        )
    )
    if not diff_lines:
        return "(no visible line diff; content may differ by trailing newline or whitespace)"
    return "\n".join(diff_lines)


def _filter_lib_traceback(stderr: str) -> str:
    """Hide lib/tpy frames from traceback output while preserving the error."""
    lines = stderr.splitlines()
    filtered: list[str] = []
    for line in lines:
        normalized = line.replace("\\", "/")
        if '/lib/tpy/' in normalized or '/lib/cpy/' in normalized:
            continue
        filtered.append(line)
    out = "\n".join(filtered).strip()
    return out or stderr.strip()



_SKIP_DIRS = {"__tpyc__", "expected", "__pycache__"}


@functools.lru_cache(maxsize=1)
def _all_plugin_entry_extensions() -> tuple[str, ...]:
    """Collect every source extension claimed by any frontend plugin
    declared in an options.json under `tests/cases/`. Used by case
    discovery to glob `src/main.<ext>` for non-Python frontends
    without conftest having to know which DSLs exist.

    Plain `.py` is always included so plain-Python cases stay
    discoverable without an options.json. Plugins are loaded once
    per session via the lru_cache.
    """
    exts: set[str] = {".py"}
    if not CASES_DIR.exists():
        return tuple(sorted(exts))
    from tpyc.frontend_plugin import resolve_plugin_class
    seen_specs: set[str] = set()
    for opts_path in CASES_DIR.rglob("options.json"):
        try:
            cfg = json.loads(opts_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(cfg, dict):
            continue
        spec = cfg.get("plugin")
        if not isinstance(spec, str) or spec in seen_specs:
            continue
        seen_specs.add(spec)
        plugin_path = (PROJECT_ROOT / spec).resolve()
        if not plugin_path.is_file():
            continue
        # Read `extensions` off the class (a ClassVar) rather than
        # instantiating the plugin -- discovery runs once per session
        # at pytest startup, so calling `__init__` here would force
        # every plugin to support empty `dsl_opts` just for probing.
        # A plugin that fails class-load (missing PLUGIN, wrong
        # api_version) raises FrontendPluginError; let it propagate
        # so we surface real bugs instead of swallowing them.
        plugin_cls = resolve_plugin_class(str(plugin_path))
        for ext in plugin_cls.extensions:
            exts.add(ext)
    return tuple(sorted(exts))


def _discover_from_dirs(base_dirs: list[Path]):
    """Discover test cases from the given directories.

    Walks recursively looking for `src/` directories whose entry
    point matches one of the registered extensions (`.py` plus any
    extension a frontend plugin in an options.json claims). Build
    artifact trees (__tpyc__, expected, __pycache__) are skipped to
    avoid scanning thousands of irrelevant directories.

    Returns list of (name, case_dir, main_src) tuples.
    """
    entry_exts = _all_plugin_entry_extensions()
    glob_patterns = tuple(f"*{ext}" for ext in entry_exts)
    cases = []

    for base_dir in base_dirs:
        if not base_dir.exists():
            continue

        prefix = base_dir.name

        for dirpath, dirnames, _filenames in os.walk(base_dir):
            # Sorted: os.walk yields directory order, which differs
            # per filesystem, and xdist requires every worker to collect
            # the same order (remote workers may sit on another FS).
            dirnames[:] = sorted(
                d for d in dirnames if d not in _SKIP_DIRS
            )

            cur = Path(dirpath)
            if cur.name != "src":
                continue

            case_dir = cur.parent
            src_files: list[Path] = []
            for pat in glob_patterns:
                src_files.extend(cur.glob(pat))
            if not src_files:
                continue

            # Pick the entry point. A plugin-claimed extension wins
            # over `.py` so a frontend case can keep helper `.py`
            # files in src/ alongside its main source; within the
            # plugin-extension set we prefer one named `main.*`.
            plugin_exts = [e for e in entry_exts if e != ".py"]
            main_src = _pick_main_src(src_files, plugin_exts)

            rel_path = case_dir.relative_to(base_dir)
            name = f"{prefix}/{rel_path}".replace("\\", "/")
            cases.append((name, case_dir, main_src))

    return cases


def _pick_main_src(src_files: list[Path],
                   plugin_exts: list[str]) -> Path:
    """Choose one entry-point file from `src_files`. A file whose
    extension is registered by a frontend plugin wins over `.py`;
    within either group a name `main.*` wins over anything else;
    ties broken alphabetically. Always returns a value -- callers
    ensure `src_files` is non-empty."""
    plugin_set = set(plugin_exts)
    plugin_files = [p for p in src_files if p.suffix in plugin_set]
    py_files = [p for p in src_files if p.suffix == ".py"]
    candidates = plugin_files or py_files or src_files
    for c in candidates:
        if c.stem == "main":
            return c
    return sorted(candidates, key=lambda p: p.name)[0]


@functools.cache
def discover_cases():
    """Discover all test cases from cases/ directory.

    Returns list of (name, case_dir, main_src) tuples.
    Cached because multiple test files call this during parametrization.
    """
    return _discover_from_dirs([CASES_DIR])


def discover_success_cases():
    """Discover success test cases only (excludes error_ and panic_ prefixed tests).

    Returns list of (name, case_dir, main_src) tuples.
    """
    return [
        (name, case_dir, main_src)
        for name, case_dir, main_src in discover_cases()
        if not case_dir.name.startswith(("error_", "panic_"))
    ]
