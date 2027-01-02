"""
TurboPython Multi-Module Compiler

Orchestrates compilation of multiple modules, handling:
- Module discovery and dependency resolution
- Circular import detection
- Compilation in dependency order
- Export tracking for cross-module references
"""

from __future__ import annotations
import contextlib
import time
import heapq
import inspect
import itertools
import math
import os
import shutil
from types import ModuleType
from dataclasses import dataclass, field, replace
from functools import cache, partial
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple, NoReturn, TYPE_CHECKING

from .parse import Parser, ParseError, TpyModule, TpyImport, TpyVarDecl, RelativeImportKey, SourceLocation, is_module_declaration, runs_no_init_code
from .parse.imports import _IMPLICIT_MODULES, get_implicit_module_exports
from .parse.module_settings import NATIVE_MODULE as _NATIVE_MODULE, read_source_settings
from .parse.nodes import ImportRecord, RunStatement, TpyFunction
from .parse.parser import _WRAPPERS
from .identity_map import IdentityMap, IdentitySet
from .import_order import ImportOrder, ImportRun, deep_imports
from .module_run import ModuleRun, Origin, OriginKind
from .scc import strongly_connected_components
from .module_names import public_module_name as _public_module_name_of
from .sema import SemanticAnalyzer, SemanticError, Diagnostic, DiagnosticLevel
from .sema.analyzer import analyze_component_bodies, close_component
from .sema.alias_settle import settle_alias_optionals
from .sema.alias_step import (
    AliasStepError, check_deferred_markers, publish_aliases, resolve_component_aliases,
)
from .namespace import ConstantDecl
from .sema.context import PHASE_PHASE2_FIXPOINT
from .diagnostics import insert_in_source_order
from .sema.reach_analysis import compute_reached_symbols
from .sema.own_copy import OwnCopyVerdicts
from .sema.dead_arms import DisjointCheck, resolve_disjoint_checks
from .sema.registration import attach_enum_type_def, enum_info_of_ast
from .modules.resolver import ModuleResolver, ResolvedModule, resolution_drift
from .modules import get_builtin_module_names
from .frontend_plugin import (
    FrontendPlugin, FrontendPluginError, FrontendRegistry, WorkspaceContext,
)
from .frontend_diagnostics import FrontendDiagnostic, FrontendDiagnosticCategory
from .frontend_ir import lower_module
from .type_def_registry import (
    get_type_def as _get_type_def,
    attach_dynamic_type_def, TypeCategory, TypeDef as _TypeDef,
    latch_declared_native_flags, ProtocolCaches,
)
from .codegen_cpp import CodeGenerator, CodeGenOptions
from .codegen_cpp.context import CodeGenError, ThirRejectError
from .codegen_cpp.protocols import member_def, record_emission
from .thir.emit_signature import ReturnSlot, return_slot_kind
from .emitted_members import MemberKind, signature_is_template
from .codegen_cpp.context import (
    cpp_module_path, default_module_namespace, get_include_path,
    import_init_targets, module_to_include_path,
    module_native_global_names, qualify_native_name,
)
from .compilation_context import activate_compiler, rendering
from .codegen_cpp.analyzed import AnalyzedModule
from .codegen_cpp.generator import RenderUnit, env_for
from .cpp_names import escape_cpp_name
from .thir.reject import kept_by_survey
from .thir.lower.storage_write import (check_open_obligations,
                                       placeholder_warning)
from .facts import FactError, FactState, is_published, note_seal, provides
from .typesys import (AliasRef, RenderEnv, binding_alias_decl, cell_alias_decl, reexported_alias, RecursiveAliasInstanceType, CallSpellingKind, ModuleVarInfo, call_spelling, is_binding,
    TpyType, INT32, INT64, BIGINT, VOID, NominalType, record_owner,
    RecordInfo, FunctionInfo, ModuleInfo, ProtocolInfo, TypeAliasInfo,
    OwnType, OptionalType, UnionType, TupleType, PtrType, RefType, ReadonlyType,
    RecursiveUnionInfo, declares_whole_result_following, receiver_neutral_return,
    unwrap_ref_type, types_held_by_value, param_types_held_by_value,
    return_types_held_by_value, borrow_slot_types_held_by_value,
    accessor_role, clear_all_compilation_state, BUILTIN_RETURN_EXCEPTIONS,
)
from .type_def_registry import enum_info_of
from .module_names import declared_qname, module_from_qname, public_module_name
from .macro_loader import MacroImportSettingsError, MacroRegistry
from .build_cache import capture_input
from . import DEFAULT_INT_CHOICES  # noqa: F401 -- canonical home is tpyc/__init__ (light CLI import)
from . import get_lib_dir
from .toolchain import (  # noqa: F401 -- re-exported: external callers import these via tpyc.compiler
    CompilerNotFoundError, ToolchainUnsupportedError, CppCompilerConfig,
    FP_CONTRACT_OFF_FLAG,
    list_compilers,
    strict_warn_flags, discover_runtime_cpp_sources,
    third_party_source_driver, darwin_cross_ld_flags, shared_link_flags,
    absolute_path, PLATFORMS, platform_matches,
    _derive_c_compiler, _is_zig,
    _find_all_versioned, _find_best_versioned, _find_all_zig, _find_zig,
    _resolve_compiler, _auto_detect_compiler, _cxx_aliases,
)
from .outer_names import (
    Layer, OuterName, OuterNames, OwnKind, Pair, ParseRead, Target, TargetState, UnionRead,
    spread_star_names,
)
from .symbol_binding import (
    BindingCell, SymbolKind, install_binding, protocol_kind_for,
    resolve_definer, star_exportable,
)
from .run_bindings import (
    RunBinding, RunBindingKind, defined_by, deletion_message, import_spelling,
    reached_bindings, redefinition_message, statement_events, written_bindings,
)
from .mir.collect import (call_definitions, enumerate_body_sources, enumerate_sourced_bodies,
                          failed_verdict)
from .mir.definitions import MIRDefinitions
from .mir_workspace import MIRProgram, analyze_call_workspace
from .mir_diagnostics import CallSites, analyze_source, body_warnings, lowered_bodies

if TYPE_CHECKING:
    from .thir.module import LoweredModule
    from .codegen_cpp.context import CodeGenContext
    from .mir.collect import MIRAnalyses, MIRBodySource, MIRBodyVerdict
    from .mir.nodes import MIRFunction
    from .parse.type_resolver import TypeResolver


# What a module's own binding of a name is to its importers.
_TARGET_STATES: 'dict[SymbolKind | OwnKind | None, TargetState]' = {
    **dict.fromkeys((SymbolKind.RECORD, SymbolKind.ENUM, SymbolKind.PROTOCOL_STATIC,
                     SymbolKind.PROTOCOL_DYNAMIC), TargetState.TYPE),
    SymbolKind.TYPE_ALIAS: TargetState.ALIAS, OwnKind.ALIAS: TargetState.ALIAS,
    SymbolKind.FUNCTION: TargetState.FUNCTION, OwnKind.FUNCTION: TargetState.FUNCTION,
    SymbolKind.VARIABLE: TargetState.VARIABLE, OwnKind.VARIABLE: TargetState.VARIABLE,
}


@provides(ModuleVarInfo.final_value)
def _publish_final_value(var: ModuleVarInfo, value: object) -> None:
    """Publish an exported Final's folded value with the module's exports."""
    ModuleVarInfo.final_value.publish(var, value)


def parse_default_int_type(name: str) -> TpyType:
    """Parse CLI/compiler default-int setting into a concrete semantic type."""
    if name == "int32":
        return INT32
    if name == "int64":
        return INT64
    if name == "BigInt":
        return BIGINT
    raise ValueError(
        f"Unsupported default int type '{name}'. Expected one of: "
        f"{', '.join(DEFAULT_INT_CHOICES)}"
    )


def admitted_names(entries: list[tuple[str, str | None]],
                   target: str | None) -> list[str]:
    """The names of the (name, platform) settings `entries` the build
    `target` (a `PLATFORMS` key) admits -- every entry's with no target --
    in order, a repeated name at its first admitted occurrence."""
    return list(dict.fromkeys(
        name for name, platform in entries
        if target is None or platform_matches(platform, target)))


def _stdlib_root() -> Path:
    """The TPy stdlib's root directory, `<install>/lib/tpy/`."""
    return (get_lib_dir() / "tpy").resolve()


def _cmake_system_condition(platform: str | None) -> str | None:
    """The CMake `if()` condition admitting `platform` (a `PLATFORMS`
    key), None for an unfiltered entry."""
    if platform is None:
        return None
    return f'CMAKE_SYSTEM_NAME STREQUAL "{PLATFORMS[platform].cmake_system}"'


class BuildLayout:
    """Manages the build directory structure for compiled modules.

    Layout:
        output_dir/
          {entry_module}.d/        # root_dir (flat=False) or output_dir/ (flat=True)
            include/               # headers (shared across variants)
              {module}.hpp
              {pkg}/{mod}.hpp
            src/                   # sources (shared across variants)
              {module}.cpp
              {pkg}/{mod}.cpp
            runtime/               # bundled tpy runtime headers (when bundle_runtime=True)
              include/
                tpy/
            debug/                 # variant-specific build artifacts
              {entry_module}.o
              {entry_module}
            release/
              {entry_module}.o
              {entry_module}
    """

    def __init__(self, output_dir: Path, entry_module_name: str,
                 build_variant: str | None = None, flat: bool = False):
        self.output_dir = output_dir
        self.entry_module_name = entry_module_name
        self.root_dir = output_dir if flat else output_dir / f"{entry_module_name}.d"
        self.include_dir = self.root_dir / "include"
        self.src_dir = self.root_dir / "src"
        self.build_variant = build_variant
        self.build_dir = self.root_dir / build_variant if build_variant else self.root_dir

    @property
    def base_dir(self) -> Path:
        """The absolute dir holding every program-specific path of the
        build commands (sources, headers, objects, output): the cwd and
        CCACHE_BASEDIR the CLI runs them with when its config shares the
        build dir (`build_step_cwd`)."""
        return self.root_dir.absolute()

    def hpp_path(self, module_name: str) -> Path:
        """Path to the generated header for a module."""
        return self._module_path(module_name, ".hpp", self.include_dir)

    def fwd_hpp_path(self, module_name: str) -> Path:
        """Path to the cycle-member forward-declaration header
        (`<mod>_fwd.hpp`). Cycle peers include this instead of the
        full header to break the complete-type cycle for pointer /
        reference positions.
        """
        return self._module_path(module_name, "_fwd.hpp", self.include_dir)

    def inl_hpp_path(self, module_name: str) -> Path:
        """Path to the header of a module's small inline generator bodies
        (`<mod>_inl.hpp`), which every dependent .cpp includes after its
        other headers."""
        return self._module_path(module_name, "_inl.hpp", self.include_dir)

    def cpp_path(self, module_name: str) -> Path:
        """Path to the generated source for a module."""
        return self._module_path(module_name, ".cpp", self.src_dir)

    @staticmethod
    def _module_path(module_name: str, suffix: str, base_dir: Path) -> Path:
        """Build a file path for `module_name` under `base_dir`.

        Honors the `__tpy__` "includes" override (which gives a `.hpp`
        path; we strip and re-suffix). Otherwise dotted names map to
        nested directories with the leaf name as the file stem.
        `suffix` is the trailing component (".hpp", ".cpp",
        "_fwd.hpp", ...).
        """
        override = get_include_path(module_name)
        if override is not None:
            return base_dir / (override.removesuffix('.hpp') + suffix)
        parts = module_name.split('.')
        leaf = f"{parts[-1]}{suffix}"
        if len(parts) == 1:
            return base_dir / leaf
        return base_dir / Path(*parts[:-1]) / leaf

    def binary_path(self) -> Path:
        """Path to the output binary."""
        return self.build_dir / self.entry_module_name

    def so_path(self) -> Path:
        """Path to the output CPython extension shared object
        (ext module builds). A bare `<mod>.so` -- CPython accepts
        that on sys.path without the platform EXT_SUFFIX."""
        return self.build_dir / f"{self.entry_module_name}.so"

    def build_cpp_commands(
        self,
        runtime_include_dir: Path,
        cpp_files: list[Path],
        output: Path | None = None,
        opt_flags: list[str] | None = None,
        config: CppCompilerConfig | None = None,
        extra_objects: list[str] | None = None,
        extra_include_dirs: list[Path] | None = None,
        force_includes: list[Path] | None = None,
        extra_link_flags: list[str] | None = None,
        c_sources: list[tuple[Path, list[str]]] | None = None,
        runtime_cpp_sources: list[Path] | None = None,
        shared: bool = False,
        step_cwd: Path | None = None,
        debug: bool = False,
    ) -> list[list[str]]:
        """Build C++ compilation commands: per-file compile steps + a link step.

        Always splits into per-file -c steps and a final link, enabling
        parallel compilation and per-file ccache caching. The last element
        of the returned list is always the link step.

        Args:
            runtime_include_dir: Path to the tpy runtime include directory.
            cpp_files: List of C++ source files to compile.
            output: Output binary path. Defaults to self.binary_path().
            opt_flags: Optimization flags (e.g., ["-O3"]).
            config: Compiler configuration. Defaults to the config for `g++`.
            extra_objects: Pre-compiled object files to include in the link step.
            extra_include_dirs: Additional include directories (-I flags).
            force_includes: Headers to force-include via -include flag.
            extra_link_flags: Additional link-line flags (e.g. -lpcre2-8 from
                              third-party deps in system mode).
            c_sources: Bundled third-party source files, each paired with its
                       own list of compile flags. `.c` files compile with the
                       C compiler derived from config.compiler, `.cpp` files
                       with the C++ driver. Used to build vendored deps like
                       PCRE2 or Hinnant date inline with the user binary.
            runtime_cpp_sources: TPy-owned C++ runtime sources (typically
                       discovered under runtime/cpp/src/ via
                       `discover_runtime_cpp_sources`). Compiled with the
                       same C++ toolchain + include paths as generated user
                       code; .o files go into a `runtime/` subdir of the
                       build dir (prefix avoids stem collisions with user
                       modules of the same name).
            shared: Emit a shared object (ext module builds): every
                       TU is compiled `-fPIC` and the final step links a
                       loadable `.so` instead of an executable (the recipe
                       itself is per-target -- see `shared_link_flags`).
            step_cwd: The absolute dir the caller runs every step from
                       (`run_build_step(cmd, step_cwd)`; the CLI's
                       `build_step_cwd`), or None for the caller's cwd.
                       Paths under it are spelled relative to it.
            debug: A debug build (`-g`): every path stays absolute.
        """
        if config is None:
            config = CppCompilerConfig.for_compiler(CppCompilerConfig().compiler)
        if output is None:
            output = self.binary_path()

        # Paths under the step cwd are spelled relative to it, so a program's
        # commands are the same in every build dir: zig's own object cache
        # keys on the literal command line (ccache rewrites them itself under
        # CCACHE_BASEDIR). Not for a debug build: zig would then hand a second
        # program an object whose debug info names the first program's build
        # dir. Every other path is absolute, so it names the same file from
        # any cwd.
        relative_root = None if debug else step_cwd

        def ap(path: str | Path) -> str:
            # Both sides keep their `..` (`absolute_path`; `step_cwd` is never
            # resolved, e.g. `base_dir`), so the lexical relative_to agrees
            # with the kernel's walk from the cwd.
            full = absolute_path(path)
            if relative_root is not None:
                try:
                    return str(Path(full).relative_to(relative_root))
                except ValueError:
                    pass
            return full

        extra_includes: list[str] = []
        for d in (extra_include_dirs or []):
            extra_includes += ["-I", ap(d)]
        force_include_flags: list[str] = []
        for h in (force_includes or []):
            force_include_flags += ["-include", ap(h)]

        toolchain_flags = [
            *config.compiler, f"-std={config.std}",
            *(opt_flags or []),
            *(["-fPIC"] if shared else []),
            *config.extra_flags,
            *config.warn_flags,
            "-I", ap(runtime_include_dir),
        ]
        # Generated TUs keep the extra include dirs: a user `@native` module
        # declaring a managed library may include its public headers (the
        # dir `bundled_user_include_dir` names), though the stdlib's own
        # facades never do.
        common = [
            *toolchain_flags,
            "-I", ap(self.include_dir),
            *extra_includes,
            *force_include_flags,
        ]

        self.build_dir.mkdir(parents=True, exist_ok=True)

        # Always split: compile each .cpp -> .o, then link .o files.
        # This enables parallel compilation and per-file ccache caching.
        obj_files: list[str] = []
        cmds: list[list[str]] = []
        for cpp in cpp_files:
            # Mangle path to avoid .o collisions for package modules
            try:
                rel = cpp.relative_to(self.src_dir)
                obj_name = str(rel).replace(os.sep, "_").removesuffix(".cpp") + ".o"
            except ValueError:
                obj_name = cpp.stem + ".o"
            obj = self.build_dir / obj_name
            obj_files.append(ap(obj))
            prefix = ["ccache"] if config.ccache else []
            cmds.append([
                *prefix, *common,
                "-c", "-o", ap(obj), ap(cpp),
            ])

        # Bundled third-party source files (e.g. PCRE2, Hinnant date in
        # bundled mode); per-file driver via `third_party_source_driver`.
        if c_sources:
            third_party_dir = self.build_dir / "third_party"
            third_party_dir.mkdir(parents=True, exist_ok=True)
            for c_file, c_extra_flags in c_sources:
                obj = third_party_dir / (c_file.stem + ".o")
                obj_files.append(ap(obj))
                prefix = ["ccache"] if config.ccache else []
                driver = third_party_source_driver(
                    c_file, config.compiler, config.std)
                cmds.append([
                    *prefix, *driver,
                    *(opt_flags or []),
                    # These objects link into the .so too, so they need -fPIC
                    # like the generated TUs (common carries it; this path
                    # doesn't use common).
                    *(["-fPIC"] if shared else []),
                    *c_extra_flags,
                    "-c", "-o", ap(obj), ap(c_file),
                ])

        # TPy-owned runtime .cpp files. Same C++ toolchain as user code,
        # but neither the program's headers, the extra include dirs nor the
        # PCH: they include only runtime headers (the `*_shim` sources that
        # include a third-party library's own headers are that library's
        # `c_sources`, with its flags), so their commands stay the same in
        # every program, whichever third-party libraries it uses (one cache
        # entry), and they skip parsing the whole PCH. Object
        # names derive from the path relative to runtime/cpp/src/ to avoid
        # collisions with user modules whose .cpp happens to share a stem.
        if runtime_cpp_sources:
            rt_src_root = runtime_include_dir.parent / "src"
            rt_obj_dir = self.build_dir / "runtime"
            rt_obj_dir.mkdir(parents=True, exist_ok=True)
            for rt_cpp in runtime_cpp_sources:
                try:
                    rel = rt_cpp.relative_to(rt_src_root)
                    obj_name = "rt_" + str(rel).replace(os.sep, "_").removesuffix(".cpp") + ".o"
                except ValueError:
                    obj_name = "rt_" + rt_cpp.stem + ".o"
                obj = rt_obj_dir / obj_name
                obj_files.append(ap(obj))
                prefix = ["ccache"] if config.ccache else []
                cmds.append([
                    *prefix, *toolchain_flags,
                    "-c", "-o", ap(obj), ap(rt_cpp),
                ])

        cmds.append([
            *config.compiler,
            # zig builds its own libc++ / libunwind at link time, at the
            # optimization level the link line names.
            *(opt_flags or []),
            # Link-only: a darwin-cross driver would otherwise pick the host's
            # ELF `ld`. Not on config.compiler (it errors as unused on -c
            # compiles); the link is the single place it belongs.
            *darwin_cross_ld_flags(config.compiler, config.target_platform),
            *(shared_link_flags(config.target_platform) if shared else []),
            "-o", ap(output),
            *obj_files,
            *(extra_objects or []),
            *config.link_flags,
            *(extra_link_flags or []),
        ])
        return cmds

    def generate_cmake(
        self,
        runtime_include_dir: Path,
        cpp_files: list[Path],
        link_libs: list[tuple[str, str | None]] | None = None,
        extra_include_dirs: list[Path] | None = None,
        bundle_runtime: bool = True,
        third_party_libs: list[tuple[Any, str | None]] | None = None,
        runtime_cpp_sources: list[Path] | None = None,
        compile_definitions: list[str] | None = None,
    ) -> Path:
        """Generate a .cmake include file with source/include/link variables.

        Produces sources.cmake that sets:
          TPYC_SOURCES      -- list of generated .cpp files
          TPYC_INCLUDE_DIRS -- include directories (generated headers + runtime)
          TPYC_LIBRARIES    -- link libraries (from `__tpy__` "links",
                               extended at configure time by third-party
                               selectors); an entry with a "platform" is
                               appended under `if(CMAKE_SYSTEM_NAME ...)`
          TPYC_COMPILE_DEFINITIONS -- defines the build options selected
                               (`--no-signals`); empty by default. They change
                               the runtime headers, so they go on every TU
                               that includes them, the host's own included.
          TPYC_COMPILE_OPTIONS -- compiler options the generated code needs
                               for CPython's float results; they go on the
                               same TUs.
          TPYC_CXX_STANDARD -- required C++ standard (23)

        When bundle_runtime is True (default), the runtime headers are copied
        into the output directory so the result is self-contained.

        link_libs: (lib, platform) pairs of the plain "links" entries.
        third_party_libs: (`tpyc.build.third_party.ThirdPartyLib`, platform)
        pairs; each library gets the 3-mode CMake selector, under the
        CMake condition of its platforms. When bundle_runtime
        is True, vendored source trees are also copied alongside the runtime
        so the output is fully self-contained.

        Users include() this from their CMakeLists.txt.
        """
        cmake_path = self.root_dir / "sources.cmake"
        cmake_dir = "${CMAKE_CURRENT_LIST_DIR}"

        sources = []
        for cpp in cpp_files:
            try:
                sources.append(f"{cmake_dir}/{cpp.relative_to(self.root_dir)}")
            except ValueError:
                sources.append(str(cpp))

        include_dirs = []
        include_dirs.append(f"{cmake_dir}/{self.include_dir.relative_to(self.root_dir)}")

        runtime_cpp_dir = runtime_include_dir.parent  # .../runtime/cpp
        runtime_src_dir = runtime_cpp_dir / "src"

        if bundle_runtime:
            bundled_dir = self.root_dir / "runtime" / "include"
            if bundled_dir.exists():
                shutil.rmtree(bundled_dir)
            shutil.copytree(runtime_include_dir, bundled_dir)
            include_dirs.append(f"{cmake_dir}/runtime/include")
            # Bundle runtime sources too so the sources.cmake is self-contained
            # (references paths under `runtime/src/` rather than reaching back
            # into the original toolchain checkout).
            if runtime_cpp_sources and runtime_src_dir.is_dir():
                bundled_src = self.root_dir / "runtime" / "src"
                if bundled_src.exists():
                    shutil.rmtree(bundled_src)
                shutil.copytree(runtime_src_dir, bundled_src)
                for rt_cpp in runtime_cpp_sources:
                    try:
                        rel = rt_cpp.relative_to(runtime_src_dir)
                        sources.append(f"{cmake_dir}/runtime/src/{rel}")
                    except ValueError:
                        sources.append(str(rt_cpp))
        else:
            try:
                include_dirs.append(f"{cmake_dir}/{os.path.relpath(runtime_include_dir, self.root_dir)}")
            except ValueError:
                include_dirs.append(str(runtime_include_dir))
            for rt_cpp in (runtime_cpp_sources or []):
                try:
                    sources.append(f"{cmake_dir}/{os.path.relpath(rt_cpp, self.root_dir)}")
                except ValueError:
                    sources.append(str(rt_cpp))

        for extra_d in (extra_include_dirs or []):
            try:
                include_dirs.append(f"{cmake_dir}/{os.path.relpath(extra_d, self.root_dir)}")
            except ValueError:
                include_dirs.append(str(extra_d))

        link_libs = link_libs or []
        # Every entry appends in declaration order under its own condition
        # and a repeated name keeps its first ADMITTED occurrence, the rule
        # the direct build applies, so both link in the same order.
        leading = 0
        while leading < len(link_libs) and link_libs[leading][1] is None:
            leading += 1

        lines = [
            "# Generated by tpyc -- include() this from your CMakeLists.txt",
            "#",
            "# Example usage:",
            "#   include(path/to/sources.cmake)",
            "#   add_executable(myapp ${TPYC_SOURCES})",
            "#   target_include_directories(myapp PRIVATE ${TPYC_INCLUDE_DIRS})",
            "#   target_link_libraries(myapp PRIVATE ${TPYC_LIBRARIES})",
            "#   target_compile_definitions(myapp PRIVATE ${TPYC_COMPILE_DEFINITIONS})",
            "#   target_compile_options(myapp PRIVATE ${TPYC_COMPILE_OPTIONS})",
            "#   set_target_properties(myapp PROPERTIES CXX_STANDARD ${TPYC_CXX_STANDARD})",
            "",
            "set(TPYC_SOURCES",
        ]
        for src in sources:
            lines.append(f"    {src}")
        lines.append(")")
        lines.append("")

        lines.append("set(TPYC_INCLUDE_DIRS")
        for d in include_dirs:
            lines.append(f"    {d}")
        lines.append(")")
        lines.append("")

        lines.append("set(TPYC_LIBRARIES")
        for lib, _ in link_libs[:leading]:
            lines.append(f"    {lib}")
        lines.append(")")
        for lib, platform in link_libs[leading:]:
            condition = _cmake_system_condition(platform)
            if condition is None:
                lines.append(f"list(APPEND TPYC_LIBRARIES {lib})")
            else:
                lines += [f"if({condition})",
                          f"    list(APPEND TPYC_LIBRARIES {lib})",
                          "endif()"]
        lib_names = [lib for lib, _ in link_libs]
        if len(set(lib_names)) < len(lib_names):
            lines.append("list(REMOVE_DUPLICATES TPYC_LIBRARIES)")
        lines.append("")

        # Third-party libraries (PCRE2 etc.). Each lib emits a 3-mode
        # selector that appends to TPYC_LIBRARIES and, in bundled mode,
        # add_subdirectory()s the vendored copy.
        if third_party_libs:
            from .build.third_party import (
                emit_cmake_snippet, bundle_source_tree, collect_licenses,
                cmake_selected_marker,
            )
            managed = {lib.name: lib for lib, _ in third_party_libs}
            names = [lib.name for lib, _ in third_party_libs]
            repeated = {n for n in names if names.count(n) > 1}
            # Declaration order, each entry under its own condition; a
            # repeated library's selector runs only at its first ADMITTED
            # occurrence (the marker is set from then on), so it is
            # configured once and links where the direct build puts it.
            seen: set[str] = set()
            for lib, platform in third_party_libs:
                condition = _cmake_system_condition(platform)
                marker = cmake_selected_marker(lib)
                if lib.name in seen:
                    once = f"NOT DEFINED {marker}"
                    condition = (once if condition is None
                                 else f"({condition}) AND {once}")
                indent = "" if condition is None else "    "
                if condition is not None:
                    lines.append(f"if({condition})")
                lines.append(emit_cmake_snippet(lib, indent=indent))
                if lib.name in repeated:
                    lines.append(f"{indent}set({marker} TRUE)")
                if condition is not None:
                    lines.append("endif()")
                lines.append("")
                if bundle_runtime and lib.name not in seen:
                    bundle_source_tree(lib, self.root_dir)
                seen.add(lib.name)
            for name in dict.fromkeys(names):
                if name in repeated:
                    lines.append(f"unset({cmake_selected_marker(managed[name])})")
            if repeated:
                lines.append("")
            if bundle_runtime:
                collect_licenses(list(managed.values()), self.root_dir)

        lines.append("set(TPYC_COMPILE_DEFINITIONS")
        for definition in (compile_definitions or []):
            lines.append(f"    {definition}")
        lines.append(")")
        lines.append("")

        lines.append("set(TPYC_COMPILE_OPTIONS")
        lines.append(f"    {FP_CONTRACT_OFF_FLAG}")
        lines.append(")")
        lines.append("")

        lines.append("set(TPYC_CXX_STANDARD 23)")
        lines.append("")

        cmake_path.parent.mkdir(parents=True, exist_ok=True)
        cmake_path.write_text("\n".join(lines) + "\n")
        return cmake_path


@dataclass
class ModuleExports:
    """Exports from a compiled module.

    Contains all items that can be imported from this module:
    - functions: dict of function name -> list of FunctionInfo (overloads)
    - records: dict of record name -> RecordInfo
    - protocols: dict of protocol name -> ProtocolInfo
    - variables: dict of variable name -> TpyType

    Re-export attribution lives on the per-module attribute table
    (`CompiledModule.module_attributes`), keyed by local name. The cell's
    `binding.defining_module` carries the chain-flattened ultimate
    definer; `binding.canonical_name` carries the name in that definer.
    """
    functions: dict[str, list[FunctionInfo]] = field(default_factory=dict)
    records: dict[str, RecordInfo] = field(default_factory=dict)
    protocols: dict[str, ProtocolInfo] = field(default_factory=dict)
    enums: dict[str, 'NominalType'] = field(default_factory=dict)
    variables: dict[str, TpyType] = field(default_factory=dict)
    type_aliases: dict[str, 'TypeAliasInfo'] = field(default_factory=dict)
    # Subset of type_aliases that are recursive union aliases (compile to a
    # C++ wrapper struct). Cross-module consumers need this to qualify the
    # alias name with the defining module's namespace.
    recursive_union_names: set[str] = field(default_factory=set)
    # Names of variables declared Final[T] in this module. Kept separate from
    # `variables` because FinalType is stripped at sema registration time.
    final_variables: set[str] = field(default_factory=set)
    # The Finals among them whose initializer is no C++ constant expression
    # (`ModuleVarInfo.runtime_final`).
    runtime_final_variables: set[str] = field(default_factory=set)
    # The folded value of each Final that folds to one
    # (`ModuleVarInfo.final_value`).
    final_values: dict[str, object] = field(default_factory=dict)
    # Defining modules this module's generated code references. Populated
    # by sema.reach_analysis after analysis; threaded into ModuleInfo.reached.
    reached: set[str] = field(default_factory=set)


class _SkeletonSnapshot(NamedTuple):
    """Identity snapshot of a module's pre-populated skeleton sema
    objects. Recorded by `_pre_populate_decl_exports`, consumed and
    then cleared by `_verify_skeleton_adoption` at the end of
    `_finalize_declarations`. See `Compiler._verify_skeleton_adoption`
    for the invariant being checked.
    """
    records: dict[str, object]            # name -> the skeleton RecordInfo
    protocols: dict[str, object]          # name -> the skeleton ProtocolInfo
    functions: dict[str, tuple]           # name -> (skeleton list, its [0])


@dataclass
class CompiledModule:
    """A compiled module with its AST and exports."""
    name: str
    path: Path
    ast: TpyModule
    exports: ModuleExports
    is_entry_point: bool
    is_package_init: bool = False
    analyzer: SemanticAnalyzer | None = None
    # Per-module attribute table: short local name -> BindingCell.
    # Each cell's binding carries kind + chain-flattened defining_module
    # + canonical_name. Sole source of truth for re-export attribution
    # across sema and codegen. See docs/MUTUAL_IMPORTS_DESIGN.md.
    module_attributes: dict[str, BindingCell] = field(default_factory=dict)
    # Set by `_pre_populate_decl_exports`, cleared by
    # `_verify_skeleton_adoption` once finalization completes; lives
    # on the module only for the brief sema-phase window between the
    # two calls.
    _skeleton_ids: _SkeletonSnapshot | None = None


@dataclass
class StoreClasses:
    """The classes a field store may run code of, inherited members
    included: by property name those with a setter, and those with a
    `__deref__`, which reaches another class's setter."""
    setters: dict[str, list[NominalType]] = field(default_factory=dict)
    derefs: list[NominalType] = field(default_factory=list)


@dataclass
class EmittedModule:
    """One module of a program emission: its lowering generator and
    lowered module, then its printer, sources and the THIR faces its
    lowering and its printing witnessed."""
    compiled: 'CompiledModule'
    # Dropped once a module the caller does not keep has printed.
    codegen: 'CodeGenerator | None'
    lowered: 'LoweredModule | None'
    lower_faces: dict[str, int] = field(default_factory=dict)
    printer: 'CodeGenerator | None' = None
    sources: 'ModuleSources | None' = None
    print_faces: dict[str, int] = field(default_factory=dict)
    # Wall time its lowering and its printing took.
    seconds: float = 0.0

    @property
    def faces(self) -> dict[str, int]:
        """Every face this module's lowering and printing witnessed."""
        out = dict(self.lower_faces)
        for face, n in self.print_faces.items():
            out[face] = out.get(face, 0) + n
        return out


@dataclass
class ProgramEmission:
    """A program's emission (`Compiler.emit_program`): its modules in
    order, and the MIR warnings added once every module printed."""
    modules: list[EmittedModule] = field(default_factory=list)
    held_warnings: 'list[tuple[CompiledModule, Diagnostic]]' = field(default_factory=list)


# What a caller runs MIR as, over the lowered modules: each module's
# verdicts (`AnalyzedModule`, by module name) and the warnings it found,
# which `emit_program` adds once printing succeeded.
ProgramMIR = Callable[['Compiler', 'list[tuple[CompiledModule, LoweredModule]]'],
                      'tuple[dict[str, AnalyzedModule], list[tuple[CompiledModule, Diagnostic]]]']


@dataclass(frozen=True)
class ModuleSources:
    """One module's generated C++, before it is written to a `BuildLayout`.
    An empty `hpp` means the module emits no header (a native module), and
    an empty `cpp` beside it no files at all."""
    hpp: str
    cpp: str
    fwd: str | None = None
    inl: str | None = None
    ext_glue: str | None = None


def _face_delta(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    """The face witnesses recorded since `before`."""
    return {face: n - before.get(face, 0) for face, n in after.items()
            if n != before.get(face, 0)}


class CompileError(Exception):
    """Error during multi-module compilation."""
    def __init__(self, message: str, module_name: str | None = None, path: Path | None = None,
                 lineno: int | None = None):
        self.message = message
        self.module_name = module_name
        self.path = path
        self.lineno = lineno
        super().__init__(message)

    def format(self) -> str:
        """Format error with module context."""
        if self.path:
            if self.lineno:
                return f"{self.path.name}:{self.lineno}: error: {self.message}"
            return f"{self.path.name}: error: {self.message}"
        if self.module_name:
            return f"module '{self.module_name}': error: {self.message}"
        return f"error: {self.message}"


class LayerReuseRefused(Exception):
    """A prepared compiler's layers do not hold for the program `finish`
    was asked to compile; the program must be compiled from scratch. Not a
    CompileError: nothing is wrong with the program."""


class Compiler:
    """Multi-module compiler for TurboPython.

    Handles module discovery, dependency resolution, and compilation order.
    """

    def __init__(self, entry_point: Path, default_int: str = "int32",
                 lib_dirs: list[Path] | None = None,
                 frontend_registry: 'FrontendRegistry | None' = None):
        """Initialize compiler with entry point path.

        Args:
            entry_point: Path to the main source file.
            default_int: Unannotated integer literal default type.
            lib_dirs: Extra directories to search for library modules.
                Whether the TPy stdlib is present is encoded purely by
                whether `lib/tpy/` appears in this list -- the CLI's
                `--no-stdlib` flag drops it. `_discover_via_plugin`
                surfaces the resulting state to plugins via
                `WorkspaceContext.no_stdlib`.
            frontend_registry: Optional registry of frontend plugins
                (one per non-Python source extension). When set, files
                whose extension matches a registered plugin are routed
                through the plugin + lowering pass instead of `Parser`.
        """
        self.entry_point = entry_point.resolve()
        self.resolver: ModuleResolver | None = ModuleResolver(
            self.entry_point.parent,
            extra_dirs=lib_dirs or [],
            extra_extensions=tuple(sorted(
                frontend_registry.all_extensions()
                if frontend_registry is not None else ()
            )),
        )
        self.default_int_type = parse_default_int_type(default_int)
        self.frontend_registry = frontend_registry
        self._init_shared()

    def _init_shared(self) -> None:
        """Initialize state shared by both file and stdin compilation paths."""
        self.modules: dict[str, CompiledModule] = {}
        # The entry module, found once (`compiled_module("__main__")`).
        self._entry_compiled: CompiledModule | None = None
        # Workspace-wide ModuleInfo dict aliased into every analyzer's
        # TypeRegistry.modules. See SemanticAnalyzer.__init__ for the
        # ownership rule: per-module short-name bindings stay
        # per-analyzer; only the qname-keyed `modules` surface is shared
        # so cross-module lookups see every peer's contribution.
        self._shared_modules: dict[str, ModuleInfo] = {}
        # The managed facts' per-compilation state: solves in progress, open
        # trait windows, the audit log (`--explain-fact`, `--dump-facts`),
        # import-cycle peers (`tpyc/facts`).
        self.facts = FactState()
        # Protocol method resolution orders, ancestor answers and method
        # lists; a protocol's answers are dropped when it or an ancestor
        # registers, since a cycle peer's skeleton completes late.
        self.protocol_caches = ProtocolCaches()
        # Per-module map of cycle peers (populated by
        # `_compute_compile_order` from Tarjan SCC output). Codegen
        # consults this to swap full <peer>.hpp includes for
        # <peer>_fwd.hpp in the header path.
        self._cycle_peers: dict[str, frozenset[str]] = {}
        # Each C++ cycle peer's full import SCC (native members included),
        # which the cycle diagnostics name.
        self._cycle_import_component: dict[str, frozenset[str]] = {}
        # Direct user-module import edges, recorded by the SCC pass.
        self._import_succ: dict[str, list[str]] = {}
        # Each discovered module's place in the order discovery finished
        # it -- after its package initializers and all its imports, as
        # CPython finishes loading it -- continued by every layer: the
        # order the import components are compiled in (`_order_components`).
        self._discovery_finish: dict[str, int] = {}
        # The dotted prefixes of the analyzed layers' modules that were no
        # package initializer when the layer was planned, each with the
        # first module it prefixes (`_check_late_packages`), and the modules
        # whose prefixes are recorded.
        self._packageless_prefixes: dict[str, str] = {}
        self._prefixes_recorded: set[str] = set()
        # The resolution of each dotted name the layer being discovered asked
        # about, misses included (`_resolve`): its file, whether it is a
        # package initializer and the plugin owning it (whether it is a macro
        # module is `_macro_only`'s, decided when discovery reads it). Valid
        # for one layer: a later layer resolves again, so a file that
        # appeared meanwhile is seen (`_check_late_packages`).
        self._resolutions: dict[str, ResolvedModule | None] = {}
        # Each macro-only module discovery has entered, with its resolution.
        # Entered once: an entry is the done mark. Its `macro_deps` are its
        # direct edges (`MacroRegistry.get_deps`); what an importer loads
        # through them is walked per importer (`_append_loads`).
        self._macro_only: dict[str, ResolvedModule] = {}
        # Each module discovered since the last layer was planned, with the
        # modules each import statement names (None: the imports no statement
        # names) and the relative imports' dropped `TpyImport`s. What they
        # load is expanded once discovery has finished (`_expand_loads`): a
        # `macro_deps` target is not yet discovered while its macro module's
        # first dependency is.
        self._pending_loads: list[tuple[
            str, TpyModule, list[tuple[ImportRecord | None, list[str]]],
            IdentitySet]] = []
        # Per-module `<mod>_inl.hpp` verdicts and import closures, both asked
        # once per generated module -- each answer is a scan.
        self._emits_inl_cache: dict[str, bool] = {}
        self._reach_cache: dict[str, frozenset[str]] = {}
        # The part of it the import statements alone reach, and
        # `store_classes_seen_by` over that, from each module's own
        # classes; kept as long.
        self._import_closure_cache: dict[str, frozenset[str]] = {}
        self._own_store_classes: dict[str, StoreClasses] = {}
        self._seen_store_classes: dict[str, StoreClasses] = {}
        # The import components (Tarjan SCCs) in compile order, each
        # member list in compile order; `compile_order` is their flattening.
        self.compile_components: list[list[str]] = []
        # The implicit-stdlib front of the layer being planned
        # (`_compute_compile_order`): its components declare and close in
        # order; their bodies run once every front component has closed and
        # the builtins are re-indexed.
        self._front_modules: set[str] = set()
        # Modules whose import component has closed.
        self._closed_modules: set[str] = set()
        self.compile_order: list[str] = []
        # The qnames of the generic classes TPy emits itself, known from
        # their declarations before their TypeDef is attached
        # (`NominalType.is_emitted_generic_class`), so a field or signature
        # validated earlier in the module asks the same as a later one.
        self.declared_generic_classes: set[str] = set()
        # The program's import run order and the peers suspended while each
        # module runs: what a cycle member may read of a peer at import.
        self.import_order: ImportOrder | None = None
        # The run of the program's imports that discovery is (`ImportRun`).
        self.import_run = ImportRun(self.modules, self._written_events)
        # Generated CPython extension glue .cpp paths (one per ext_module),
        # collected here during codegen for the build driver to add to the
        # link set after the per-module generation loop.
        self._ext_glue_cpp_paths: list[Path] = []
        # Count of bodies lowered through THIR, reported by the test harness.
        self._thir_routed_bodies = 0
        # The last `emit_program`'s modules, a failed emission's included.
        self.program_emission: ProgramEmission | None = None
        # Parameter defaults that read storage of an import-cycle peer of the
        # module declaring them, whose header sees that peer only through
        # its forward declarations (`TypeRegistrar.resolve_defaults`).
        self.cycle_peer_defaults: IdentitySet = IdentitySet()
        # Each queued default's judgment by its `DefaultDecl`, for a call
        # meeting it before its module's drain judged it (`judged_now`);
        # emptied once a component's declarations are judged.
        self.default_pulls: IdentityMap = IdentityMap()
        # The defaults being judged, innermost last, each with its owner and
        # parameter name: one met again is a cycle of defaults.
        self.defaults_in_progress: list = []
        # The methods C++ calls with fewer arguments than they declare, a
        # default past them: by body, each (arity, protocol name) from a
        # committed protocol conformance (`protocol_call_arity`); the
        # (class, protocol) pairs recorded.
        self.short_calls: IdentityMap = IdentityMap()
        self.short_calls_seen: set = set()
        # Each registered method's source bodies by (owning type, name), for
        # a statement-level question its mutation facts do not answer.
        self.method_bodies: dict[tuple[str | None, str], list] = {}
        # The dunder calls each node makes without spelling them
        # (sema/receiver_calls.py record_implicit_call), read across modules
        # by the frame rules.
        self.implicit_calls: IdentityMap = IdentityMap()
        # The tests answered False for two unrelated classes, warned on once
        # every module's classes are known (sema/dead_arms.py).
        self.pending_disjoint_checks: list[DisjointCheck] = []
        # The builtin each call's callee resolved to (`range`; "" for any
        # other callee), decided by sema (`SemanticContext.calls_builtin`)
        # and read by the lowering's builtin-shaped routes.
        self.builtin_callees: IdentityMap = IdentityMap()
        # Per-face witness counts (thir/faces.py) for the harness's
        # zero-witness report.
        self._thir_face_witnesses: dict[str, int] = {}
        # Witnesses recorded since the current lowering attempt began, so a
        # body whose lowering raises can undo them (thir/faces.py
        # rollback_witnesses). None between attempts: emit-time witnesses
        # belong to a body that already lowered and must never be rolled back
        # by a later attempt.
        self._thir_face_journal: dict[str, int] | None = None
        # Per-module names of the bodies THIR lowered (ctors as
        # `Rec.__init__`).
        self._thir_routed_names: dict[str, frozenset[str]] = {}
        # First-reject slot: the reason and position the reject diagnostic
        # reports (thir/reject.py), and the reject's own sentence when it
        # recorded one.
        self._thir_reject_reason: str | None = None
        self._thir_reject_detail: str | None = None
        self._thir_reject_detail_loc: 'SourceLocation | None' = None
        self._thir_reject_loc: 'SourceLocation | None' = None
        self._thir_reject_message: str | None = None
        # First-reject reason per rejected body, keyed by its AST
        # callable, so `--dump-thir` can name why a lowering raised.
        self._thir_reject_by_node: IdentityMap = IdentityMap()
        # A survey (`collect_thir(tolerate_reject=True)`) defers the rejects of
        # the module's units as it lowers them, so each one gets its attempt
        # and its own reason before the first of them is raised.
        self._thir_survey: bool = False
        self._thir_deferred_rejects: list = []
        # Arg-table reach tally (thir/lower/arg_table.py): (family, cell) ->
        # count of arguments that cell DECIDED. The stdlib gate asserts every
        # registered family is reached; the cell keys are the coverage
        # measurement over the table.
        self._thir_arg_reached: dict[tuple[str, str], int] = {}
        self.shadowed_builtins: dict[str, set[tuple[str, int | None]]] = {}
        self.diagnostics: list[Diagnostic] = []
        self._map_warnings: set[tuple[str, str]] = set()
        self._source_input: tuple[str, str] | None = None
        # Build-cache manifest entries for every consumed source file,
        # captured at read time (keyed by absolute path). One table shared
        # with the macro registry so module and macro reads land in the
        # same place with one idempotency rule (earliest capture wins).
        self.input_file_entries: dict[str, dict] = {}
        search_dirs = []
        if self.resolver is not None:
            search_dirs = [self.resolver.base_dir] + self.resolver.extra_dirs
        self._macro_registry = MacroRegistry(
            search_dirs=search_dirs, input_entries=self.input_file_entries)
        # Decorator arg schemas derived from @builtin_decorator stubs,
        # accumulated across parsed modules and passed to subsequent parsers.
        self._decorator_schemas: dict = {}
        # REPL mode: allow @error_return calls at top level (unwrap with panic)
        self.allow_top_level_error_unwrap: bool = False
        # Records whose builtin self-refs have already been resolved (perf
        # cache). Keyed by record identity: _exports_to_module_info passes
        # exports.records by reference, so the same RecordInfo appears in
        # multiple ModuleInfo.records dicts.
        self._resolved_self_ref_records: IdentitySet = IdentitySet()
        # A program's answers to the owning-slot copy obligations it reached;
        # the obligations themselves belong to the declaring bodies.
        self.own_copy_verdicts: OwnCopyVerdicts = OwnCopyVerdicts()
        # Per-compilation state read via `tpyc/compilation_context.py`.
        # `return_exception_names` is pre-seeded so callers that ask before
        # user code registers (e.g. `_funcs.py` referencing `StopIteration`
        # before `_exceptions.py` is analyzed) still see the builtin set.
        # `dynamic_type_defs` only holds qnames not in the static
        # `_type_defs`; payload mutations to static entries are tracked
        # separately at module level in `_dynamic_attached_qnames`.
        self.namespace_map: dict[str, str] = {}
        # Every C++ namespace a module's own is or lies in.
        self.cpp_namespaces: set[str] = set()
        self.include_path_map: dict[str, str] = {}
        self.return_exception_names: set[str] = set(BUILTIN_RETURN_EXCEPTIONS)
        self.protocol_modules: dict[str, str] = {}
        # How the module being lowered or printed spells its types; installed
        # only by `compilation_context.rendering`, empty between passes.
        self.render_env: RenderEnv = RenderEnv.EMPTY
        # Canonical name per union body (defining-module perspective).
        # Populated by sema's alias registration; consumed by
        # `UnionType.__str__` so diagnostics show the user-spelled name
        # (`Shape`) instead of the expanded form (`Circle | Rect`).
        # Separate from the render env's union aliases, which are per
        # module (local import aliases override the canonical name).
        self.union_display_names: dict[tuple[TpyType, ...], str] = {}
        self.union_wrapper_index: dict[tuple[TpyType, ...], RecursiveUnionInfo] = {}
        # Non-generic recursive alias anchors by (defining module, name).
        self.wrapper_of_key: dict[tuple[str, str], RecursiveUnionInfo] = {}
        # `typesys.cpp_default_init` per record, keyed by the instantiation's
        # type args (`()` for a record's own definition).
        self.default_ctor_facts: IdentityMap = IdentityMap()
        # `typesys.storage_move` per generic record at concrete type args,
        # and `sema.init_effects`' answers per record and type args.
        self.storage_move_facts: IdentityMap = IdentityMap()
        self.init_inert_facts: IdentityMap = IdentityMap()
        # The module whose bodies are being lowered: lowering records its
        # placeholder runs and open slot moves there.
        self.lowering_module: 'LoweredModule | None' = None
        # Each def's module and its name there (owners dot-separated). A
        # def's own name does not tell it from a namesake under another
        # owner, and its owners are known only where a walk meets it, so the
        # spelling is recorded there: at its `body_yields` publish, which
        # every def passes exactly once.
        self.def_names: IdentityMap = IdentityMap()
        # Each nested def's FunctionInfo -> its def: the function is built
        # where the def is analyzed, and leaves its `body` unset, so this is
        # how its facts are spelled as the def's.
        self.nested_def_of: IdentityMap = IdentityMap()
        self.dynamic_type_defs: dict[str, _TypeDef] = {}
        self.dynamic_created_qnames: set[str] = set()

    @classmethod
    def from_source(
        cls,
        source: str,
        module_name: str = "main",
        default_int: str = "int32",
        lib_dirs: list[Path] | None = None,
        frontend_registry: 'FrontendRegistry | None' = None,
    ) -> "Compiler":
        """Create a compiler for a single module from source code (e.g., stdin)."""
        compiler = cls.__new__(cls)
        compiler.entry_point = Path("<stdin>")
        if lib_dirs:
            compiler.resolver = ModuleResolver(
                Path.cwd(), extra_dirs=lib_dirs,
                extra_extensions=tuple(sorted(
                    frontend_registry.all_extensions()
                    if frontend_registry is not None else ()
                )),
            )
        else:
            compiler.resolver = None
        compiler.default_int_type = parse_default_int_type(default_int)
        compiler.frontend_registry = frontend_registry
        compiler._init_shared()
        compiler._source_input = (source, module_name)
        return compiler

    def _plugin_extensions(self) -> frozenset[str]:
        if self.frontend_registry is None:
            return frozenset()
        return self.frontend_registry.all_extensions()

    def _plugin_search_dirs(self) -> tuple[Path, ...]:
        if self.resolver is None:
            return ()
        return (self.resolver.base_dir, *self.resolver.extra_dirs)

    def _module_name_for(self, path: Path) -> str:
        """The canonical module name for `path`: a claiming plugin's
        `module_name` if it provides one, else the path-based default. Used
        to name the entry point (imported modules take their name from the
        import statement / resolver)."""
        if self.frontend_registry is not None:
            plugin = self.frontend_registry.for_path(path)
            if plugin is not None:
                name = plugin.module_name(self._plugin_search_dirs(), path)
                if name is not None:
                    return name
        return ModuleResolver.get_module_name(path, self._plugin_extensions())

    def _resolve_via_plugin(self, dotted_name: str) -> ResolvedModule | None:
        """Resolve a dotted import name through any plugin that owns it
        (`resolve_module`), bypassing the path-based resolver. The plugin
        owns the whole name, so it maps directly to one file."""
        if self.frontend_registry is None:
            return None
        for plugin in self.frontend_registry.plugins:
            p = plugin.resolve_module(self._plugin_search_dirs(), dotted_name)
            if p is not None:
                return ResolvedModule(path=p, canonical_name=dotted_name,
                                      package_name=None, plugin=plugin.name)
        return None

    def _resolve(self, dotted_name: str) -> ResolvedModule | None:
        """The layer's resolution of `dotted_name` (`_resolutions`): a plugin
        that resolves the name owns it, without the path resolver being
        asked; otherwise the path resolver's file, owned by the plugin that
        claims it, if any."""
        if dotted_name in self._resolutions:
            return self._resolutions[dotted_name]
        resolved = self._resolve_via_plugin(dotted_name)
        if resolved is None and self.resolver is not None:
            resolved = self.resolver.resolve(dotted_name)
            if resolved is not None and self.frontend_registry is not None:
                plugin = self.frontend_registry.for_path(resolved.path)
                if plugin is not None:
                    resolved.plugin = plugin.name
        self._resolutions[dotted_name] = resolved
        return resolved

    @property
    def macro_registry(self) -> MacroRegistry:
        """Read access for build orchestration (e.g. the build cache records
        loaded macro files and probe outcomes as manifest inputs)."""
        return self._macro_registry

    def compile(self) -> list[CompiledModule]:
        """Compile entry point and all imported modules.

        Returns:
            List of CompiledModule in dependency order (dependencies first).

        Raises:
            CompileError: If circular imports detected or module not found.
            ParseError: If parsing fails.
            SemanticError: If semantic analysis fails.
        """
        self.prepare()
        return self.finish()

    def prepare(self, root_groups: Iterable[Iterable[str]] = ()) -> None:
        """Analyze the implicit stdlib as the first layer, then the closure
        of each group of root modules as one more layer, in order: a later
        layer holds only the modules no earlier one reached. The program
        itself is left to `finish`.

        A program's diagnostics and C++ do not depend on how its modules are
        split into import-ordered layers, so a prepared compiler can be
        copied and each copy finished with a different entry point. The
        exception is macro-module state: its load order holds within one
        layer, so state a module in a later layer writes, even inside the
        reader's import closure, may be unordered across layers
        (docs/MACRO_DESIGN.md "Macro-module state")."""
        with activate_compiler(self):
            # Per-compilation maps and the module-level globals start empty:
            # a template's analysis must not see a previous compilation's.
            self.namespace_map = {}
            self.cpp_namespaces = set()
            self.include_path_map = {}
            self.render_env = RenderEnv.EMPTY
            self.program_emission = None
            self.default_ctor_facts = IdentityMap()
            self.storage_move_facts = IdentityMap()
            self.init_inert_facts = IdentityMap()
            self.lowering_module = None
            self.union_display_names = {}
            self.union_wrapper_index = {}
            self.wrapper_of_key = {}
            # The current import component's alias-body Send / Sync
            # assertions, asked once its records are solved.
            self.deferred_alias_markers = []
            self.protocol_modules = {}
            self.return_exception_names = set(BUILTIN_RETURN_EXCEPTIONS)
            clear_all_compilation_state()
            # @builtin_decorator schemas come from the implicit stdlib, so its
            # layer is parsed ahead of anything that may use them.
            # Each group is read as the outer iterator yields it: a group
            # may share its input with the next (`itertools.groupby`).
            for roots in itertools.chain([self._IMPLICIT_STDLIB], root_groups):
                done = set(self.compile_order)
                self._resolutions = {}
                self._discover_roots(list(roots))
                self._plan_layer(done)
                self._analyze_layer([n for n in self.compile_order if n not in done])

    def finish(self, entry: Path | None = None, *, reuse: bool = False,
               on_discovered: Callable[[list[str]], None] | None = None,
               ) -> list[CompiledModule]:
        """Discover the program from its entry point, analyze every module
        `prepare` did not as the last layer, and run the program-level
        passes.

        `entry` re-points a prepared compiler at another program. `reuse`
        says the prepared layers were analyzed for a different entry
        directory: `LayerReuseRefused` is raised, before anything of the
        program is analyzed, when a module name or macro probe the prepared
        layers resolved would resolve differently from this program's
        directory, or when the program changes one of their C++ namespaces.
        `on_discovered` sees the program's new modules before they are
        analyzed.
        """
        with activate_compiler(self):
            # A finished program's emission is not this one's.
            self.program_emission = None
            done = set(self.compile_order)
            assert self.resolver is not None or not reuse
            prepared_base = self.resolver.base_dir if self.resolver else None
            if entry is not None:
                self._retarget(entry)
            self._resolutions = {}
            if reuse:
                self._check_layer_reuse(done, prepared_base)
            prepared_ns = {n: self.namespace_map.get(n) for n in done}
            # The program's own modules run from its entry point.
            self.import_run.leave(self._walkable)
            self._discover_program()
            self._discover_implicit_stdlib()
            if on_discovered is not None:
                on_discovered([n for n in self.modules if n not in done])
            self._plan_layer(done)
            if reuse:
                changed = sorted(n for n in done
                                 if self.namespace_map.get(n) != prepared_ns[n])
                if changed:
                    raise LayerReuseRefused(
                        f"the program changes the C++ namespace of {', '.join(changed)}")
            self._start_import_order()
            self._analyze_layer([n for n in self.compile_order if n not in done],
                                last=True)
            self._check_submodule_clashes()
            self._finalize_workspace()
            return [self.modules[name] for name in self.compile_order]

    def _warn_import_order(self) -> None:
        """Hand each import-time read CPython fails (`ImportOrder.drain`)
        to its module's analyzer."""
        if self.import_order is None:
            return
        for module, loc, message in self.import_order.drain():
            analyzer = self.modules[module].analyzer
            if analyzer is not None:
                insert_in_source_order(
                    analyzer.diagnostics,
                    Diagnostic(DiagnosticLevel.WARNING, message, loc))

    def _start_import_order(self) -> None:
        """Set up the run of the program's imports in CPython's order
        (`ImportOrder`), which collects the import-time reads and runs at
        its first `drain`. Library and plugin modules are complete when a
        program module reads them, so the run does not enter them."""
        entry = next((name for name, compiled in self.modules.items()
                      if compiled.is_entry_point), None)
        if entry is None:
            self.import_order = None
            return
        self.import_order = ImportOrder(
            self.modules, entry, self._walkable, self._import_identity,
            self.resolver.base_dir if self.resolver else None,
            {member: frozenset(cycle)
             for member, cycle in self._import_cycles().items()})

    @staticmethod
    def _written_events(ast: TpyModule, index: int, stmt: RunStatement) -> list[RunBinding]:
        """What statement `stmt` of `ast` does to its names, as written: sema
        has rewritten a module of an earlier layer."""
        if ast.bindings_written is not None:
            return ast.bindings_written.statement_events(stmt)
        return statement_events(index, stmt)

    def _walkable(self, name: str) -> bool:
        """Whether CPython runs module `name` from its TPy source: no library
        nor plugin module."""
        compiled = self.modules.get(name)
        if compiled is None or not compiled.path.is_absolute():
            return compiled is not None and compiled.is_entry_point
        if self._plugin_owned(name):
            return False
        return not compiled.path.resolve().is_relative_to(_stdlib_root())

    def _retarget(self, entry: Path) -> None:
        """Point module and macro resolution at `entry`'s directory."""
        self.entry_point = entry.resolve()
        assert self.resolver is not None and self._source_input is None
        self.resolver.base_dir = self.entry_point.parent
        self._macro_registry.set_search_dirs(
            [self.resolver.base_dir] + self.resolver.extra_dirs)

    def _check_layer_reuse(self, done: set[str], prepared_base: Path) -> None:
        """Raise `LayerReuseRefused` when the entry point is named like a
        prepared module, or when a resolution the prepared layers made from
        `prepared_base` -- a module name, hit or miss, or a macro probe miss
        -- comes out differently from the entry point's directory."""
        assert self.resolver is not None
        entry_name = self._module_name_for(self.entry_point)
        if entry_name in done:
            raise LayerReuseRefused(f"the entry point is named like the prepared '{entry_name}'")
        resolutions = dict(self.resolver.resolution_log)
        for name in done:
            # A plugin's module name is the plugin's to resolve, which the
            # path resolver does not reproduce
            # (BUGS.md#layer-reuse-ignores-plugin-resolution).
            if not self._plugin_owned(name):
                resolutions.setdefault(name, str(self.modules[name].path))
        drift = resolution_drift(self.resolver, resolutions,
                                 list(self._macro_registry.probe_missing),
                                 recorded_base=prepared_base)
        if drift is not None:
            raise LayerReuseRefused(drift)

    @deep_imports()
    def _discover_program(self) -> None:
        """Discover the entry module and every module it imports."""
        if self._source_input is None:
            # The entry point uses a simple name (not dotted): it is the root.
            entry_name = self._module_name_for(self.entry_point)
            self._discover_modules(entry_name, self.entry_point, [], is_entry_point=True)
            return
        source, entry_name = self._source_input
        parser = Parser(decorator_schemas=self._decorator_schemas)
        ast = parser.parse(source, module_name=entry_name, is_entry_point=True)
        self._decorator_schemas.update(parser._decorator_schemas)
        self.modules[entry_name] = CompiledModule(
            name=entry_name,
            path=Path("<stdin>"),
            ast=ast,
            exports=ModuleExports(),
            is_entry_point=True,
        )
        if self.resolver:
            self._discover_imports(entry_name, ast, [entry_name])
        else:
            space = self.import_run.start(entry_name)
            for stmt in space.statements:
                self.import_run.step(space, stmt)
        self._finish_discovery(self.modules[entry_name], [entry_name])

    def _plan_layer(self, done: set[str]) -> None:
        """Order the modules discovered so far after the `done` layers, and
        rebuild the namespace and include maps over all of them."""
        self._expand_loads()
        self._check_late_packages()
        self._compute_compile_order(done)
        self._propagate_package_directives()
        self._apply_native_namespace_prefix()
        ns_map = self._build_namespace_map()
        self.namespace_map = ns_map
        self.cpp_namespaces = set().union(*map(self._opened_namespaces, ns_map))
        self.include_path_map = self._build_include_path_map(ns_map)

    def _analyze_layer(self, names: list[str], last: bool = False) -> None:
        """Workspace sema over one layer, `names` in compile order: every
        earlier layer is fully analyzed. Each import component in turn
        pre-populates its members' `compiled.exports` with skeleton
        RecordInfo / FunctionInfo / ProtocolInfo / enum NominalType (so
        peers' `bind_imports` find a stable Python object for each
        cross-module imported name, cycle members included), finalizes its
        declarations, closes and analyzes its bodies -- each component is
        its own layer. The `last` layer, `finish`'s, judges every module's
        definitions for good, also when it has no module left to analyze."""
        layer = set(names)
        # An import cycle's parameter defaults are resolved when it closes:
        # they may name a later peer's enum or constant.
        cycles = self._import_cycles()
        front = [c for c in self.compile_components
                 if c[0] in layer and c[0] in self._front_modules]
        # A component closes -- its eager macros run -- only once every
        # component it imports is fully analyzed, bodies included, so its
        # bodies are analyzed right after it closes. The implicit-stdlib front is the exception: each front
        # component declares and closes in order (a later one binds an
        # earlier one's inferred and emitted exports), then the builtins are
        # re-indexed over every front module, then the front's bodies run.
        reindexed = False
        try:
            for component in self.compile_components:
                if component[0] not in layer:
                    continue
                for name in component:
                    self._pre_populate_decl_exports(self.modules[name])
                members = [self.modules[name] for name in component]
                # Every alias declaration of the component is in its module's
                # attribute table before re-exports are copied, so a peer
                # re-exporting it inside an import cycle binds it too.
                publish_aliases(self, members)
                # Second pre-pop pass: install re-export bindings so cycle
                # peers' bind_imports finds names re-exported from other
                # peers (whose own bind_imports may not have run yet).
                for name in component:
                    self._check_one_definition(self.modules[name], imports_judged=False)
                self._complete_chains(members)
                self._pre_populate_reexport_bindings(component)
                in_cycle = component[0] in cycles
                # Every alias of the component is resolved before any member
                # resolves its other positions.
                self.deferred_alias_markers = []
                if not in_cycle:
                    self._populate_submodule_registry(members[0])
                try:
                    resolve_component_aliases(self, members)
                except AliasStepError as e:
                    raise CompileError(e.message, e.compiled.name,
                                       e.compiled.path, lineno=e.lineno) from None
                for name in component:
                    compiled = self.modules[name]
                    self._resolve_types_for_module(compiled)
                    cycle = cycles.get(name)
                    self.facts.cycle_peers = (frozenset(cycle) - {name}
                                              if cycle is not None else frozenset())
                    try:
                        self._finalize_declarations(compiled,
                                                    resolve_defaults=cycle is None)
                    finally:
                        self.facts.cycle_peers = frozenset()
                # Every member's records are solved: the alias bodies'
                # Send / Sync assertions are asked now.
                checks, self.deferred_alias_markers = self.deferred_alias_markers, []
                try:
                    check_deferred_markers(checks)
                except AliasStepError as e:
                    raise CompileError(e.message, e.compiled.name,
                                       e.compiled.path, lineno=e.lineno) from None
                if in_cycle:
                    self._settle_cycle_alias_optionals(component)
                if component[0] in self._front_modules:
                    self._close_and_check(component)
                    if component is front[-1]:
                        self._reindex_builtins_post_finalize()
                        reindexed = True
                        for front_component in front:
                            self._analyze_closed(front_component)
                    continue
                if not reindexed:
                    self._reindex_builtins_post_finalize()
                    reindexed = True
                self._close_and_check(component)
                self._analyze_closed(component)
        except BaseException:
            # The warnings before a failure stand.
            self._warn_import_order()
            raise
        # Every import-time read is a declaration's, so all are known here.
        self._warn_import_order()
        # After the run of the imports, which needs every module's surface
        # (the closes interleave with bodies, so a body's error comes
        # first): a star import rebinds what CPython's star copies at that
        # statement. An earlier layer's module is checked too, as this
        # run is the first to walk it from the entry point.
        for name in self.compile_order:
            self._check_import_rebinds(self.modules[name])
            # A prepared layer has no run of the imports yet: its modules
            # are judged again by the last layer, after the run if any.
            self._check_one_definition(self.modules[name], imports_judged=last)

    def _close_and_check(self, component: list[str]) -> None:
        """Close one import component and run the checks that need what
        its expansion emitted."""
        # (package, the names its functions write as the import run saw them)
        taken = [(space, set(self.import_run.written_later(space))) for name in component
                 if (space := self.import_run.space(name)).submodule_imports]
        self._close_component(component)
        for space, written in taken:
            asked, space.submodule_imports = space.submodule_imports, []
            for reader, lineno, name, origin, listed in asked:
                # A macro made a function write a name an import took before.
                if name in space.written_later - written:
                    self._settle_import(reader, lineno, space.name, name, origin, listed)
        # Phantom-name check after the close, so a cycle peer's
        # module_attributes holds what expansion emitted.
        for name in component:
            self._check_module_all_completeness(self.modules[name])
        # After the close, so the records expansion emitted are checked too,
        # and before any body.
        self._check_component_completeness(component)

    def _analyze_closed(self, component: list[str]) -> None:
        """Analyze a closed component's bodies and publish its exports."""
        # Every default of the component is judged: a body reads the
        # published judgments only (`judged_now`).
        self.default_pulls = IdentityMap()
        members = [self.modules[name] for name in component]
        analyze_component_bodies(
            [(compiled.analyzer, compiled.ast) for compiled in members],
            lambda i: self._errors_attributed_to(members[i]))
        for compiled in members:
            self._add_reached_exports(compiled)
            if compiled.ast.resolver is not None and compiled.ast.run_statements:
                compiled.ast.resolver.chain.reached = partial(
                    reached_bindings, compiled.ast)

    def own_alias_decl(self, module: str, name: str) -> 'TypeAliasInfo | None':
        """The alias module `module` itself declares as `name`, whatever
        its cell binds now (an import of the same name it shadows is
        another declaration, never written through)."""
        compiled = self.compiled_module(module)
        return compiled.exports.type_aliases.get(name) if compiled else None

    def bind_star_alias(self, table: 'dict[str, BindingCell]', local_name: str,
                        decl: TypeAliasInfo, definer: str, canonical: str) -> bool:
        """Bind `local_name` in `table` to the alias a star import brings,
        recorded as coming from `definer`. A binding the module holds
        otherwise -- its own definition, another import, the same
        declaration from another module -- stays (CPython's final binding
        for a later one; an earlier one is the import-rebind check's).
        False when it stays."""
        held = table.get(local_name)
        if held is not None and not (cell_alias_decl(held) is decl
                                     and held.binding.defining_module == definer):
            # The declarer's own star import supplies the declaration a
            # relay's star bound to a refusal: it takes the name.
            upgrade = (cell_alias_decl(held) is decl
                       and self.star_refused_alias_cell(held, local_name)
                       and self.own_alias_decl(definer, canonical) is decl)
            if not upgrade:
                return False
        install_binding(table, local_name, SymbolKind.TYPE_ALIAS, decl,
                        defining_module=definer, canonical_name=canonical)
        return True

    def star_refused_alias(self, module: str, name: str) -> 'TypeAliasInfo | None':
        """The generic recursive alias `module`'s binding of `name` holds
        through a module that does not declare it (a star import of a
        relay binds it so), whose every use is refused
        (BUGS.md#alias-reexport-not-found); None otherwise."""
        compiled = self.compiled_module(module)
        cell = compiled.module_attributes.get(name) if compiled is not None else None
        return self.star_refused_alias_cell(cell, name)

    def star_refused_alias_cell(self, cell: 'BindingCell | None', name: str
                                ) -> 'TypeAliasInfo | None':
        """`star_refused_alias` of one attribute cell."""
        decl = cell_alias_decl(cell)
        if decl is None or not (decl.is_recursive and decl.type_params):
            return None
        via = cell.binding.defining_module
        if via is None or self.own_alias_decl(via, cell.binding.canonical_name or name) is decl:
            return None
        return decl

    def compiled_module(self, name: str) -> 'CompiledModule | None':
        """This compilation's module sema names `name` (`__main__` is the
        entry point)."""
        if name != "__main__":
            return self.modules.get(name)
        if self._entry_compiled is None:
            self._entry_compiled = next(
                (m for m in self.modules.values() if m.is_entry_point), None)
        return self._entry_compiled

    def _settle_cycle_alias_optionals(self, cycle: list[str]) -> None:
        """Every member of an import cycle is finalized: each alias's
        recursion through classes is decided. A member that read a later
        peer's alias as `A | None` before that peer registered its classes
        holds the flattened union (`alias_none_of` names A); where A is
        recursive it becomes what an importer reading the settled alias
        writes, the optional of A's union. Only a union that spelled A
        carries the mark; a union written member by member keeps its form."""
        for member in cycle:
            compiled = self.modules[member]
            analyzer = compiled.analyzer
            if analyzer is None:
                continue
            settle_alias_optionals(analyzer, compiled.ast,
                                   "__main__" if compiled.is_entry_point else compiled.name)
        # Peers' views of a member's globals were copied at their own
        # finalize; refresh them from the settled exports.
        for member in cycle:
            compiled = self.modules[member]
            info = self._exports_to_module_info(member, compiled.exports, compiled)
            for peer in cycle:
                peer_analyzer = self.modules[peer].analyzer
                if peer_analyzer is not None:
                    peer_analyzer.registry.register_module(info)

    def single_method_body(self, owning_type_qname: str | None, name: str):
        """The one source body registered under (owning type, name), or None
        when there is none or several: an accessor pair, the clones of an
        `@auto_readonly` def and every overload or dispatch group register
        more than one."""
        bodies = self.method_bodies.get((owning_type_qname, name)) if owning_type_qname else None
        return bodies[0] if bodies and all(b is bodies[0] for b in bodies) else None

    def callable_body(self, owning_type_qname: str | None, name: str,
                      accessor: str | None) -> TpyFunction | None:
        """The source body defining ONE callable of (owning type, name) in
        the role `accessor` names -- "fget" / "fset" for a property's getter
        / setter, None for a method: the only body of that role, or the const
        clone of an `@auto_readonly` pair (`TpyFunction.clone_of`) whose clones
        bind one signature. None for no body or several: an overload or
        dispatch group, a pair whose clones' signatures differ, and a method
        and a property sharing the name (the C++ member call cannot tell them
        apart)."""
        bodies = self.method_bodies.get((owning_type_qname, name)) if owning_type_qname else None
        if not bodies:
            return None
        accessors = [accessor_role(b) is not None for b in bodies]
        if any(accessors) and not all(accessors):
            return None
        role = [b for b in bodies if accessor_role(b) == accessor]
        if len(role) == 1:
            return role[0] if role[0].auto_readonly_polarity is None else None
        if len(role) != 2:
            return None
        mutable, const = sorted(role, key=lambda b: b.clone_of is None)
        # A clone whose parameters carry the receiver's access binds a second
        # signature: two callables, not one. Its result's access is each
        # call's receiver's, so the pair's results differ only by that.
        return (const if mutable.clone_of is const and mutable.params == const.params
                and unwrap_ref_type(receiver_neutral_return(
                    mutable.return_type, declares_whole_result_following(mutable)))
                == unwrap_ref_type(receiver_neutral_return(
                    const.return_type, declares_whole_result_following(const))) else None)

    def _finalize_workspace(self) -> None:
        """The post-body workspace passes, run once by `finish` after the
        last analysis layer, for every program (a file, or `from_source`:
        `tpyc -c`, piped stdin, the REPL).

        The order is the content. The owning-slot discharge runs for every
        module before any module collapses its diagnostics, because a
        non-copyable instantiation anywhere promotes a warning recorded in
        one of its dependencies -- so no module may finish its diagnostics
        until every module's instantiations have been seen. Borrow-check
        resolution follows because it reads mutation facts that are final
        only once every module's propagation has run.
        """
        resolve_disjoint_checks(
            self.pending_disjoint_checks,
            [self.modules[n].analyzer.registry for n in self.compile_order
             if self.modules[n].analyzer is not None])
        # One seen-set across the whole workspace, so a generic imported by
        # N modules is walked once rather than N times; one verdict table,
        # since the module that composes a verdict is not the one that gave it.
        own_copy_seen: set = set()
        for records in (True, False):
            for module_name in self.compile_order:
                analyzer = self.modules[module_name].analyzer
                if analyzer is not None:
                    analyzer.discharge_own_copy_verdicts(
                        own_copy_seen, self.own_copy_verdicts,
                        records=records)
        for module_name in self.compile_order:
            compiled = self.modules[module_name]
            analyzer = compiled.analyzer
            if analyzer is not None:
                # The deferred borrow, copy and match-subject checks raise
                # here, after every component's mutation-fact propagation.
                with self._errors_attributed_to(compiled):
                    analyzer.finalize_borrow_checks(compiled.ast)

        self._validate_ext_module_exports()
        self._decide_init_work()
        note_seal("workspace")

    def init_import_scope(self, name: str) -> tuple[set[str], frozenset[str]]:
        """The user modules module `name` imports and its import closure:
        the edges its codegen follows (`CodeGenContext.user_module_imports`
        and `all_user_modules`), its init targets included."""
        closure = self.module_import_closure(name)
        imported = {m for m in self.modules[name].ast.user_module_imports
                    if m in closure}
        return imported, closure

    @provides(ModuleInfo.has_runtime_init, ModuleInfo.init_calls)
    def _decide_init_work(self) -> None:
        """Decide `ModuleInfo.has_runtime_init` and `init_calls` for every
        module: its init does work when one of its own top-level statements
        runs code (a native module's never do: it is declaration-only) or
        when one of the modules its imports run does. The least fixpoint,
        so a module in an import cycle does no work until a member is
        proven to."""
        # Input seal: every module's bodies and Phase 2 are done.
        assert all(c.analyzer.ctx.completed_phase == PHASE_PHASE2_FIXPOINT
                   for c in self.modules.values() if c.analyzer is not None)
        callers: dict[str, list[str]] = {}
        working: list[str] = []
        scopes: dict[str, tuple[frozenset[str], IdentityMap]] = {}
        for name, compiled in self.modules.items():
            info = self._shared_modules.get(name)
            if info is None:
                continue
            _imported, closure = self.init_import_scope(name)
            loads = self._statement_loads(compiled.ast)
            scopes[name] = (closure, loads)
            for stmt in info.top_level_imports:
                for target in loads.get(stmt, ()):
                    if target != name and target in closure:
                        callers.setdefault(target, []).append(name)
            if not info.is_native_module and not all(
                    runs_no_init_code(s) for s in compiled.ast.top_level_stmts):
                working.append(name)
        does_work: set[str] = set()
        while working:
            name = working.pop()
            if name in does_work:
                continue
            does_work.add(name)
            working.extend(callers.get(name, ()))
        def target_does_work(target: str) -> bool:
            if target not in self._shared_modules:
                return True
            # Treating an undecided module as doing no work would drop a
            # needed init.
            if target not in scopes:
                raise AssertionError(
                    f"init work of module '{target}' read before it was decided")
            return target in does_work

        for name, (closure, loads) in scopes.items():
            info = self._shared_modules[name]
            ModuleInfo.has_runtime_init.publish(info, name in does_work)
            ModuleInfo.init_calls.publish(info, import_init_targets(
                info.top_level_imports, loads, does_work=target_does_work,
                module_name=name, all_user_modules=closure))

    # Stdlib modules that are always compiled (even without explicit import).
    # These provide protocol definitions used by builtins (e.g. Sized for len()).
    _IMPLICIT_STDLIB = ["typing", "tpy", "builtins"]
    # What every `async def` imports without a statement
    # (`_finish_discovery`).
    _COROUTINE_RUNTIME = "tpy.coro"

    def _implicit_stdlib_set(self) -> set[str]:
        """Return the set of implicit stdlib modules including submodules."""
        return self._expand_implicit_prefixes(self.modules)

    @classmethod
    def _expand_implicit_prefixes(cls, names: Iterable[str]) -> set[str]:
        prefixes = tuple(f"{m}." for m in cls._IMPLICIT_STDLIB)
        return {m for m in names
                if m in cls._IMPLICIT_STDLIB or m.startswith(prefixes)}

    def module_info(self, name: str) -> 'ModuleInfo | None':
        """The registered ModuleInfo of module `name` (the table every
        analyzer's `TypeRegistry.modules` aliases)."""
        return self._shared_modules.get(name)

    def is_user_module(self, compiled: CompiledModule) -> bool:
        """True if the module is user code (lives under the entry point directory)."""
        # The entry point is always user code, even with a synthetic path (e.g.
        # `<stdin>` from Compiler.from_source, which isn't under base_dir).
        if compiled.is_entry_point:
            return True
        if not self.resolver:
            return True
        try:
            compiled.path.relative_to(self.resolver.base_dir)
            return True
        except ValueError:
            return False

    def _make_codegen(self, compiled: CompiledModule,
                      options: "CodeGenOptions | None") -> "CodeGenerator":
        """Build a CodeGenerator for one module. Every module -- user code,
        lib/tpy and the stdlib alike -- emits its bodies through THIR. Shared
        by the build path (generate_code) and the string path
        (generate_code_to_strings, i.e. --dump-code / -vv) so the two never
        diverge."""
        return CodeGenerator(compiled.analyzer, options)

    def _run_codegen(self, codegen: "CodeGenerator", compiled: CompiledModule,
                     mod_name: str) -> tuple[str, str]:
        """Emit one module: lower it on `codegen` (`_lower_module`), then
        print it on a fresh generator, left on `codegen.printer`."""
        lowered = self._lower_module(codegen, compiled, mod_name, glue=False)
        sources, codegen.printer = self._print_module_sources(
            compiled, AnalyzedModule(lowered), codegen.options, glue=False)
        return sources.hpp, sources.cpp

    def _lower_module(self, codegen: "CodeGenerator", compiled: CompiledModule,
                      mod_name: str, *, glue: bool = True) -> 'LoweredModule':
        """Lower one module (`CodeGenerator.lower_module`). A codegen error
        (a THIR reject included) or a semantic error raised while lowering
        or printing names the file of the module: codegen itself only knows
        module names, and a reject inside an imported library would
        otherwise be reported against whatever file the caller formats
        diagnostics with (the entry point). The entry point is left
        unstamped for exactly that reason -- the caller already names it,
        and the spelling is the caller's to choose.

        The module sees only its import closure: every other module the
        program compiles stays out of what codegen consults."""
        imported, visible = self.init_import_scope(mod_name)
        with self._errors_attributed_to(compiled):
            block = compiled.analyzer.ctx.first_block
            if block is not None:
                raise CodeGenError(
                    f"call macro '{block.macro}' expands to statements, which "
                    f"C++ code generation does not support yet", block.loc)
            return codegen.lower_module(
                compiled.ast, mod_name,
                is_entry_point=compiled.is_entry_point,
                actual_user_modules=set(visible),
                user_module_imports=imported,
                implicit_stdlib_modules=self._expand_implicit_prefixes(visible),
                inl_modules=self._inl_modules_for(mod_name),
                emits_inl=self._module_emits_inl(mod_name),
                # Without them a cycle member's sources lack the peer
                # includes its bodies need.
                module_cycles=self._cycle_peers, glue=glue)

    def _module_emits_inl(self, mod_name: str) -> bool:
        """Whether `mod_name` emits `<mod>_inl.hpp`. Decided from the AST
        (any generator function or method, or a generator expression in a
        body that may be emitted in a header, whose frame is a generator sema
        builds later) rather than from what codegen
        emitted, so a dependent generated first -- a cycle peer -- sees the
        same answer. Explicitly generic generators define their bodies in
        the header and don't count; one templated only by a protocol-typed
        param or by its captures does (sema decides that), so its module gets
        a file with no bodies."""
        cached = self._emits_inl_cache.get(mod_name)
        if cached is not None:
            return cached
        verdict = self._compute_module_emits_inl(mod_name)
        self._emits_inl_cache[mod_name] = verdict
        return verdict

    def _compute_module_emits_inl(self, mod_name: str) -> bool:
        compiled = self.modules.get(mod_name)
        if compiled is None:
            return False
        module = compiled.ast
        assert compiled.analyzer is not None, mod_name
        if compiled.analyzer.ctx.header_genexpr:
            return True
        # A genexpr's function joins the list during sema, so it answers
        # through the published flag or the verdict would depend on when it
        # is asked.
        if any(f.is_generator and not f.is_genexpr
               and not f.type_params for f in module.functions):
            return True
        return any(m.is_generator and not m.type_params
                   for record in module.all_records()
                   if not record.type_params
                   for m in record.methods)

    def _inl_modules_for(self, mod_name: str) -> list[str]:
        """The `_inl.hpp` headers `mod_name`'s .cpp includes: its own and
        every one of its import closure's."""
        return sorted(n for n in self.module_import_closure(mod_name)
                      if self._module_emits_inl(n))

    def store_classes_seen_by(self, mod_name: str) -> StoreClasses:
        """The `StoreClasses` `mod_name` can name: its own and those of what
        it imports, transitively. Asked while bodies are analyzed, when
        every module those imports reach has its declarations."""
        seen = self._seen_store_classes.get(mod_name)
        if seen is None:
            seen = self._seen_store_classes[mod_name] = StoreClasses()
            for name in sorted(self._import_walk(
                    mod_name, self._import_closure_cache, lambda _: ())):
                own = self._module_store_classes(name)
                for prop_name, classes in own.setters.items():
                    seen.setters.setdefault(prop_name, []).extend(classes)
                seen.derefs += own.derefs
        return seen

    def _module_store_classes(self, mod_name: str) -> StoreClasses:
        """The `StoreClasses` among the classes `mod_name` declares."""
        own = self._own_store_classes.get(mod_name)
        if own is not None:
            return own
        own = self._own_store_classes[mod_name] = StoreClasses()
        analyzer = self.modules[mod_name].analyzer
        registry = analyzer.registry
        for record in self.modules[mod_name].ast.all_records():
            info = registry.find_record_by_qname(f"{mod_name}.{record.name}")
            if info is None:
                continue
            mro = (info, *registry.iter_ancestor_records(info))
            for prop_name in dict.fromkeys(p for r in mro for p in r.properties):
                prop = analyzer.protocols.lookup_record_property(info, prop_name)
                if prop.setter is not None:
                    own.setters.setdefault(prop_name, []).append(
                        record_owner(info))
            if registry.mro_method_definer(info, "__deref__") is not None:
                own.derefs.append(record_owner(info))
        return own

    def module_import_closure(self, mod_name: str) -> frozenset[str]:
        """Every module `mod_name`'s generated C++ may consult: itself, the
        implicit roots every module sees without importing them, and,
        transitively, each one's imports, what its import statements load
        (`ImportRecord.loads`), reached modules, macro deps and parent
        packages. A function of the module alone, never of what else
        the program compiles, so a module's C++ is the same in every program
        that compiles it."""
        def also(compiled: CompiledModule) -> Iterator[str]:
            for record in compiled.ast.import_records:
                yield from record.loads
            yield from compiled.exports.reached
            if compiled.analyzer is not None:
                yield from compiled.analyzer.ctx.macro_dep_modules
            parts = compiled.name.split(".")
            yield from (".".join(parts[:i]) for i in range(1, len(parts)))
        return self._import_walk(mod_name, self._reach_cache, also)

    def _import_walk(self, mod_name: str, cache: dict[str, frozenset[str]],
                     also: Callable[[CompiledModule], Iterable[str]]
                     ) -> frozenset[str]:
        """`mod_name`, the implicit roots and, transitively, each one's
        imports and what `also` adds to them. `cache` holds the closures
        already walked with the same `also`."""
        seen: set[str] = set()
        stack = [mod_name, *self._IMPLICIT_STDLIB]
        while stack:
            name = stack.pop()
            if name in seen or name not in self.modules:
                continue
            # Modules are asked about dependencies first, so most of the walk
            # is a closure already computed; reusing it keeps the whole
            # program from being re-walked once per module.
            known = cache.get(name)
            if known is not None:
                seen |= known
                continue
            seen.add(name)
            stack.extend(self._import_succ.get(name, ()))
            stack.extend(also(self.modules[name]))
        closure = cache[mod_name] = frozenset(seen)
        return closure

    def _discover_implicit_stdlib(self) -> None:
        """Discover implicit stdlib modules that builtins depend on."""
        self._discover_roots(self._IMPLICIT_STDLIB)

    @deep_imports()
    def _discover_roots(self, names: Iterable[str]) -> None:
        """Discover each of `names` that resolves, with its imports."""
        if not self.resolver:
            return
        for mod_name in names:
            if mod_name in self.modules:
                continue
            resolved = self._resolve(mod_name)
            if resolved is None:
                continue  # not available (e.g. --no-stdlib)
            self._discover_resolved(resolved, [], None)

    def _discover_resolved(self, resolved: ResolvedModule, chain: list[str],
                           lineno: int | None) -> None:
        """Discover the module `resolved` names, after its package
        initializers (a plugin-owned module has none)."""
        if resolved.plugin is None:
            self._discover_package_inits(resolved.canonical_name, chain, lineno)
        self._discover_modules(resolved.canonical_name, resolved.path, chain, lineno,
                               is_package_init=resolved.is_package_init)

    def _finish_discovery(self, compiled: CompiledModule, chain: list[str]) -> None:
        """Stamp `compiled` finished (`_discovery_finish`) once its imports
        are discovered: before that, the coroutine runtime its `async`
        declarations import without a statement."""
        runtime_name = self._COROUTINE_RUNTIME
        functions = list(compiled.ast.functions)
        for record in compiled.ast.all_records():
            functions.extend(record.methods)
        async_functions = [func for func in functions if func.is_async]
        if async_functions and compiled.name != runtime_name:
            lineno = min(
                (func.loc.line for func in async_functions
                 if func.loc is not None and func.loc.line > 0),
                default=0,
            )
            if runtime_name not in self.modules:
                resolved = self._resolve(runtime_name)
                if resolved is None:
                    raise CompileError(
                        "Async functions require the coroutine runtime 'tpy.coro'; "
                        "enable the standard library or add its root to the library paths",
                        compiled.name, compiled.path, lineno=lineno,
                    )
                self._discover_resolved(resolved, chain, lineno)
            # The declaration owns a header dependency, even when unused/inline;
            # no Python binding or runtime import statement is needed.
            compiled.ast.user_module_imports.setdefault(runtime_name, lineno)
        self._discovery_finish[compiled.name] = len(self._discovery_finish)
        space = self.import_run.space(compiled.name)
        assert space is not None
        self.import_run.end(space)

    def _discover_modules(self, module_name: str, path: Path, import_chain: list[str],
                          import_lineno: int | None = None, is_entry_point: bool = False,
                          is_package_init: bool = False) -> None:
        """Recursively discover modules starting from the given module.

        Args:
            module_name: Canonical name of the module (dotted for packages, e.g., "mypackage.submod").
            path: Path to the module file.
            import_chain: Current import chain for cycle detection.
            import_lineno: Line number of the import statement that triggered this discovery.
            is_entry_point: True if this is the entry point module.
            is_package_init: True if this is a package __init__ file.

        Raises:
            CompileError: If module not found.
        """
        # Cyclic imports are tolerated at discovery time -- the module
        # is already on the chain, recursing would loop forever, so
        # just bail. The conservatism gate (which cycle shapes are
        # supported) lives in `_reject_unsupported_cycle`, called
        # from `_compute_compile_order` once we know the SCC structure.
        if module_name in import_chain:
            return

        if module_name in self._macro_only:
            self._enter_macro_module(module_name)
            return
        if module_name in self.modules:
            return

        # Frontend-plugin dispatch: if a registered plugin claims this
        # file's extension, route through the plugin + lowering pass
        # instead of TPy's Python parser. The lowered TpyModule is
        # registered like any other module so downstream discovery,
        # sema, and codegen are unchanged.
        plugin = (self.frontend_registry.for_path(path)
                  if self.frontend_registry is not None else None)
        if plugin is not None:
            self._discover_via_plugin(
                plugin, module_name, path, import_chain,
                is_entry_point=is_entry_point,
                is_package_init=is_package_init,
            )
            return

        # Build-cache input capture, BEFORE the read (capture_input
        # documents the fail-safe rationale).
        capture_input(self.input_file_entries, path)

        # The settings decide the module kind before the TPy parser sees it
        # (macro modules contain Python code that the TPy parser can't handle)
        source = path.read_text()
        try:
            tree, settings = read_source_settings(source)
        except ParseError as e:
            raise CompileError(e.message, module_name, path, lineno=e.lineno)
        if settings.kind == "macro":
            try:
                self._macro_registry.load_module(module_name, path)
            except MacroImportSettingsError as e:
                raise CompileError(e.error.message, e.module_name, e.path,
                                   lineno=e.error.lineno)
            # Discover MACRO_DEPS so they get compiled; every module importing
            # this one loads them too (`_append_loads`). The mark goes first: a
            # `macro_deps` chain back to this module stops here.
            resolved = self._resolutions.get(module_name)
            if resolved is None or resolved.path != path:
                resolved = ResolvedModule(path=path, canonical_name=module_name,
                                          is_package_init=is_package_init)
            self._macro_only[module_name] = resolved
            builtin_names = get_builtin_module_names()
            for dep in self._macro_registry.get_deps(module_name):
                if dep not in self.modules and dep not in self._macro_only:
                    self._process_user_import(dep, None, module_name, path,
                                              builtin_names,
                                              import_chain + [module_name])
            self._enter_macro_module(module_name)
            return

        # Parse the module
        parser = Parser(decorator_schemas=self._decorator_schemas)
        try:
            ast = parser.parse(source, module_name=module_name,
                               is_package_init=is_package_init,
                               is_entry_point=is_entry_point,
                               tree=tree, settings=settings)
        except ParseError as e:
            raise CompileError(e.message, module_name, path, lineno=e.lineno)
        self._decorator_schemas.update(parser._decorator_schemas)

        self.modules[module_name] = CompiledModule(
            name=module_name,
            path=path,
            ast=ast,
            exports=ModuleExports(),
            is_entry_point=is_entry_point,
            is_package_init=is_package_init,
        )

        # Recursively discover imported user modules
        new_chain = import_chain + [module_name]
        self._discover_statements(module_name, path, ast, new_chain,
                                  is_package_init=is_package_init)
        self._finish_discovery(self.modules[module_name], new_chain)

    def _enter_macro_module(self, name: str) -> None:
        """Enter macro module `name` in the run of the imports: the compiler
        has run it, so what it binds is what it holds."""
        if self.import_run.space(name) is None:
            loaded = self._macro_registry.loaded_module(name)
            self.import_run.enter_foreign(name, {
                attribute: value.__name__ if isinstance(value, ModuleType) else None
                for attribute, value in inspect.getmembers(loaded)})

    def _resolve_relative_import(self, record: ImportRecord, module_name: str, path: Path,
                                 lineno: int, is_package_init: bool) -> None:
        """Resolve the module relative import statement `record` names."""
        assert self.resolver is not None and record.from_module is not None
        rel_key = RelativeImportKey.decode(record.from_module)
        resolved_name = self.resolver.resolve_relative(
            module_name, rel_key.level, rel_key.partial or None, is_package_init)
        if resolved_name is None:
            raise CompileError(
                "Relative import beyond top-level package",
                module_name, path, lineno=lineno
            )
        record.from_module = resolved_name
        record.written_from = "." * rel_key.level + (rel_key.partial or "")

    def _discover_via_plugin(
        self,
        plugin: 'FrontendPlugin',
        module_name: str,
        path: Path,
        import_chain: list[str],
        *,
        is_entry_point: bool,
        is_package_init: bool,
    ) -> None:
        """Discover a module via a frontend plugin.

        Invokes `plugin.parse()`, runs lowering to a TpyModule, registers
        the lowered module in `self.modules`, and recurses into its
        user imports the same way the .py discovery path does.
        """
        if self.resolver is not None:
            search_dirs = (self.resolver.base_dir,
                           *self.resolver.extra_dirs)
        else:
            search_dirs = ()
        # TPy stdlib root: `<install>/lib/tpy/`. Plugins that resolve
        # source-language imports against the user's project layout
        # filter this out so an unqualified Pascal `uses Math` can't
        # silently grab `tpy.math`.
        stdlib_root = _stdlib_root()
        stdlib_search_dirs = tuple(
            d for d in search_dirs if d.resolve() == stdlib_root
        )
        ctx = WorkspaceContext(
            api_version=plugin.api_version,
            entry_point=self.entry_point,
            search_dirs=tuple(search_dirs),
            stdlib_search_dirs=stdlib_search_dirs,
            options=plugin.options,
            # The CLI encodes --no-stdlib by dropping `lib/tpy/` from
            # `lib_dirs`; we surface that state directly to plugins
            # by checking whether the stdlib survived the filter
            # above, rather than threading a separate flag through
            # the ctor chain.
            no_stdlib=not stdlib_search_dirs,
        )
        try:
            output = plugin.parse(ctx, module_name, path)
        except FrontendPluginError as e:
            self.diagnostics.append(e.diagnostic)
            return

        lowered = lower_module(
            output.module,
            plugin_name=plugin.name,
            plugin_diagnostics=output.diagnostics,
            is_entry_point=is_entry_point,
            decorator_manifest=plugin.decorator_manifest,
        )
        for fd in lowered.diagnostics:
            self.diagnostics.append(fd.diagnostic)
        if lowered.module is None:
            return
        ast = lowered.module

        self.modules[module_name] = CompiledModule(
            name=module_name,
            path=path,
            ast=ast,
            exports=ModuleExports(),
            is_entry_point=is_entry_point,
            is_package_init=is_package_init,
        )

        new_chain = import_chain + [module_name]
        self._discover_statements(module_name, path, ast, new_chain,
                                  is_package_init=is_package_init)
        self._finish_discovery(self.modules[module_name], new_chain)

    def _process_user_import(
        self,
        imported_name: str,
        import_lineno: int | None,
        module_name: str,
        path: Path,
        builtin_names: set[str],
        new_chain: list[str],
    ) -> None:
        """Resolve a user module import, checking for not-found and builtin
        shadowing, and discover it."""
        assert self.resolver is not None
        resolved = self._resolve(imported_name)
        if resolved is None:
            if imported_name in builtin_names:
                return
            raise CompileError(
                f"Module '{imported_name}' not found",
                module_name, path, lineno=import_lineno
            )
        if imported_name in builtin_names:
            if imported_name not in self.shadowed_builtins:
                self.shadowed_builtins[imported_name] = set()
            self.shadowed_builtins[imported_name].add((module_name, import_lineno))
        self._discover_resolved(resolved, new_chain, import_lineno)

    def _discover_statements(self, module_name: str, path: Path, ast: TpyModule,
                             new_chain: list[str], *, is_package_init: bool,
                             relative: bool = True) -> None:
        """Discover the modules `ast` imports, one import statement at a
        time in source order (`TpyModule.import_records`), as CPython loads
        them: each statement's modules, then the submodules its from-list
        names. Each statement keeps the modules it names, whose loads
        `_expand_loads` decides once discovery has finished. Then the imports
        no statement names, in the order they were recorded. `relative`
        False skips relative imports (source input has no package)."""
        builtin_names = get_builtin_module_names()
        compiled = self.modules[module_name]
        pending = dict(ast.user_module_imports)
        # The keys of `pending` a statement names.
        named: set[str] = set()
        statements: list[tuple[ImportRecord | None, list[str]]] = []
        # The relative imports' own `TpyImport`s that go.
        dropped: IdentitySet = IdentitySet()
        run = self.import_run
        space = run.start(module_name)

        def process(name: str, lineno: int | None) -> None:
            self._process_user_import(name, lineno, module_name, path, builtin_names, new_chain)

        records = IdentitySet(ast.import_records)
        for stmt in space.statements:
            record = stmt.node
            written = record.from_module if isinstance(record, ImportRecord) else None
            is_relative = written is not None and RelativeImportKey.is_placeholder(written)
            if record not in records or is_relative and not relative:
                run.step(space, stmt)
                continue
            # A frontend's import record may have no location.
            lineno = (pending.get(written, record.loc.line if record.loc is not None else None)
                      if written is not None else None)
            # `from . import x` loads the package only for a name that is no
            # submodule of it.
            package: str | None = None
            if is_relative:
                named.add(written)
                self._resolve_relative_import(record, module_name, path, lineno, is_package_init)
                if (not RelativeImportKey.decode(written).partial
                        and not self._plugin_owned(record.from_module)):
                    package = record.from_module
            loaded: list[str] = []

            def load(name: str, target: str) -> None:
                if name != target:
                    if (not self._plugin_owned(target) and name not in self.modules
                            and self._is_package_initializer(name)):
                        self._discover_modules(name, self._resolve(name).path, new_chain,
                                               lineno, is_package_init=True)
                    return
                if record.from_module and name != record.from_module:
                    # A name the source does not hold: its submodule, if it
                    # has one (a plugin's module has none).
                    resolved = self._resolve(name)
                    if resolved is not None and resolved.plugin is None:
                        loaded.append(name)
                        process(name, lineno)
                    return
                if name == package or not is_relative and name not in pending:
                    return
                if record.from_module == "" and self._resolve(name) is None:
                    raise CompileError(f"Cannot import '{name}' from root level",
                                       module_name, path, lineno=lineno)
                loaded.append(name)
                named.add(name)
                process(name, pending.get(name, lineno))

            space.load = load
            run.step(space, stmt)
            if record.from_module is None:
                self._bind_module_aliases(compiled, space, stmt)
            else:
                submodules = self._bind_from_list(compiled, space, stmt, written, lineno)
                loaded = list(dict.fromkeys([*loaded, *submodules]))
                if is_relative and not self._name_source(ast, record, written, package, submodules):
                    dropped.add(record.anchor)
                elif package is not None:
                    loaded.insert(0, package)
                    process(package, lineno)
            statements.append((record, loaded))
        space.load = None
        unstated = [name for name in pending
                    if name not in named and not RelativeImportKey.is_placeholder(name)]
        for name in unstated:
            process(name, pending[name])
        statements.append((None, unstated))
        self._pending_loads.append((module_name, ast, statements, dropped))

    def _expand_loads(self) -> None:
        """Decide what each import statement of the modules discovered
        since the last layer loads (`ImportRecord.loads`, a module an earlier
        statement loaded not again), with the import edges its macro
        modules' `macro_deps` add, and splice the inits that run them
        (`_splice_init_calls`)."""
        for module_name, ast, statements, dropped in self._pending_loads:
            loaded: set[str] = {module_name}
            for record, names in statements:
                out: list[str] = []
                for name in names:
                    # A compiled implicit root is initialized before any
                    # program module, not at an import of it; a macro-only
                    # one loads its `macro_deps` where it is imported.
                    if name not in _IMPLICIT_MODULES or name in self._macro_only:
                        self._append_loads(name, loaded, out, ast.user_module_imports)
                if record is not None:
                    record.loads = tuple(out)
            self._splice_init_calls(ast, dropped)
        self._pending_loads = []

    @staticmethod
    def _splice_init_calls(ast: TpyModule, dropped: IdentitySet) -> None:
        """Give each import statement that loads modules
        (`ImportRecord.loads`) the `TpyImport` whose init runs them
        (`ImportRecord.carrier`): its anchor when that is a `TpyImport` no
        earlier statement took, else a new one after the anchor (in place
        of a `dropped` anchor; at the front for none)."""
        taken = IdentitySet()
        inserted: IdentityMap[object, list[TpyImport]] = IdentityMap()
        for record in ast.import_records:
            if not record.loads:
                continue
            anchor = record.anchor
            if isinstance(anchor, TpyImport) and anchor not in taken and anchor not in dropped:
                carrier = anchor
            else:
                # No source line: the names of one `from pkg import a, b`
                # share one lineno, so a source comment would mislabel it.
                carrier = TpyImport(module_name=record.loads[0], loc=SourceLocation(0, 0))
                inserted.setdefault(anchor, []).append(carrier)
            taken.add(carrier)
            record.carrier = carrier
        if not inserted and not dropped:
            return
        result: list = list(inserted.get(None, []))
        for stmt in ast.top_level_stmts:
            if stmt not in dropped:
                result.append(stmt)
            result.extend(inserted.get(stmt, []))
        ast.top_level_stmts[:] = result

    @staticmethod
    def _statement_loads(ast: TpyModule) -> IdentityMap:
        """Each init-running `TpyImport` of `ast` with the modules it loads
        (`ImportRecord.carrier`, `ImportRecord.loads`)."""
        loads: IdentityMap = IdentityMap()
        for record in ast.import_records:
            if record.carrier is not None:
                loads[record.carrier] = record.loads
        return loads

    def _bind_module_aliases(self, compiled: CompiledModule, space: ModuleRun,
                             stmt: RunStatement) -> None:
        """Rebind each alias of `import a.b.c as x`, statement `stmt` that
        just ran, to what reading `a.b.c` gave."""
        record, ast = stmt.node, compiled.ast
        line = record.loc.line if record.loc is not None else None
        for dotted, alias in record.modules:
            taken = space.taken(stmt, alias) if alias else None
            if taken is None:
                continue
            at, *rest = dotted.split(".")
            for name in rest:
                self._settle_import(compiled.name, line, at, name, taken)
                held = self.import_run.space(at)
                origin = held.bound(name, taken.step) if held is not None else None
                at = origin.module if origin is not None else f"{at}.{name}"
                if at is None:
                    break
            if taken.source is None or taken.module == dotted:
                continue
            package, leaf = taken.source
            if "." in leaf:
                at, missing = leaf.split(".")[:2]
                raise CompileError(
                    f"'{missing}' not found in module '{package}.{at}'",
                    compiled.name, compiled.path, lineno=line)
            bound = ast.resolver.chain.imports if ast.resolver is not None else {}
            if bound.get(alias) == Target(dotted, None):
                bound[alias] = Target(taken.module, None) if taken.module else Target(package, leaf)
            ast.imports.setdefault(package, set()).add((leaf, alias))
            ast.user_module_imports.setdefault(package, line)

    def _bind_from_list(self, compiled: CompiledModule, space: ModuleRun, stmt: RunStatement,
                        written: str, lineno: int | None) -> list[str]:
        """Rebind each name from-import `stmt`, which just ran, took a
        submodule of the source for as an import of that module, so consumer
        code can do `X.SomeType` and `X.fn(...)`. `written` is the source as
        the statement spells it, the key of its names in `ast.imports`.
        Returns the submodules."""
        record, ast = stmt.node, compiled.ast
        source = record.from_module
        line = record.loc.line if record.loc is not None else None
        bound = ast.resolver.chain.imports if ast.resolver is not None else {}
        pairs = record.names
        # Whether the statement loads a submodule nothing binds.
        loads = True
        if record.star:
            held = self.import_run.space(source)
            pairs = ([] if source in _IMPLICIT_MODULES or held is None
                     else [(n, n) for n in (held.names if held.all_value is None
                                            else held.all_value)])
            loads = held is not None and held.all_value is not None
        submodules: list[str] = []
        for original, local in dict.fromkeys(pairs):
            taken = space.taken(stmt, local)
            if taken is None:
                continue
            self._settle_import(compiled.name, line, source, original, taken, loads)
            submodule = f"{source}.{original}" if source else original
            if taken.module != submodule or self._plugin_owned(submodule):
                continue
            submodules.append(submodule)
            ast.imports.setdefault(submodule, set())
            ast.user_module_imports.setdefault(submodule, lineno or 0)
            if record.star:
                record.star_names[local] = Target(submodule, None)
                continue
            ast.imports.get(written, set()).discard((original, local))
            held = bound.get(local)
            # A later import of the name keeps it.
            if held is not None and (held.holder, held.name) == (source, original):
                bound[local] = Target(submodule, None)
        return submodules

    @staticmethod
    def _name_source(ast: TpyModule, record: ImportRecord, written: str,
                     package: str | None, submodules: list[str]) -> bool:
        """Record what relative import `record`, spelled `written`, imports
        under the resolved source. False when that is nothing, each name being
        a submodule of `package`: the statement loads only those."""
        source, anchor = record.from_module, record.anchor
        names = ast.imports.pop(written, None)
        line = ast.user_module_imports.pop(written, None)
        if package is not None and not record.star and len(submodules) == len(set(record.names)):
            return False
        assert isinstance(anchor, TpyImport) and anchor.module_name == written
        anchor.module_name = source
        if names is not None:
            ast.imports.setdefault(source, set()).update(names)
        ast.user_module_imports[source] = line
        return True

    def module_attribute(self, module: str, name: str) -> str | None:
        """The module attribute `name` of module `module` is, or None."""
        space = self.import_run.space(module)
        if space is not None and (submodule := space.submodule(name)) is not None:
            return submodule
        if module not in self.modules:
            held = space.bound(name) if space is not None else None
            return held.module if held is not None else None
        found = self.definer_of(module, name)
        return found.module if found is not None and found.name is None else None

    def module_path(self, module: str | None, names: Iterable[str],
                    read: 'tuple[str, SourceLocation | None, bool] | None' = None) -> str | None:
        """The module `module.names...` is, each name read off the module
        before it, or None. `read`: the module reading the path, where, and
        whether in a body that runs later (`settle_read`)."""
        for name in names:
            if module is None:
                return None
            if read is not None:
                self.settle_read(read[0], module, name, *read[1:])
            module = self.module_attribute(module, name)
        return module

    def settle_read(self, reader: str, module: str, name: str,
                    loc: SourceLocation | None, deferred: bool) -> None:
        """Refuse the read of attribute `name` of `module` that module
        `reader` makes at `loc` (`deferred`: in a body that runs later) where
        it could run before the last binding of the name: TPy reads what that
        leaves."""
        space, at = self.import_run.space(module), self.import_run.space(reader)
        if space is None or at is None or not space.was_submodule(name):
            return
        assert loc is not None, f"a read of '{module}.{name}' has no location"
        builtin = reader == module and name in get_implicit_module_exports("builtins")
        self._settle(reader, loc.line, module, name, at.runs_from(loc, deferred), math.inf,
                     (False, f"the builtin '{name}'") if builtin else None)

    def settle_name(self, module: str, name: str, loc: SourceLocation | None,
                    deferred: bool) -> None:
        """`settle_read` of the bare read of `name` in `module` itself. A
        value of the module's own that its submodule replaced is refused too:
        the lowering finds a value by its name. So is a bare declaration
        (`x: T`) of a name an import binds to a module."""
        self.settle_read(module, module, name, loc, deferred)
        space = self.import_run.space(module)
        origin = space.bound(name) if space is not None else None
        if origin is None or origin.module is None:
            return
        submodule = space.submodule(name)
        if submodule is None:
            if space.declared.get(name, ("",))[0] == module:
                self._refuse_unsettled(
                    module, loc.line, name, f"module '{origin.module}'",
                    f"the '{name}' that '{module}' declares")
            return
        own = next((o for o in reversed(space.names[name])
                    if o.module != submodule and o.kind is not OriginKind.DELETED), None)
        held = self.modules[module].ast.resolver.chain.read_stated(name)
        if own is not None and held is not None and (
                held.kind in (OwnKind.VARIABLE, OwnKind.DECLARED)
                or held.target is not None and held.target.name is not None
                and held.target.state in (TargetState.VARIABLE, TargetState.RAW)):
            self._refuse_unsettled(module, loc.line, name, f"module '{submodule}'",
                                   self._held_word(module, name, own))

    def _settle_import(self, reader: str, lineno: int | None, module: str, name: str,
                       taken: Origin, listed: bool = True) -> None:
        """`settle_read` of the attribute import statement `taken` of `reader`
        takes, or passes on its way (`import a.b as m`), as it runs. `listed`:
        whether it loads a package's submodule where nothing binds the name,
        which a star does for what `__all__` lists."""
        space, submodule = self.import_run.space(module), f"{module}.{name}"
        if space is None:
            return
        self._settle(reader, lineno, module, name, taken.step, taken.step,
                     (True, f"module '{submodule}'")
                     if listed and space.is_package and self._resolve(submodule) is not None
                     else None)
        if taken.module == submodule:
            space.submodule_imports.append((reader, lineno, name, taken, listed))

    def _settle(self, reader: str, lineno: int | None, module: str, name: str,
                first: int, last: float, unbound: tuple[bool, str] | None) -> None:
        """Refuse a read of `name` of `module` that runs at a step from
        `first` to `last` where it may find something else than the binding
        in force at `last`, which TPy reads: which of an object of the package
        and its submodule. `unbound`: what it finds where nothing binds the
        name, as (whether that is the submodule, its description)."""
        space, submodule = self.import_run.space(module), f"{module}.{name}"

        def found(origin: Origin | None) -> tuple[bool, Origin | str] | None:
            return ((origin.module == submodule, origin) if origin is not None else unbound)

        def word(held: Origin | str) -> str:
            return held if isinstance(held, str) else self._held_word(module, name, held)

        may = [found(o) for o in space.may_find(name, first, last)]
        bound = [o for o in space.names.get(name, ())
                 if o.kind is not OriginKind.DELETED and o.step < last]
        read = found(bound[-1] if bound else None)
        if read is None:
            return
        if read[0] and name in self.import_run.written_later(space):
            may.insert(0, (False, f"the '{name}' that '{module}' binds"))
        other = next((m for m in reversed(may) if m is not None and m[0] != read[0]), None)
        if other is not None:
            self._refuse_unsettled(reader, lineno, name, word(other[1]), word(read[1]))

    def _refuse_unsettled(self, reader: str, lineno: int | None, name: str,
                          held: str, read: str) -> NoReturn:
        analyzer = self.modules[reader].analyzer
        used = analyzer.ctx.macro_use_loc() if analyzer is not None else None
        raise CompileError(
            f"CPython may find {held} here; TPy reads '{name}' as {read}, and telling a "
            f"package's attribute from its submodule here is not supported yet",
            reader, self.modules[reader].path, lineno=used.line if used is not None else lineno)

    def _held_word(self, module: str, name: str, origin: Origin) -> str:
        at, original, first = self.import_run.first_binding(module, name, origin)
        if first.module is not None:
            return f"module '{first.module}'"
        line = f" on line {first.stmt.line}" if first.stmt is not None else ""
        return f"the '{original}' that '{at}' binds{line}"

    def _append_loads(self, name: str, loaded: set[str], out: list[str],
                      imports: dict[str, int] | None, *, via_macro: bool = False) -> None:
        """Append to `out` what loading module `name` loads, in CPython's
        order: its package initializers, then `name` -- for a macro-only
        package or module, what its `macro_deps` load, recursively. A
        `loaded` module is skipped; each appended or entered one joins
        `loaded`, which also ends a `macro_deps` cycle. A compiled module a
        `macro_deps` loads (`via_macro`) is an import of the module whose
        `imports` (`TpyModule.user_module_imports`) are given, as every
        module importing the macro module needs it compiled first."""
        for package in self._package_prefixes(name):
            if self._is_package_initializer(package):
                self._append_loaded(package, loaded, out, imports, via_macro=False)
        self._append_loaded(name, loaded, out, imports, via_macro=via_macro)

    def _append_loaded(self, name: str, loaded: set[str], out: list[str],
                       imports: dict[str, int] | None, *, via_macro: bool) -> None:
        """`_append_loads` for `name` alone, its packages loaded."""
        if name in loaded:
            # A module loaded earlier (as a package initializer) is still an
            # import of the module `macro_deps` loads it for -- unless it is
            # that module (the one whose `imports` these are).
            if (via_macro and imports is not None and name in self.modules
                    and self.modules[name].ast.user_module_imports is not imports):
                imports.setdefault(name, 0)
            return
        if name in self._macro_only:
            loaded.add(name)
            for dep in self._macro_registry.get_deps(name):
                self._append_loads(dep, loaded, out, imports, via_macro=True)
        elif name in self.modules:
            loaded.add(name)
            out.append(name)
            if via_macro and imports is not None:
                imports.setdefault(name, 0)

    def _discover_imports(self, module_name: str, ast: TpyModule,
                          import_chain: list[str]) -> None:
        """Discover imported modules from a parsed AST.

        Used for source-input compilation (from_source) to discover library
        dependencies without requiring a file on disk.
        """
        # Relative imports not supported for source input
        self._discover_statements(module_name, Path("<stdin>"), ast, import_chain,
                                  is_package_init=False, relative=False)

    def _discover_package_inits(self, dotted_name: str, import_chain: list[str],
                                 import_lineno: int | None) -> None:
        """Ensure all parent package __init__.py files are discovered.

        For "a.b.c", ensures a/__init__.py and a/b/__init__.py are discovered
        (if they exist) before a/b/c.py.

        Args:
            dotted_name: Dotted module path (e.g., "mypackage.submod").
            import_chain: Current import chain for cycle detection.
            import_lineno: Line number of the import.
        """
        for package in self._package_prefixes(dotted_name):
            if package in self.modules or package in self._macro_only:
                continue
            if self._is_package_initializer(package):
                resolved = self._resolve(package)
                assert resolved is not None
                self._discover_modules(package, resolved.path, import_chain, import_lineno,
                                       is_package_init=True)

    def _import_dependencies(self, name: str) -> list[str]:
        """The in-workspace modules `name` imports by name: the edges the
        compile order, the cycle grouping, the self-loop check, the
        dependency-completion assert and `module_import_closure` read.
        Parent packages of an imported submodule are not edges here: they
        only order the components, through discovery's finish order
        (`_discovery_finish`).
        `init_import_scope`, the parser-registry seeding, the transitive
        export registration and sema's import registration still read
        `user_module_imports` directly."""
        return [dep for dep in self.modules[name].ast.user_module_imports
                if dep in self.modules]

    def _plugin_owned(self, name: str) -> bool:
        """Whether a frontend plugin owns module `name`, which then has no
        Python package structure (no package initializer, no submodules), by
        its resolution (`_resolve`)."""
        if self.frontend_registry is None:
            return False
        resolved = self._resolve(name)
        return resolved is not None and resolved.plugin is not None

    def _is_package_initializer(self, name: str) -> bool:
        """Whether `name` resolves to a package initializer (compiled or
        macro-only) no plugin owns, in the layer being planned
        (`_resolve`)."""
        resolved = self._resolve(name)
        return (resolved is not None and resolved.is_package_init
                and resolved.plugin is None)

    def _order_components(self, components: list[list[str]]) -> list[list[str]]:
        """Order the import components `components` by their imports, and
        otherwise as discovery finished them (`_discovery_finish`, CPython's
        load order): the ready component whose last member finished first
        goes first, so a finish order that respects the imports is kept as
        it is."""
        finish = self._discovery_finish
        comp_of = {m: i for i, c in enumerate(components) for m in c}
        users: list[list[int]] = [[] for _ in components]
        waiting = [0] * len(components)
        for i, component in enumerate(components):
            deps = {comp_of[d] for m in component for d in self._import_succ[m]
                    if d in comp_of} - {i}
            waiting[i] = len(deps)
            for j in deps:
                users[j].append(i)
        ready = [(max(finish[m] for m in c), i) for i, c in enumerate(components)
                 if not waiting[i]]
        heapq.heapify(ready)
        ordered: list[list[str]] = []
        while ready:
            _, i = heapq.heappop(ready)
            ordered.append(components[i])
            for j in users[i]:
                waiting[j] -= 1
                if not waiting[j]:
                    heapq.heappush(ready, (max(finish[m] for m in components[j]), j))
        assert len(ordered) == len(components)
        return ordered

    def _package_prefixes(self, name: str) -> list[str]:
        """The enclosing packages CPython imports before `name`, outermost
        first; none for a plugin-owned name, which has no Python package
        structure."""
        if self._plugin_owned(name):
            return []
        parts = name.split(".")
        return [".".join(parts[:i]) for i in range(1, len(parts))]

    def _check_late_packages(self) -> None:
        """Raise `LayerReuseRefused` when a module of an analyzed layer has
        gained a package initializer since its layer was planned: CPython
        would run it first, which the analyzed layer did not. Then record
        the prefixes of the modules discovered since -- compiled and
        macro-only -- that are no package initializer. Each prefix is
        resolved once per layer (`_resolve`)."""
        for package, module in self._packageless_prefixes.items():
            if self._is_package_initializer(package):
                raise LayerReuseRefused(
                    f"the program makes '{package}' the package of the prepared "
                    f"'{module}'")
        for name in itertools.chain(self.modules, self._macro_only):
            if name in self._prefixes_recorded:
                continue
            self._prefixes_recorded.add(name)
            for package in self._package_prefixes(name):
                if (package not in self._packageless_prefixes
                        and not self._is_package_initializer(package)):
                    self._packageless_prefixes[package] = name

    def _compute_compile_order(self, done: set[str] | frozenset[str] = frozenset()) -> None:
        """Compute compilation order via Tarjan SCC + condensation topo sort.

        The `done` modules are an earlier, already-analyzed layer: they keep
        their place at the front and the rest are ordered after them.

        Cyclic imports are accepted at the discovery layer. Tarjan
        collapses the import graph into SCCs; the condensation is
        acyclic and is sorted topologically in the order discovery finished
        the modules (`_order_components`). Within each SCC, members are
        ordered alphabetically for stability.

        Each non-trivial SCC (>= 2 modules, or a self-loop) goes through
        `_reject_unsupported_cycle` which enforces the v1 conservatism
        gate (top-level statements not in allowlist, by-value cross-
        module type-completeness cycles, re-export facades inside cycles).
        """
        succ = {name: self._import_dependencies(name) for name in self.modules}
        self._import_succ = succ

        sccs = [sorted(component) for component in
                strongly_connected_components(sorted(self.modules), lambda name: sorted(succ[name]))]

        # A layer is analyzed one component at a time, so no component may
        # straddle an analyzed layer and the modules after it.
        for component in sccs:
            assert all((m in done) == (component[0] in done) for m in component), (
                f"import cycle {component} spans analysis layers")
        # Tarjan emits SCCs in reverse topo order (callees before callers
        # in successor-edge sense, i.e. deps before dependents).
        # Reject unsupported cycle shapes before the condensation topo
        # sort uses them; an earlier layer's were checked with that layer.
        for component in sccs:
            if component[0] in done:
                continue
            if self._is_import_cycle(component):
                self._reject_unsupported_cycle(component)

        # Record cycle peers so codegen can emit `<peer>_fwd.hpp`
        # includes for SCC members and avoid the cyclic complete-
        # header include problem. A native module generates no header, so
        # it is never a C++ peer: the include cycle is the import SCC's
        # regular members, and a regular module whose only peers are
        # native is in none.
        self._cycle_peers = {}
        self._cycle_import_component = {}
        # A recompile (the REPL adds a module per line) can change both.
        self._emits_inl_cache = {}
        self._reach_cache = {}
        self._import_closure_cache = {}
        self._own_store_classes = {}
        self._seen_store_classes = {}
        for component in sccs:
            if not self._is_import_cycle(component):
                continue
            regular = [m for m in component
                       if not self.modules[m].ast.directives.native_module]
            if not regular or not self._is_import_cycle(regular):
                continue
            peers = frozenset(regular)
            import_component = frozenset(component)
            for member in regular:
                self._cycle_peers[member] = peers
                self._cycle_import_component[member] = import_component

        # Move implicit stdlib modules (and their submodules) to the front
        # so they're analyzed before any user code. The front is closed
        # under imports (`macro_deps` included: `_expand_loads` records them
        # as imports of every module importing the macro module) -- a module
        # an implicit one imports (`tplib.rc` for `tpy.channel`) moves with
        # it -- so the order holds. What else loading a front module or a
        # macro-only module it imports loads (`_append_loads`: package
        # initializers, a macro-only package's `macro_deps`) joins it only
        # where the order already puts it first: one the imports force later
        # (a package still loading) stays put.
        # The partition moves whole components, since body sema analyzes a
        # component as one unit; one mixing implicit and other modules moves
        # to the front with its implicit members, which cannot be analyzed
        # without their peers.
        components = self._order_components([c for c in sccs if c[0] not in done])
        position = {m: i for i, c in enumerate(components) for m in c}
        implicit_set = self._implicit_stdlib_set()
        self._front_modules = set()
        if implicit_set:
            in_front: set[str] = set()
            queue = [m for c in components for m in c if m in implicit_set]
            while queue:
                name = queue.pop()
                if name in in_front or name in done:
                    continue
                in_front.add(name)
                queue.extend(succ[name])
                # A compiled import takes its own packages when it joins; a
                # macro-only one's packages are the module's to take.
                loads: list[str] = []
                for loaded in [name, *(m for m in self.modules[name].ast.user_module_imports
                                       if m in self._macro_only)]:
                    self._append_loads(loaded, set(), loads, None)
                queue.extend(m for m in loads
                             if m in position and position[m] < position[name])
            front = [c for c in components if c[0] in in_front]
            components = front + [c for c in components
                                  if c[0] not in in_front]
            self._front_modules = {m for c in front for m in c}
        earlier = [c for c in self.compile_components if c[0] in done]
        assert sum(map(len, earlier)) == len(done)
        components = earlier + components
        self.compile_components = components
        self.compile_order = [m for c in components for m in c]

    def _check_component_completeness(self, component: list[str]) -> None:
        """Reject header positions of an import-cycle member that need a
        peer cycle member's class complete, with a structured diagnostic.

        A cycle member's header sees its peers only through
        `<peer>_fwd.hpp`, so the C++ build would otherwise fail with a
        complete-type error ("invalid use of incomplete type", "field has
        incomplete type", ...). The check runs after decl finalization so
        RecordInfo fields / parents are populated. Two rules, each in one
        place (`_reject_completeness_cycle_in_scc`):

        - **Storage**: what a field, a recursive alias's wrapper, a base
          or a friend operator's C++ form holds by value
          (`typesys.types_held_by_value`) may not be a peer's class or
          static protocol. `Ptr[peer]` and a `@dynamic` protocol hold
          none; `peer | None`, a union over peers, a tuple or container
          of them, or a generic class storing its argument hold it.
        - **Naming**: a generic class TPy emits over a peer's class, at
          any depth (`h.Handle[b.Item]`, `Box[Ptr[b.Item]]`), may not be
          named at those positions or in a header-bodied member's
          signature, whatever it stores: its declarations may ask about
          the argument (a constrained type parameter, a value-type trait).
        """
        # Only C++ cycle peers (`_cycle_peers`) need checking. Records
        # outside one, native peers' types included, are made complete
        # by a normal #include. An import component holds at most one C++
        # cycle; the diagnostic names the import component.
        member = next((m for m in component if m in self._cycle_peers), None)
        if member is None:
            return
        self._reject_completeness_cycle_in_scc(
            self._cycle_peers[member], self._cycle_import_component[member])

    def _reject_completeness_cycle_in_scc(
        self, scc: frozenset[str], import_component: frozenset[str],
    ) -> None:
        """Inspect every record in this C++ cycle for complete-type
        cross-cycle references; raise if any. The diagnostic names the
        first offender (deterministic order over modules + record name +
        field name) and the import cycle `import_component`, which also
        holds the native modules the C++ cycle leaves out."""
        cycle_repr = " <-> ".join(sorted(import_component))

        def _scc_peer_module(qname: str | None, current_module: str) -> str | None:
            """Module of an SCC peer for `qname`, or None if `qname` is
            missing or resolves outside the SCC. Closes over `scc` and
            the loop-bound `registry`."""
            if not qname:
                return None
            module = module_from_qname(qname, registry)
            if module is None or module == current_module or module not in scc:
                return None
            return module

        def _signature_peer_reached_by_body(
            typ, current_module: str,
            _seen: set[int] | None = None,
        ) -> tuple[str, str] | None:
            """(peer_module, type_name) of the first cycle-peer class (or
            static protocol) a header-bodied member's signature names
            outside a pointer form, or None. A policy, not a storage fact:
            such a body is compiled into every module that uses it, and it
            may touch what its signature names, so a peer passed by
            reference counts and a view's elements count (clang rejects
            member access into an incomplete class there even where g++
            accepts) -- BUGS.md#cycle-gate-reference-peer-overreject. A
            generic class over a peer is the naming rule's
            (`_generic_over_peer`). `_seen` guards one traversal against
            recursive aliases; it is never shared across positions."""
            if _seen is None:
                _seen = set()
            tid = id(typ)
            if tid in _seen:
                return None
            _seen.add(tid)
            if isinstance(typ, (ReadonlyType, OwnType)):
                return _signature_peer_reached_by_body(
                    typ.wrapped, current_module, _seen)
            if isinstance(typ, (PtrType, RefType)):
                return None
            if isinstance(typ, OptionalType):
                if typ.uses_pointer_repr():
                    return None
                return _signature_peer_reached_by_body(
                    typ.inner, current_module, _seen)
            if isinstance(typ, UnionType):
                if not all(m.is_value_type() for m in typ.members):
                    return None
                members = typ.members
            elif isinstance(typ, TupleType):
                members = typ.element_types
            elif isinstance(typ, NominalType):
                if typ.is_user_record or (typ.is_protocol
                                          and not typ.is_dynamic_protocol):
                    module = _scc_peer_module(typ._module_qname, current_module)
                    if module is not None:
                        return (module, typ.name)
                    if typ.is_protocol or typ.is_emitted_generic_class():
                        return None
                members = typ.inner_types()
            else:
                return None
            for m in members:
                found = _signature_peer_reached_by_body(m, current_module, _seen)
                if found is not None:
                    return found
            return None

        def _first_held_peer(
            held: Iterable[TpyType], current_module: str,
        ) -> tuple[str, str] | None:
            """(peer_module, type_name) of the first cycle-peer class (or
            static protocol) among `held`, the classes a C++ form holds by
            value, or None."""
            for t in held:
                if not (isinstance(t, NominalType)
                        and (t.is_user_record
                             or (t.is_protocol and not t.is_dynamic_protocol))):
                    continue
                module = _scc_peer_module(t._module_qname, current_module)
                if module is not None:
                    return (module, t.name)
            return None

        def _held_peer_wrapper(
            typ: TpyType, current_module: str,
        ) -> tuple[str, str] | None:
            """(peer_module, alias_name) of the first cycle peer's recursive
            alias wrapper that the storage form of `typ` holds by value, or
            None. A wrapper is a class: held directly, under `| None` or in
            a tuple it must be complete; behind a heap-storing container
            (`list[a.Tree]`) or `Ptr` its forward declaration suffices."""
            for t in types_held_by_value(typ, stop_at_indirecting=True):
                origin = name = None
                if isinstance(t, UnionType) and t.wrapper_info() is not None:
                    info = t.wrapper_info()
                    origin, name = info.origin, info.name
                elif isinstance(t, RecursiveAliasInstanceType):
                    origin, name = t._origin(), t.qname.rsplit('.', 1)[-1]
                elif isinstance(t, AliasRef):
                    info = self.wrapper_of_key.get((t.module, t.name))
                    if info is not None:
                        origin, name = info.origin, info.name
                if (origin is not None and name is not None
                        and origin != current_module and origin in scc):
                    return (origin, name)
            return None

        def _named_types(typ: TpyType) -> Iterator[TpyType]:
            """`typ` and every type it names, at any depth."""
            seen = IdentitySet()
            stack = [typ]
            while stack:
                t = stack.pop()
                if t in seen:
                    continue
                seen.add(t)
                yield t
                stack.extend(reversed(t.inner_types()))

        def _generic_over_peer(
            typ: TpyType, current_module: str,
        ) -> tuple[NominalType, tuple[str, str]] | None:
            """(generic class, (peer_module, type_name)) for the first
            generic class TPy emits that `typ` names one of whose type
            arguments names a cycle-peer class (or static protocol) at any
            depth -- under `Ptr`, `| None` and nested generic classes too --
            or None. Naming the instantiation makes its declarations ask
            about the argument (a constrained type parameter, a value-type
            trait), which a forward declaration cannot answer."""
            for t in _named_types(typ):
                if not (isinstance(t, NominalType)
                        and t.is_emitted_generic_class()):
                    continue
                for arg in t.inner_types():
                    found = _first_held_peer(_named_types(arg), current_module)
                    if found is not None:
                        return (t, found)
            return None

        def _raise_generic_over_peer(
            subject: str, found: tuple[NominalType, tuple[str, str]],
            compiled: CompiledModule, member: str, lineno: int | None,
        ) -> None:
            generic, (peer_mod, peer_name) = found
            raise CompileError(
                f"Cyclic import: {subject} names '{generic}', a generic "
                f"class over '{peer_name}' from '{peer_mod}'. A cycle "
                f"member cannot use a generic class over a class of "
                f"another module in the cycle (the generic class needs it "
                f"fully defined). Use `Ptr[{peer_name}]` directly, or move "
                f"one of the classes out of the cycle. Cycle: {cycle_repr}",
                member, compiled.path, lineno=lineno,
            )

        for member in sorted(scc):
            compiled = self.modules.get(member)
            if compiled is None or compiled.analyzer is None:
                continue
            registry = compiled.analyzer.registry
            class_locs = {r.name: r.loc for r in compiled.ast.all_records()}
            for record_name, record_info in registry.records.items():
                if record_info.defining_module != member:
                    continue  # imported records flow through their owning module's check
                # A class holds its bases inside itself, like fields.
                for parent in (*record_info.parents, *record_info.implemented_protocols):
                    # So does the C++ class of a `@dynamic` protocol.
                    if not (isinstance(parent, NominalType)
                            and (parent.is_user_record or parent.is_dynamic_protocol)):
                        continue
                    import_line = self._first_cycle_import_line(
                        compiled, import_component)
                    class_loc = class_locs.get(record_name)
                    lineno_n = (class_loc.line if class_loc is not None
                                else import_line)
                    parent_mod = _scc_peer_module(parent._module_qname, member)
                    if parent_mod is not None:
                        raise CompileError(
                            f"Cyclic import: '{record_name}' in "
                            f"'{member}' concretely inherits from "
                            f"'{parent.name}' (defined in "
                            f"'{parent_mod}'). Concrete inheritance "
                            f"is not allowed across an import "
                            f"cycle; "
                            + ("" if parent.is_dynamic_protocol else
                               "inherit from a `@dynamic` protocol or ")
                            + f"break the cycle. Cycle: "
                            f"{cycle_repr}",
                            member, compiled.path, lineno=lineno_n,
                        )
                    found = _first_held_peer(types_held_by_value(parent), member)
                    if found is not None:
                        peer_mod, peer_name = found
                        raise CompileError(
                            f"Cyclic import: '{record_name}' in "
                            f"'{member}' inherits from '{parent}', which "
                            f"stores '{peer_name}' from '{peer_mod}' by "
                            f"value. A class holds its base inside itself, "
                            f"so a class of another module in the cycle "
                            f"can be stored only through "
                            f"`Ptr[{peer_name}]`; or move one of the "
                            f"classes out of the cycle. Cycle: "
                            f"{cycle_repr}",
                            member, compiled.path, lineno=lineno_n,
                        )
                    generic = _generic_over_peer(parent, member)
                    if generic is not None:
                        _raise_generic_over_peer(
                            f"the base class of '{record_name}' in "
                            f"'{member}'", generic, compiled, member,
                            lineno_n)
                for field in record_info.fields:
                    lineno_n = field.loc.line if field.loc else None
                    found = _first_held_peer(
                        types_held_by_value(unwrap_ref_type(field.type)), member)
                    wrapper = (None if found is not None
                               else _held_peer_wrapper(unwrap_ref_type(field.type), member))
                    if wrapper is not None:
                        peer_mod, peer_name = wrapper
                        raise CompileError(
                            f"Cyclic import: field "
                            f"'{record_name}.{field.name}' stores "
                            f"'{peer_name}' from '{peer_mod}' by value. "
                            f"A field holds its value inside the class, so "
                            f"a recursive type alias of another module in "
                            f"the cycle can be stored only in a container, "
                            f"e.g. `list[{peer_name}]`; or move one of them "
                            f"out of the cycle. Cycle: {cycle_repr}",
                            member, compiled.path, lineno=lineno_n,
                        )
                    if found is not None:
                        peer_mod, peer_name = found
                        raise CompileError(
                            f"Cyclic import: field "
                            f"'{record_name}.{field.name}' stores "
                            f"'{peer_name}' from '{peer_mod}' by value. "
                            f"A field holds its value inside the class, so "
                            f"a class of another module in the cycle can "
                            f"be stored only through `Ptr[{peer_name}]`; "
                            f"or move one of the classes out of the "
                            f"cycle. Cycle: {cycle_repr}",
                            member, compiled.path, lineno=lineno_n,
                        )
                    generic = _generic_over_peer(field.type, member)
                    if generic is not None:
                        _raise_generic_over_peer(
                            f"field '{record_name}.{field.name}'", generic,
                            compiled, member, lineno_n)

            # A body codegen defines in the .hpp sees the peer only through
            # `<peer>_fwd.hpp`, so a by-value peer in its signature cannot
            # compile; every other body of a cycle member is in the .cpp.
            # Codegen's own placement decides which bodies, read from
            # signatures.
            for func in compiled.ast.functions:
                if func.is_stub:
                    continue
                if not (func.cpp_template is not None
                        or signature_is_template(func)):
                    continue
                self._check_signature_for_cross_cycle_by_value(
                    func, member, import_component, compiled,
                    name_label=f"'{func.name}'",
                    where_label="function",
                    finder=_signature_peer_reached_by_body,
                    generic_finder=_generic_over_peer,
                )

            for ast_record in compiled.ast.all_records():
                record_info = registry.get_record(ast_record.name)
                if (record_info is None or record_info.is_native
                        or record_info.defining_module != member):
                    continue
                # Every member the record's C++ declares, as codegen places
                # it; a member shim (`operator[]`, ...) is placed with its
                # member.
                emission = record_emission(ast_record, registry)
                for entry in emission.members:
                    placed = member_def(entry.sig, cycle_member=True,
                                        variant=entry.variant)
                    if not (entry.kind is MemberKind.EXPANDED
                            or placed.mode != "def_cpp"):
                        continue
                    self._check_signature_for_cross_cycle_by_value(
                        entry.func, member, import_component, compiled,
                        name_label=f"'{ast_record.name}.{entry.func.name}'",
                        where_label="method",
                        finder=_signature_peer_reached_by_body,
                        generic_finder=_generic_over_peer,
                    )
                # A plain class's friend operator is defined in the class, in
                # the header, so what it holds by value must be complete
                # there. A class template's friends are instantiated where
                # used, with its member bodies (checked above).
                if ast_record.type_params:
                    continue
                for shim in emission.shims:
                    if shim.kind.friend:
                        self._check_signature_for_cross_cycle_by_value(
                            shim.targets[0].func, member, import_component, compiled,
                            name_label=(f"'{ast_record.name}."
                                        f"{shim.targets[0].func.name}'"),
                            where_label="method",
                            finder=None,
                            generic_finder=_generic_over_peer,
                            operator_finder=_first_held_peer,
                            error_peer=_scc_peer_module,
                        )

            # Recursive type aliases: TPy synthesizes a wrapper struct for
            # these, which holds the body's storage like a record field.
            recursive_aliases = (
                compiled.ast.recursive_union_names
                if compiled.ast.recursive_union_names else set()
            )
            for alias_name, entry in compiled.ast.type_aliases.items():
                alias_type, alias_loc = entry[0], entry[1]
                if alias_name not in recursive_aliases:
                    continue
                lineno_n = alias_loc.line if alias_loc else None
                found = _first_held_peer(
                    types_held_by_value(unwrap_ref_type(alias_type)), member)
                if found is None and isinstance(alias_type, UnionType):
                    for m in alias_type.members:
                        found = _held_peer_wrapper(unwrap_ref_type(m), member)
                        if found is not None:
                            break
                if found is not None:
                    peer_mod, peer_name = found
                    raise CompileError(
                        f"Cyclic import: recursive type alias "
                        f"'{alias_name}' in '{member}' references "
                        f"'{peer_name}' from '{peer_mod}' by value. "
                        f"Recursive aliases store their members directly, "
                        f"which is not allowed across an import cycle. "
                        f"Store it in a container (e.g. `list[{peer_name}]`) "
                        f"or through `Ptr[{peer_name}]`, or move the alias out "
                        f"of the cycle. Cycle: {cycle_repr}",
                        member, compiled.path, lineno=lineno_n,
                    )
                generic = _generic_over_peer(alias_type, member)
                if generic is not None:
                    _raise_generic_over_peer(
                        f"recursive type alias '{alias_name}' in "
                        f"'{member}'", generic, compiled, member, lineno_n)

    def _check_signature_for_cross_cycle_by_value(
        self, func, member: str, import_component, compiled, *,
        name_label: str, where_label: str,
        finder: Callable[[TpyType, str], tuple[str, str] | None] | None,
        generic_finder: Callable[
            [TpyType, str], tuple[NominalType, tuple[str, str]] | None],
        operator_finder: Callable[[Iterable[TpyType], str],
                                  tuple[str, str] | None] | None = None,
        error_peer: Callable[[str | None, str], str | None] | None = None,
    ) -> None:
        """Walk a function/method signature for cross-cycle peer
        references a header-bodied signature cannot make, and raise a
        structured diagnostic if found.

        Per position (return type, then each parameter), the storage
        check comes first, then `generic_finder` (the naming rule: a
        generic class over a peer, at any parameter passing). `finder` is
        the storage check of a header-bodied member's signature. With
        ``operator_finder`` the signature is instead that of the friend
        operator a plain class defines in its struct, which needs complete
        only the classes its C++ parameter and return forms hold by value,
        and the `@error_return` error type (``error_peer`` maps its name to
        a peer module; the naming rule does not apply to it).
        `import_component` is the import cycle the diagnostic names.
        """
        positions: list[tuple[str, TpyType, Iterable[TpyType] | None]] = []
        if operator_finder is None:
            positions.append(("return type", func.return_type, None))
            positions.extend((f"parameter '{pname}'", ptype, None)
                             for pname, ptype in func.params)
        else:
            slot = return_slot_kind(func.return_type,
                                    error_return=func.error_return is not None)
            held_ret: Iterable[TpyType] = ()
            if slot is ReturnSlot.PLAIN:
                held_ret = return_types_held_by_value(func.return_type)
            elif slot is ReturnSlot.EXPECTED:
                held_ret = types_held_by_value(func.return_type)
            elif slot is ReturnSlot.EXPECTED_BORROW:
                held_ret = borrow_slot_types_held_by_value(func.return_type)
            positions.append(("return type", func.return_type, held_ret))
            positions.extend((f"parameter '{pname}'", ptype,
                              param_types_held_by_value(ptype))
                             for pname, ptype in func.params)
        found_at: tuple[str, tuple[str, str]] | None = None
        lineno_n = func.loc.line if func.loc else None
        cycle_repr = " <-> ".join(sorted(import_component))
        for pos_label, pos_type, held in positions:
            if held is None:
                assert finder is not None
                found = finder(unwrap_ref_type(pos_type), member)
            else:
                assert operator_finder is not None
                found = operator_finder(held, member)
            if found is not None:
                found_at = (pos_label, found)
                break
            generic = generic_finder(pos_type, member)
            if generic is not None:
                gen, (peer_mod, peer_name) = generic
                raise CompileError(
                    f"Cyclic import: {pos_label} of {name_label} in "
                    f"'{member}' names '{gen}', a generic class over "
                    f"'{peer_name}' from '{peer_mod}'. A cycle member "
                    f"cannot use a generic class over a class of another "
                    f"module in the cycle (the generic class needs it fully "
                    f"defined). Use `Ptr[{peer_name}]` directly, or move one "
                    f"of the classes out of the cycle. Cycle: {cycle_repr}",
                    member, compiled.path, lineno=lineno_n,
                )
        if (found_at is None and operator_finder is not None
                and func.error_return and error_peer is not None):
            peer_mod = error_peer(func.error_return, member)
            if peer_mod is not None:
                found_at = ("error type",
                            (peer_mod, func.error_return.rsplit(".", 1)[-1]))
        if found_at is None:
            return
        pos_label, (peer_mod, peer_name) = found_at
        if operator_finder is not None:
            why = ("An operator method of a class in an import cycle "
                   "cannot take or return a class of another module in the "
                   "cycle by value. A parameter can take a plain class (not "
                   "a `ValueType`), a `Ptr[T]` or a `@dynamic` protocol "
                   "instead, and a result that is one of the arguments can "
                   "be returned as that plain class (not wrapped in "
                   "`Own[...]`); for a newly built result, move one of the "
                   "classes out of the cycle.")
        else:
            why = (f"The bodies of generic, `Fn`-typed, "
                   f"static-protocol-typed and `@cpp_template` "
                   f"{where_label}s (and of members of generic classes and "
                   f"`@overload` variants returning a protocol such as "
                   f"`Iterator[T]`) are compiled into every module that "
                   f"uses them, so their parameter and return types must be "
                   f"fully visible there -- which is not allowed across an "
                   f"import cycle. Pass the peer through a `Ptr[T]`, "
                   f"reference, or `@dynamic` "
                   f"protocol position, or move the {where_label} out "
                   f"of the cycle.")
        raise CompileError(
            f"Cyclic import: {pos_label} of {name_label} in "
            f"'{member}' is '{peer_name}' from '{peer_mod}' by "
            f"value. {why} Cycle: {cycle_repr}",
            member, compiled.path, lineno=lineno_n,
        )

    @staticmethod
    def _first_cycle_import_line(
        compiled: CompiledModule, cycle_members,
    ) -> int | None:
        """Source line of the first import in `compiled` that targets
        a cycle peer, used to pin completeness / facade reject
        diagnostics. None when the module has no such import (rare;
        falls back to file-level error)."""
        cycle_set = set(cycle_members)
        for stmt in compiled.ast.top_level_stmts or []:
            if isinstance(stmt, TpyImport) and stmt.module_name in cycle_set:
                return stmt.loc.line if stmt.loc else None
        return None

    def _reject_entry_module_in_cycle(self, members: list[str]) -> None:
        """The entry module is compiled as `__main__`, so a cycle peer
        naming its declarations would see a second identity for them;
        the program keeps the entry module outside every cycle."""
        entry = next((m for m in members
                      if (c := self.modules.get(m)) is not None
                      and c.is_entry_point), None)
        if entry is None:
            return
        importer, lineno = entry, None
        for name in members:
            if name == entry:
                continue
            lineno = self._first_cycle_import_line(self.modules[name], {entry})
            if lineno is not None:
                importer = name
                break
        else:
            lineno = self._first_cycle_import_line(self.modules[entry], {entry})
        raise CompileError(
            f"Cyclic import: module '{entry}' is the program's entry point "
            f"and cannot be part of an import cycle (imported here by "
            f"'{importer}'); move the shared declarations into a separate "
            f"module. Cycle: {' <-> '.join(members)}",
            importer, self.modules[importer].path, lineno=lineno,
        )

    def _reject_unsupported_cycle(self, component: list[str]) -> None:
        """Conservative reject gate for cycle members.

        The entry module may not be a member at all
        (`_reject_entry_module_in_cycle`). Three rejection categories
        for the rest:

        1. **Top-level statements not in the allowlist.** Cycle
           members must consist of declarations and imports only --
           any executable top-level code (calls, conditionals, loops,
           assignments other than empty `name: T` decls; see
           `is_module_declaration`) breaks the order-independent
           body-sema invariant. Native members are skipped: sema keeps
           a native module declaration-only.
        2. **C++ type-completeness cycles.** Tarjan SCC over the
           *resolved type-dependency graph* (by-value fields,
           value-types in containers / tuples / unions / Own /
           value-variants, concrete inheritance, value enum members,
           by-value cross-module function param/return where the
           function definition needs full layout). Any SCC there is
           rejected -- forward declarations alone do not provide the
           layout the C++ back-end needs.
        3. **Re-export facades** in cycles (`is_package_init`,
           native modules, implicit stdlib facade members).
           Their re-export semantics conflict with the simple decl-
           registration ordering used inside an SCC.

        v1 implementation: only category 1 + category 3 are checked
        here. Category 2 is enforced by the C++ build the user runs
        (a cycle through by-value fields produces a complete-type
        compile error). A future tightening can move category-2 into
        sema with a dedicated diagnostic; the design pre-decides the
        full position list.
        """
        # Self-loop ('a' imports 'a'): degenerate; the parser should
        # already prevent this, but treat defensively.
        members = sorted(component)
        # Category 3 (re-export facades cannot be cycle members) was
        # dropped in Phase 5 of the per-module attribute table refactor.
        # Universal re-export plus cycle-aware `using` suppression in
        # codegen lets package __init__ / native_module / implicit
        # stdlib facades sit inside cycles without breaking the C++
        # build. The order-independent body sema invariant is
        # protected by Category 1 below (no executable top-level code).
        self._reject_entry_module_in_cycle(members)
        # Category 1: top-level statements that run code
        # (`is_module_declaration` is the allowlist). The synthetic
        # `__name__` Final[str] is injected later (sub-phase 3); at this
        # discovery-time check we only see user-authored statements.
        for name in members:
            compiled = self.modules.get(name)
            # A native module runs nothing: sema rejects any of its
            # statements but imports, bare declarations and native_global.
            if compiled is None or compiled.ast.directives.native_module:
                continue
            for stmt in compiled.ast.top_level_stmts or []:
                if is_module_declaration(stmt):
                    continue
                cycle_repr = " <-> ".join(members)
                lineno_n = stmt.loc.line if stmt.loc else None
                raise CompileError(
                    f"Cyclic import members may only contain imports "
                    f"and bare type declarations at module level; "
                    f"found executable code in '{name}'. Move the "
                    f"statement into a function, or break the cycle. "
                    f"Cycle: {cycle_repr}",
                    name, compiled.path, lineno=lineno_n,
                )

    def _pre_populate_decl_exports(self, compiled: CompiledModule) -> None:
        """Mint skeleton RecordInfo / FunctionInfo / ProtocolInfo / enum
        NominalType objects from the parsed AST and stash them in
        `compiled.exports`. Runs once per module after type resolution
        and before any module's `_finalize_declarations`.

        The skeletons exist so peers' `bind_imports` can find a stable
        Python object for each cross-module imported name -- including
        between cycle members where neither module's full sema has
        completed when the other binds. Sub-phase 2/3 of
        `_finalize_declarations` sees the skeleton via
        `ctx.module_decl_exports` (set in `_finalize_declarations`) and
        mutates its fields in place rather than allocating a new object,
        so peer registries that captured a reference at bind-imports
        time stay live. An enum skeleton carries its full `EnumInfo` from
        the start, and a protocol skeleton its TypeDef, so a peer
        registering first reads them complete.
        """
        ast = compiled.ast
        if ast is None:
            return
        module_name = compiled.name
        public = public_module_name(module_name, ast.directives.cpp_namespace) or module_name
        # Records: skeletons carry just identity + type-params so cross-
        # module type references can find them; fields/methods/parents
        # fill in during sub-phase 2 via in-place mutation in
        # register_record (which adopts the skeleton via _adopt_skeleton).
        # Skip @builtin_type records (int32, float32, list, dict, ...) --
        # those already have authoritative TypeDef entries; pre-mining a
        # skeleton would pollute `_user_qname_index` via the implicit
        # stdlib registration loop and shadow the real RecordInfo at
        # conformance-check time.
        for record in ast.all_records():
            # A builtin stub's declared facts are latched here, before any
            # module's registration, so a method signature in an earlier
            # module (bytes.strip -> BytesView) reads them regardless of
            # module order.
            if record.builtin_type_key:
                latch_declared_native_flags(record.builtin_type_key, record)
            if record.builtin_type_key or record.enum_companion_of is not None:
                continue
            if record.name in compiled.exports.records:
                continue
            skel = RecordInfo(
                name=record.name,
                fields=[],
                module=public,
                defining_module=module_name,
                type_params=list(record.type_params) if record.type_params else [],
                type_param_kinds=(list(record.type_param_kinds)
                                  if record.type_param_kinds else []),
            )
            compiled.exports.records[record.name] = skel
            install_binding(
                compiled.module_attributes, record.name,
                SymbolKind.RECORD, skel,
            )
        # Protocols: skeleton carries identity. `register_protocol`
        # adopts it via `_adopt_skeleton` so peers' references see the
        # freshly-finalized methods / parents.
        # Also pre-attach the skeleton onto the TypeDef registry under
        # the canonical qname so the parser-level type resolver
        # (`type_resolver.py`'s `_resolve_registered_type`) can detect
        # this name as a protocol BEFORE its defining module's
        # register_protocol runs. Without this, cycle members that
        # import a peer protocol would see `is_protocol=False` on the
        # resolved NominalType (TypeDef.protocol still None at resolve
        # time) and method dispatch would fail.
        for protocol in ast.protocols:
            if protocol.name in compiled.exports.protocols:
                continue
            skel = ProtocolInfo(
                name=protocol.name,
                methods=[],
                type_params=list(protocol.type_params) if protocol.type_params else [],
                type_param_kinds=list(protocol.type_param_kinds),
                module=public,
                is_dynamic=protocol.is_dynamic,
                is_runtime_checkable=protocol.is_runtime_checkable,
            )
            compiled.exports.protocols[protocol.name] = skel
            attach_dynamic_type_def(
                f"{public}.{protocol.name}",
                TypeCategory.PROTOCOL,
                protocol=skel,
            )
            install_binding(
                compiled.module_attributes, protocol.name,
                protocol_kind_for(protocol.is_dynamic), skel,
            )
        # Enums: pre-mint the NominalType under the qname `register_enum`
        # uses and attach the enum's facts now, so a cycle peer registering
        # first sees the members, underlying type and value-type-ness
        # (field defaults, value-record fields, class macros). register_enum
        # validates and re-attaches the same facts.
        enum_module = None if compiled.is_entry_point else module_name
        for enum in ast.all_enums():
            if enum.name in compiled.exports.enums:
                continue
            qname = declared_qname(enum_module, enum.name, ast.directives.cpp_namespace)
            enum_nominal = NominalType(enum.name, type_args=(), _module_qname=qname)
            attach_enum_type_def(qname, enum_info_of_ast(enum, enum_module))
            compiled.exports.enums[enum.name] = enum_nominal
            install_binding(
                compiled.module_attributes, enum.name,
                SymbolKind.ENUM, enum_nominal,
            )
        # Functions: skeletons carry just `name` + a placeholder return
        # type; sub-phase 3 mutates in place. The empty params list is
        # fine -- peers only check that a name exists in
        # `module_info.functions[name]` during bind_imports; the
        # subsequent overload resolution in body sema reads the
        # then-mutated fields.
        for func in ast.functions:
            if func.is_overload_stub:
                # Stubs are grouped with their implementation in
                # `register_function_group`; don't pre-populate
                # individually -- the group is created together.
                continue
            if func.builtin_decorator_key:
                # `@builtin_decorator` markers register a fresh
                # FunctionInfo by design (decorator-key lookup, not
                # call resolution). They have no cross-module call
                # sites that would capture a skeleton at bind_imports.
                continue
            if func.name in compiled.exports.functions:
                continue
            fi_skel = FunctionInfo(
                name=func.name,
                params=[],
                return_type=VOID,
                qualified_name=f"{module_name}.{func.name}",
                originating_module=module_name,
            )
            fi_list = [fi_skel]
            compiled.exports.functions[func.name] = fi_list
            install_binding(
                compiled.module_attributes, func.name,
                SymbolKind.FUNCTION, fi_list,
            )

        # Snapshot identity of every skeleton we just minted, so
        # `_verify_skeleton_adoption` (called after the module's
        # declaration sub-phases finish) can confirm each registration
        # entrypoint adopted its skeleton in place via
        # `_adopt_skeleton`. Catches future drift if a new entrypoint
        # builds a fresh sema object instead of mutating the skeleton --
        # peer registries that captured the skeleton at bind_imports
        # time would otherwise see stale data.
        #
        # Enums are intentionally excluded: enum semantics route
        # through the qname-keyed TypeDef registry rather than
        # NominalType identity, so the skeleton NominalType is just
        # a name carrier and `register_enum` is free to allocate a
        # fresh instance.
        # The snapshot holds the skeleton OBJECTS, not their addresses: the
        # very event it exists to catch (a registration replacing the
        # skeleton) is also the event that frees it, and a recycled address
        # would make the `is` check below pass on a fresh object.
        compiled._skeleton_ids = _SkeletonSnapshot(
            records=dict(compiled.exports.records),
            protocols=dict(compiled.exports.protocols),
            # Record both the list and inner FI: register_overload_group
            # mutates the skeleton list in place (list identity preserved);
            # register_function builds a new list but adopts the inner FI
            # (inner FI identity preserved). Either is a valid adoption shape.
            functions={
                n: (lst, lst[0]) if lst else (None, None)
                for n, lst in compiled.exports.functions.items()
            },
        )

    def _populate_submodule_registry(self, compiled: CompiledModule) -> None:
        """Register submodule ModuleInfo + their records into the importer's
        parser.registry so the type resolver can look up `submod.X` qualified
        types and downstream codegen can render them with cross-module qnames.
        """
        resolver = compiled.ast.resolver
        if resolver is None:
            return
        parser_registry = resolver.registry
        for mod_name in compiled.ast.user_module_imports:
            if mod_name in parser_registry.modules:
                continue
            dep_compiled = self.modules.get(mod_name)
            if dep_compiled is None:
                continue
            module_info = self._exports_to_module_info(
                mod_name, dep_compiled.exports, dep_compiled)
            parser_registry.modules[mod_name] = module_info
            # Hoist visible records under their short name so the type
            # resolver finds `submod.X` without needing a side-effecting
            # registration during type resolution. Skip entries the source
            # module re-exported under a private alias (`from ..X import Y
            # as _Y`) -- the source's underscore prefix is its privacy
            # signal; hoisting would re-expose the canonical name `Y`.
            for short, rinfo in module_info.records.items():
                if short.startswith("_") and short != rinfo.name:
                    continue
                if parser_registry.get_record(short) is None:
                    parser_registry.register_record(rinfo, short)

    def definer_of(self, module: str, name: str,
                   taken: 'dict[Pair, list[Target | Pair]] | None' = None,
                   ) -> Target | None:
        """The definition attribute `name` of `module` is: the first module
        on the way whose own statements (or expansion) bind it, by its public
        name, with what kind of definition that is; a name of a module that
        is not compiled is its own. None when no module of the way has the
        name. The last star is searched first; one that leads back to where
        the search was gives nothing there. `taken` keeps the steps
        (`_taken_from`) of one completion."""
        taken = {} if taken is None else taken
        way: set[Pair] = set()
        open_reads: list[Target | Pair] = [(module, name)]
        while open_reads:
            read = open_reads.pop()
            if isinstance(read, Target):
                return read
            if read not in way:
                way.add(read)
                if read not in taken:
                    taken[read] = self._taken_from(*read)[::-1]
                open_reads += taken[read]
        return None

    def imported_target(self, target: Target,
                        definer: 'Callable[[str, str], Target | None] | None' = None) -> Target:
        """What an import of `target`, an attribute as it is spelled, binds:
        the definition of a class, enum or protocol, or a module; an alias or
        a value is still taken from the module spelled. `definer` answers for
        `definer_of`."""
        found = (definer or self.definer_of)(target.holder, target.name)
        if found is None or found.name is None or found.state is TargetState.TYPE:
            return found or target
        return replace(target, state=found.state)

    def _taken_from(self, module: str, name: str) -> 'list[Target | Pair]':
        """What may give attribute `name` of `module`, the one that does
        first: the definition the module itself holds, a module, or the
        attribute of another one an import or star takes."""
        # A macro is defined by its macro module, compiled or not.
        if self._macro_registry is not None and self._macro_registry.defines(module, name):
            return [Target(module, name, TargetState.TYPE, module)]
        compiled = self.modules.get(module)
        if compiled is None or compiled.ast is None or compiled.ast.resolver is None:
            return [Target(module, name, held_by=module)]
        sources = compiled.ast.resolver.chain.attribute_sources(name)
        if not sources:
            return ([Target(module, name, held_by=module)]
                    if self._exports_unstated(module, name) else [])
        if sources[-1].target is None:
            return [self._own_target(compiled, name, sources[-1].kind)]
        return [s.target if s.target.name is None else (s.target.holder, s.target.name)
                for s in reversed(sources)]

    @staticmethod
    def _exports_unstated(module: str, name: str) -> bool:
        """Whether implicit module `module` exports `name`, which no
        statement of it need bind: the parser provides some names itself
        (`typing.Optional`)."""
        return module in _IMPLICIT_MODULES and name in get_implicit_module_exports(module)

    @staticmethod
    def _own_target(compiled: 'CompiledModule', name: str, kind: OwnKind | None) -> Target:
        """The target naming `name`, which `compiled` itself defines."""
        public = _public_module_name_of(
            compiled.name, compiled.ast.directives.cpp_namespace) or compiled.name
        cell = compiled.module_attributes.get(name)
        state = _TARGET_STATES.get(
            cell.binding.kind if cell is not None and cell.binding.defining_module is None
            else kind, TargetState.RAW)
        stub = compiled.ast.resolver.chain.stubs.get(name)
        if stub is not None:
            # A stub is the builtin it declares, whichever module holds it.
            public = stub.module
        return Target(public, name, state, compiled.name)

    def lookup_attribute(self, module_qname: str, name: str) -> 'BindingCell | None':
        """Compiler-level entry point for module-attribute lookups.

        Returns the `BindingCell` for `name` in module `module_qname`,
        or None if either the module is unknown or the name has no
        binding. Pre-population guarantees local definitions are
        visible after `_pre_populate_decl_exports` runs; cross-module
        imports / re-exports populate during the dep's
        `_finalize_declarations` (and via Phase 5 cycle pre-population
        for cycle peers).

        Reader entry point added in Phase 2 of the per-module attribute
        table refactor.
        """
        compiled = self.modules.get(module_qname)
        if compiled is None:
            return None
        return compiled.module_attributes.get(name)

    def get_module(self, module_name: str) -> 'CompiledModule | None':
        """The compiled module by name: the registry shape the attribute-table
        walks (`symbol_binding.walk_attribute_chain`) read."""
        return self.modules.get(module_name)

    def _resolve_module_refs(self, compiled: CompiledModule) -> None:
        """Run the parser-output ref walker on `compiled.ast`.

        Thin wrapper around `parse.resolve_refs.resolve_refs` so the
        compilation phase order is legible inline in `_resolve_types_for_module`.
        """
        from tpyc.parse.resolve_refs import resolve_refs
        if compiled.ast.resolver is not None:
            compiled.ast.resolver.attach_module_tables(self, compiled.name)
            compiled.ast.resolver.attach_import_order(
                self.import_order.reader(compiled.name)
                if self.import_order is not None else None)
        try:
            resolve_refs(compiled.ast)
        except ParseError as e:
            raise CompileError(e.message, compiled.name, compiled.path, lineno=e.lineno)

    def _resolve_types_for_module(self, compiled: CompiledModule) -> None:
        """Register one module's submodules and resolve its
        TypeRefNodes, once its outer names are complete."""
        self._populate_submodule_registry(compiled)

        # A body reference that does not resolve yet stays as written: the strict walk over the
        # expanded bodies, when the import component closes, decides it
        # (`resolve_body_refs`), macro-added bodies included.
        self._resolve_module_refs(compiled)

    def _import_cycles(self) -> dict[str, list[str]]:
        """Each import-cycle member's cycle (its Tarjan SCC)."""
        return {member: component for component in self.compile_components
                if self._is_import_cycle(component)
                for member in component}

    def _is_import_cycle(self, component: list[str]) -> bool:
        """Whether an import component (a Tarjan SCC) is a cycle: several
        modules, or one importing itself."""
        return (len(component) > 1
                or component[0] in self._import_succ.get(component[0], []))

    def _close_component(self, component: list[str]) -> None:
        """Close an import component (a singleton too) once every member
        registered its declarations, then refresh every member's exports."""
        members = [self.modules[name] for name in component]
        # Dependency completion: a module a member imports outside the
        # component is fully analyzed -- in the implicit-stdlib front, at
        # least closed (the front's bodies run after its last close).
        inside = set(component)
        for compiled in members:
            for dep in self._import_succ[compiled.name]:
                dep_compiled = self.modules[dep]
                if dep in inside:
                    continue
                if compiled.name in self._front_modules and dep in self._front_modules:
                    assert dep in self._closed_modules, (compiled.name, dep)
                else:
                    assert (dep_compiled.analyzer is not None
                            and dep_compiled.analyzer.ctx.completed_phase
                            == PHASE_PHASE2_FIXPOINT), (compiled.name, dep)
        peers = (frozenset(component) if self._is_import_cycle(component)
                 else frozenset())

        @contextlib.contextmanager
        def member_scope(i: int) -> Iterator[None]:
            self.facts.cycle_peers = peers - {members[i].name}
            try:
                with self._errors_attributed_to(members[i]):
                    yield
            finally:
                self.facts.cycle_peers = frozenset()

        close_component(
            [(compiled.analyzer, compiled.ast) for compiled in members],
            member_scope)
        self._closed_modules.update(component)
        for compiled in members:
            self._add_expanded_exports(compiled, compiled.analyzer)
            info = self._exports_to_module_info(compiled.name, compiled.exports,
                                                compiled)
            # A cycle peer reads this member's builder-emitted records by
            # qualified name in its bodies, which run after this refresh.
            for peer in members:
                peer.analyzer.registry.register_module(info)

    def _finalize_declarations(self, compiled: CompiledModule, *,
                               resolve_defaults: bool = True
                               ) -> SemanticAnalyzer:
        """Create the analyzer for `compiled`, register dep
        ModuleInfo, and run the three declaration-time sub-phases
        (`bind_imports`, `register_records_and_protocols`,
        `register_signatures`). Returns the analyzer so a subsequent
        body-sema pass can consume it. `resolve_defaults` False defers an
        import cycle's field and parameter defaults to the component's
        close (`close_component`).

        `_analyze_layer` runs one import component at a time: every
        member's `_finalize_declarations`, then the component's close, then
        its bodies -- so by the time a member's body sema starts, every
        cycle peer's declarations are finalized and visible through
        `_shared_modules`, and every module it imports from outside its
        component is fully analyzed. A cycle peer's bodies may still be
        pending when the first member starts its bodies.
        """
        # Create analyzer
        analyzer = SemanticAnalyzer(default_int_type=self.default_int_type,
                                    shared_modules=self._shared_modules)
        analyzer.ctx.macro_registry = self._macro_registry
        analyzer.ctx.allow_top_level_error_unwrap = self.allow_top_level_error_unwrap
        if self.facts.log is not None:
            self.facts.log.contexts[compiled.name] = analyzer.ctx
        # Hand the pre-populated exports to the analyzer so the
        # registration paths can adopt skeleton objects from peers'
        # shared dict instead of allocating new ones (see
        # `_pre_populate_decl_exports`).
        analyzer.ctx.module_decl_exports = compiled.exports
        # Per-module attribute table (Phase 1). Aliased into the ctx so
        # registration paths and `_register_user_module_import` can
        # install bindings as they run; the canonical store lives on
        # the CompiledModule. See docs/MUTUAL_IMPORTS_DESIGN.md.
        analyzer.ctx.module_attributes = compiled.module_attributes
        analyzer.ctx.import_view = (self.import_order.reader(compiled.name)
                                    if self.import_order is not None else None)

        # Register already-analyzed user modules in this analyzer's registry
        # This must happen before analyze() so _register_user_module_import can find them
        # Also register transitive dependencies so types referenced in method signatures
        # (e.g. iterator types) are visible even when not explicitly imported.
        # Skip implicit stdlib modules here -- they're handled separately below
        # with full protocol registration (including cpp_concept marker protocols).
        implicit_set = self._implicit_stdlib_set()
        registered: set[str] = set()
        queue = list(compiled.ast.user_module_imports)
        while queue:
            dep_name = queue.pop()
            if dep_name in registered or dep_name not in self.modules:
                continue
            registered.add(dep_name)
            if dep_name in implicit_set:
                continue
            dep_compiled = self.modules[dep_name]
            module_info = self._exports_to_module_info(dep_name, dep_compiled.exports, dep_compiled)
            analyzer.registry.register_module(module_info)
            # Register .py-defined protocols so resolve_type can find them
            # for qualified access (e.g. typing.Sized via bare `import typing`).
            for proto in module_info.protocols.values():
                if not proto.cpp_concept:
                    analyzer.registry.register_protocol(proto)
            self._index_builtin_type_records(module_info, analyzer)
            # Enqueue transitive dependencies
            for transitive in self.modules[dep_name].ast.user_module_imports:
                if transitive not in registered:
                    queue.append(transitive)

        # Register implicit stdlib modules (typing, tpy, and their submodules) --
        # their protocols are needed for builtin type-checking, and their
        # functions/types need to be available for import.
        # Always process these even if already seen in the user deps loop above,
        # because that loop filters out cpp_concept protocols (marker protocols
        # like Default, ValueType, etc.) which the implicit stdlib loop must register.
        for implicit_mod in implicit_set:
            if implicit_mod in self.modules:
                dep_compiled = self.modules[implicit_mod]
                module_info = self._exports_to_module_info(implicit_mod, dep_compiled.exports, dep_compiled)
                analyzer.registry.register_module(module_info)
                for proto in module_info.protocols.values():
                    analyzer.registry.register_protocol(proto)
                self._index_builtin_type_records(module_info, analyzer)
                # Only auto-inject records whose public module is a
                # top-level implicit-stdlib root (`tpy` / `builtins` /
                # `typing`); records nested under explicit submodules
                # like `tpy.mem.UninitArrayStorage` require an explicit
                # `from tpy.mem import ...` to become visible. Pass the
                # source's short name so a private re-export (`from ..X
                # import Y as _Y`) doesn't re-expose the canonical name.
                for short, record in module_info.records.items():
                    if record.builtin_type_key:
                        continue
                    if record.module not in self._IMPLICIT_STDLIB:
                        continue
                    analyzer.registry.register_record(record, short)

        # Set module name for __name__
        module_name = "__main__" if compiled.is_entry_point else compiled.name

        # Run the three declaration-time sub-phases. Body sema (sub-phases 4
        # and 5) is deferred to `_analyze_layer`'s component loop.
        try:
            analyzer.bind_imports(compiled.ast, module_name=module_name,
                                  cpp_module_name=compiled.name)
            analyzer.register_records_and_protocols(compiled.ast)
            analyzer.register_signatures(compiled.ast,
                                         resolve_defaults=resolve_defaults)
        except SemanticError as e:
            if e.filename is None and not compiled.is_entry_point:
                e.filename = os.path.relpath(compiled.path)
            raise

        # Store analyzer for codegen and for the subsequent body-sema pass.
        compiled.analyzer = analyzer
        # Populate declaration exports right after sub-phases 1-3 so peer
        # modules' canonicalization can see authoritative records /
        # protocols / enums / functions / type_aliases / annotated
        # variables / decl re-exports before the component closes.
        # `_close_component` refreshes them after the expansion.
        self._extract_declaration_exports(compiled, analyzer)
        self._verify_skeleton_adoption(compiled)
        # The importers register this module too, but one no layer-mate
        # imports would otherwise be missing from the shared table when its
        # own bodies compute what they reach.
        analyzer.registry.register_module(
            self._exports_to_module_info(compiled.name, compiled.exports, compiled))
        return analyzer

    @staticmethod
    def _verify_skeleton_adoption(compiled: CompiledModule) -> None:
        """Assert that every pre-populated skeleton in
        `compiled.exports` was adopted in place by its registration
        entrypoint. Bug-prevention check for the
        `_adopt_skeleton(skeleton, full)` invariant: peer registries
        that captured a skeleton reference during `bind_imports` will
        only see freshly-finalized data if the registration site
        mutated the skeleton in place rather than allocating a fresh
        sema object. Catches future drift when a new registration
        path is added.

        Identity rules per entry kind:

        * Records / protocols: object identity is preserved
          (`register_record` / `register_protocol` adopt the skeleton
          object directly).
        * Functions: `register_overload_group` mutates the skeleton
          *list* in place (list identity preserved), while
          `register_function` builds a fresh list but adopts the
          skeleton's inner `FunctionInfo` (inner FI identity
          preserved). Either shape is valid.

        Enums are excluded: enum semantics route through the
        qname-keyed TypeDef registry rather than NominalType
        identity, so the skeleton NominalType is just a name carrier
        and `register_enum` is free to allocate a fresh instance.
        """
        snap = compiled._skeleton_ids
        if snap is None:
            return
        mod = compiled.name
        # Records and protocols share the same identity rule: the
        # skeleton object is mutated in place by `_adopt_skeleton`,
        # so the export entry must remain the same object. Walk both
        # against `compiled.exports.records` / `.protocols`.
        for kind, skeleton_ids, exports_dict in (
            ("record", snap.records, compiled.exports.records),
            ("protocol", snap.protocols, compiled.exports.protocols),
        ):
            for name, skel in skeleton_ids.items():
                cur = exports_dict.get(name)
                if cur is None:
                    continue  # name was deleted (e.g. macro removed it)
                assert cur is skel, (
                    f"skeleton-adoption invariant violated: {kind} "
                    f"'{name}' in module '{mod}' has a fresh "
                    f"identity. `register_{kind}` must adopt the "
                    f"pre-populated skeleton via `_adopt_skeleton`; "
                    f"otherwise peer registries that bound the "
                    f"skeleton at bind_imports time will see stale "
                    f"placeholder data."
                )
        # Functions accept either valid adoption shape: list mutated
        # in place (overload-group path) or inner FI preserved
        # (register_function path). Note this is a coarse check --
        # if a regression swapped the list for an unrelated list
        # whose [0] happens to be the original FI identity by
        # coincidence, this would still pass. Low-risk in practice.
        for name, (skel_list, skel_fi) in snap.functions.items():
            cur = compiled.exports.functions.get(name)
            # `(None, None)` is the sentinel for an empty skeleton list,
            # which the snapshot type admits but pre-populate never
            # produces (every minted skeleton is `[FunctionInfo(...)]`).
            # Defensive skip; unreachable in practice today.
            if cur is None or skel_list is None:
                continue
            if cur is skel_list:
                continue
            if cur and cur[0] is skel_fi:
                continue
            raise AssertionError(
                f"skeleton-adoption invariant violated: function "
                f"'{name}' in module '{mod}' has neither the "
                f"pre-populated list identity nor the pre-populated "
                f"inner FunctionInfo identity. Either `register_function` "
                f"failed to adopt the skeleton FI via `_adopt_skeleton`, "
                f"or `register_overload_group` failed to mutate the "
                f"skeleton list in place. Peer registries that bound "
                f"the skeleton at bind_imports time will see stale "
                f"placeholder params / VOID return."
            )
        # Snapshot served its purpose; clear so the dict doesn't
        # outlive the sema-phase window.
        compiled._skeleton_ids = None

    @contextlib.contextmanager
    def _errors_attributed_to(self, compiled: CompiledModule) -> Iterator[None]:
        try:
            yield
        except (SemanticError, CodeGenError) as e:
            if compiled.analyzer is not None:
                e.message, e.loc = compiled.analyzer.name_allocator.shown(
                    e.message, e.loc)
            if (e.filename is None and compiled.path is not None
                    and not compiled.is_entry_point):
                e.filename = os.path.relpath(compiled.path)
            raise

    def _add_reached_exports(self, compiled: CompiledModule) -> None:
        analyzer = compiled.analyzer
        assert analyzer is not None
        module_name = "__main__" if compiled.is_entry_point else compiled.name

        # Emit warnings for shadowed builtins imported by this module.
        # Skip hybrid modules (builtin supplements a .py module).
        for shadowed_name, importers in self.shadowed_builtins.items():
            if shadowed_name in self.modules:
                continue
            for importing_module, lineno in importers:
                if importing_module == compiled.name:
                    analyzer.ctx.diagnostics.append(Diagnostic(
                        DiagnosticLevel.WARNING,
                        f"import '{shadowed_name}' shadows builtin module",
                        SourceLocation(lineno or 0, 0)
                    ))

        # Every other export is published when the component closes
        # (`_add_expanded_exports`); what the bodies add is the `reached`
        # set (computed below from the fully-analyzed AST).

        # Compute reached external symbols for include propagation. Stored
        # on analyzer.ctx for codegen and on compiled.exports so downstream
        # modules' _exports_to_module_info can carry it on ModuleInfo.
        reached = compute_reached_symbols(
            compiled.ast, analyzer, module_name,
            self._cycle_peers.get(compiled.name, frozenset()))
        analyzer.ctx.reached = reached
        compiled.exports.reached = reached

        # Refresh this module's entry in `_shared_modules` with the now-
        # complete ModuleInfo (including body-level variables / final
        # markers / reached set). Peer analyzers in the same compilation
        # share the dict (see SemanticAnalyzer.__init__), so every later
        # component's body sema sees the fully-populated entry. The
        # declarations-pass setup loops only
        # ever construct ModuleInfo from a peer's *declaration* exports;
        # without this refresh, body sema would read a stale partial entry.
        analyzer.registry.register_module(
            self._exports_to_module_info(compiled.name, compiled.exports, compiled)
        )

    def _extract_declaration_exports(
        self, compiled: CompiledModule, analyzer: SemanticAnalyzer,
    ) -> None:
        """Extract declaration-level exports (no body sema required).

        Populates `compiled.exports` with everything that's known after the
        three declaration sub-phases (`bind_imports`,
        `register_records_and_protocols`, `register_signatures`):
        functions, records, protocols, enums, type_aliases, the annotated
        globals and the recursive-union name set, plus their re-export
        entries (which depend only on the analyzer's import-binding tables
        and the registry indexes -- both populated by sub-phase 1+2).

        Idempotent: it runs after `_finalize_declarations`, so cycle peers
        canonicalizing through `compiled.exports.{records,protocols,enums}`
        see authoritative entries before the component closes, and again
        when it closes (`_add_expanded_exports`).
        """
        exports = compiled.exports
        # Universal re-export: every module exposes its imports as
        # module attributes, matching CPython semantics. Cycle peers
        # also re-export; codegen emits cycle-aware suppression for
        # `using` lines whose target sits in the same SCC and isn't
        # forward-declarable in `<peer>_fwd.hpp`.
        can_reexport = True

        # Export all user-defined functions
        exported_funcs: set[str] = set()
        for func in compiled.ast.functions:
            # A genexpr's function is nothing a module can import, wherever
            # the expression was written.
            if func.is_overload_stub or func.is_genexpr:
                continue
            func_infos = analyzer.registry.get_function(func.name)
            if func_infos:
                exports.functions[func.name] = func_infos
                exported_funcs.add(func.name)

        # Export @native overload groups (all stubs, no implementation)
        for func in compiled.ast.functions:
            if func.is_overload_stub and func.name not in exported_funcs:
                func_infos = analyzer.registry.get_function(func.name)
                if func_infos:
                    exports.functions[func.name] = func_infos
                    exported_funcs.add(func.name)

        # Export all user-defined records (including nested). An enum's
        # companion is not a name: importers reach it through the enum.
        for record in compiled.ast.all_records():
            if record.enum_companion_of is not None:
                continue
            record_info = analyzer.registry.get_record(record.name)
            if record_info:
                exports.records[record.name] = record_info

        # Re-export imported records from user modules. Iterate the registry
        # and filter by imported_record_qualification (cross-module, non-builtin).
        # For aliased imports (`from X import P as MyP`) the record is registered
        # under both local and canonical names; skip the canonical-name duplicate
        # when an alias entry exists so re-export matches CPython `from` semantics.
        if can_reexport:
            aliased_record_ids = {
                id(rinfo) for ln, rinfo in analyzer.registry.records.items()
                if ln != rinfo.name
            }
            for local_name, record_info in analyzer.registry.records.items():
                if local_name == record_info.name and id(record_info) in aliased_record_ids:
                    continue
                qual = analyzer.registry.imported_record_qualification(
                    local_name, analyzer.ctx.module_name)
                if qual is None:
                    continue
                source_module, original_name = qual
                if local_name in exports.records:
                    continue
                module_info = analyzer.registry.get_module(source_module)
                if module_info and original_name in module_info.records:
                    exports.records[local_name] = module_info.records[original_name]

        # Export all user-defined protocols
        for protocol in compiled.ast.protocols:
            protocol_info = analyzer.registry.scan_by_short_name(protocol.name)
            if protocol_info:
                exports.protocols[protocol.name] = protocol_info

        # Re-export imported functions and protocols from user modules.
        # The attribute table's FUNCTION / PROTOCOL_* cells (with
        # `defining_module != None`) carry the per-kind info object
        # directly. Special-handling function stubs stay in the list --
        # callers check the flag on the info objects themselves.
        if can_reexport:
            for local_name, cell in compiled.module_attributes.items():
                bd = cell.binding
                if bd.defining_module is None:
                    continue
                if bd.kind == SymbolKind.FUNCTION:
                    if local_name in exports.functions:
                        continue
                    func_infos = bd.info if isinstance(bd.info, list) else None
                    if not func_infos:
                        src_info = analyzer.registry.get_module(bd.defining_module)
                        if src_info is not None:
                            func_infos = src_info.functions.get(bd.canonical_name)
                    if func_infos:
                        exports.functions[local_name] = func_infos
                elif bd.kind in (SymbolKind.PROTOCOL_STATIC,
                                 SymbolKind.PROTOCOL_DYNAMIC):
                    if local_name in exports.protocols:
                        continue
                    pinfo = bd.info
                    if pinfo is None:
                        src_info = analyzer.registry.get_module(bd.defining_module)
                        if src_info is not None:
                            pinfo = src_info.protocols.get(bd.canonical_name)
                    if pinfo is not None:
                        exports.protocols[local_name] = pinfo

        # Export all user-defined enums (including nested)
        for enum in compiled.ast.all_enums():
            enum_type = analyzer.registry.get_enum(enum.name)
            if enum_type:
                exports.enums[enum.name] = enum_type

        # Re-export imported enums from user modules (same aliasing treatment
        # as records above).
        if can_reexport:
            aliased_enum_ids = {
                id(et) for ln, et in analyzer.registry.enums.items()
                if ln != et.name
            }
            for local_name, enum_type in analyzer.registry.enums.items():
                if local_name == enum_type.name and id(enum_type) in aliased_enum_ids:
                    continue
                qual = analyzer.registry.imported_enum_qualification(
                    local_name, analyzer.ctx.module_name)
                if qual is None:
                    continue
                source_module, original_name = qual
                if local_name in exports.enums:
                    continue
                module_info = analyzer.registry.get_module(source_module)
                if module_info and original_name in module_info.enums:
                    exports.enums[local_name] = module_info.enums[original_name]

        # Export type aliases
        public = analyzer.ctx.module_name
        renamed: list[TypeAliasInfo] = []
        for name, entry in compiled.ast.type_aliases.items():
            typ = entry[0]
            decl = self.own_alias_decl(public, name)
            assert decl is not None, f"alias '{name}' was not published"
            target = getattr(decl.body, "denotes", None)
            if (name in compiled.ast.recursive_union_names
                    and target is not None and target is not decl
                    and target.decl_module == decl.decl_module):
                renamed.append(target)
            decl.body = typ
            decl.is_recursive = name in compiled.ast.recursive_union_names
            exports.type_aliases[name] = decl
        # The detector names one alias per member set; a rename it named
        # (`type Public = Expr`) stands for the declaration it renames,
        # which is recursive too.
        for target in renamed:
            target.is_recursive = True
        exports.recursive_union_names = set(compiled.ast.recursive_union_names)
        # The annotated globals `register_globals` declared: a cycle peer
        # imports them before this module's statements are analyzed.
        self._extract_variable_exports(compiled, analyzer)

    def _add_expanded_exports(
        self, compiled: CompiledModule, analyzer: SemanticAnalyzer,
    ) -> None:
        """Refresh the exports once the module's component is closed: the
        declarations expansion emitted (builder traces -- module declarations
        like any written one), the globals its statements bind, and a binding
        for every exported name."""
        self._extract_declaration_exports(compiled, analyzer)
        # Per-module attribute table: backfill any entries the
        # registration paths missed (e.g. macro-emitted records, untyped
        # globals registered during body sema).
        self._backfill_module_attributes(compiled)

    def _extract_variable_exports(
        self, compiled: CompiledModule, analyzer: SemanticAnalyzer,
    ) -> None:
        """Export every global in the module's global scope, with its
        Final markers."""
        exports = compiled.exports
        # Mirrors `_extract_declaration_exports`: universal re-export.
        can_reexport = True

        # Export global variables (from top-level statements)
        # These are tracked in the global scope, but we must exclude imported variables
        # UNLESS they were redefined at the top level (in top_level_decls)
        # Exception: package __init__.py files and stdlib facade modules
        # (see can_reexport above) can re-export imports.
        # Imported-variable names that currently resolve as imports
        # (the cell carries kind=VARIABLE and a defining_module). After
        # a top-level shadow, the cell is re-bound to local, so this set
        # naturally subsumes the legacy `name not in top_level_decls`
        # guard against re-exporting a shadowed import.
        table = compiled.module_attributes
        for name, var_type in analyzer.global_scope.all().items():
            if name == "__name__":  # Don't export synthetic __name__
                continue
            cell = table.get(name)
            is_reexport = (cell is not None
                           and cell.binding.kind == SymbolKind.VARIABLE
                           and cell.binding.defining_module is not None)
            if is_reexport:
                if not can_reexport:
                    continue
                # Binding's defining_module is the chain-flattened
                # ultimate definer; read it for the Final propagation
                # check below.
                source_module = cell.binding.defining_module
                original_name = cell.binding.canonical_name
            exports.variables[name] = var_type
            if name in analyzer.ctx.final_globals:
                exports.final_variables.add(name)
                if name in analyzer.ctx.runtime_finals:
                    exports.runtime_final_variables.add(name)
                binding = analyzer.ctx.global_ns.lookup(name)
                decl = binding.constant if binding is not None else None
                if decl is not None and is_published(decl, ConstantDecl.folded_value):
                    exports.final_values[name] = decl.folded_value
            elif is_reexport:
                # Re-exported names are never in final_globals (only locally
                # declared Finals are); look through to the source module so
                # downstream sees the original Final marker.
                src_info = analyzer.ctx.registry.get_module(source_module)
                src_var = src_info.variables.get(original_name) if src_info else None
                if src_var is not None and src_var.is_final:
                    exports.final_variables.add(name)
                    if src_var.runtime_final:
                        exports.runtime_final_variables.add(name)
                    if is_published(src_var, ModuleVarInfo.final_value):
                        exports.final_values[name] = src_var.final_value

    def _pre_populate_reexport_bindings(self, component: list[str]) -> None:
        """Install the attribute cell of every name `component`'s members
        import, so a cycle peer's `bind_imports`, which may run before the
        relay's own, finds it. The cell is the source's, or, for a peer that
        only relays the name, its definer's."""
        for compiled in (self.modules[name] for name in component):
            if compiled.ast is None:
                continue
            table = compiled.module_attributes
            for source, names in compiled.ast.imports.items():
                if source not in self.modules:
                    continue
                for original, local in names:
                    if local in table:
                        continue
                    module = source
                    cell = self.modules[source].module_attributes.get(original)
                    relayed = cell is None
                    if relayed:
                        definer = self.definer_of(source, original)
                        if definer is None or definer.name is None:
                            continue
                        module = definer.holder
                        if module not in self.modules:
                            continue
                        cell = self.modules[module].module_attributes.get(definer.name)
                    if cell is None:
                        continue
                    bound = cell.binding
                    # An alias is bound only from its declarer.
                    if (reexported_alias(bound) is not None
                            or relayed and binding_alias_decl(bound) is not None):
                        continue
                    install_binding(
                        table, local, bound.kind, bound.info,
                        defining_module=bound.defining_module or module,
                        canonical_name=bound.canonical_name)

    def _complete_chains(self, members: 'list[CompiledModule]') -> None:
        """Complete the outer-name chains of an import component: each
        member's own names as its statements bind them, what each star import
        brings, the definition every imported name is; then hand each star's
        visible names to the import tables sema reads."""
        chains = {m.name: m.ast.resolver.chain for m in members
                  if m.ast is not None and m.ast.resolver is not None}
        for m in members:
            if m.name in chains:
                chains[m.name].run = self.import_run.space(m.name)
            if m.name in chains and m.ast.run_statements:
                chains[m.name].bindings = written_bindings(m.ast)

        def names_of(module: str) -> set[str]:
            src = self.modules.get(module)
            if src is None or src.ast is None or src.ast.resolver is None:
                return set()
            chain = src.ast.resolver.chain
            return chain.own_names() if module in chains else chain.attribute_names()

        def exportable(module: str, name: str) -> bool:
            src = self.modules[module]
            cell = src.module_attributes.get(name)
            return star_exportable(name, src.ast.module_all,
                                   cell.binding if cell is not None else None)

        spread_star_names(
            [(name, star) for name, chain in chains.items() for star in chain.stars],
            names_of, exportable)

        taken: dict[Pair, list[Target | Pair]] = {}
        definer = cache(partial(self.definer_of, taken=taken))
        supplied: list[tuple[OuterNames, dict[str, Target], str, Target | None]] = []
        for module, chain in chains.items():
            bound = [m for r in self.modules[module].ast.import_records for m in r.modules]
            roots = ({dotted.split(".")[0] for dotted, alias in bound if not alias}
                     - {alias or dotted for dotted, alias in bound})
            supplied += [(chain, chain.imports, name, self.imported_target(target, definer)
                          if target.name is not None else target)
                         for name, target in chain.imports.items()
                         if target.name is not None or name in roots]
            supplied += [(chain, star.star_names, name, definer(star.from_module, name))
                         for star in chain.stars for name in star.star_names
                         if star.star_names[name].name is not None]
        # A search reads the names as spelled, so none is replaced before all
        # are found.
        for chain, layer, name, found in supplied:
            if found is None:
                continue
            # A module that a star, a from-import or the root of `import a.b`
            # supplies gives way to the module's own binding, a loop's too.
            layer[name] = replace(found, gives_way=(
                found.name is None and chain.bindings is not None
                and chain.bindings.held_binding(name) is not None))
        for m in members:
            if m.name not in chains:
                continue
            chain = chains[m.name]
            means = {name: chain.read_stated(name)
                     for name in {n for star in chain.stars for n in star.star_names}}
            for star in chain.stars:
                for name in star.star_names:
                    found = means[name]
                    if found is None:
                        continue
                    if found.layer is Layer.STAR:
                        self._bind_star_alias_of(m, star, name)
                    if found.star is star:
                        self._import_star_name(m, star, name)
            try:
                for call in chain.open_calls:
                    call.settle(chain)
            except ParseError as e:
                raise CompileError(e.message, m.name, m.path, lineno=e.lineno)
        for m in members:
            if m.name in chains:
                self._check_imported_names(m)
                self._check_parse_reads(m)

    def _check_imported_names(self, compiled: 'CompiledModule') -> None:
        """Refuse `from m import x` where nothing in `m` binds `x`."""
        for record in compiled.ast.import_records:
            for original, _local in record.names:
                if not self.holds_name(record.from_module, original):
                    raise SemanticError(
                        f"'{original}' not found in module '{record.from_module}'", record.loc,
                        None if compiled.is_entry_point else os.path.relpath(compiled.path))

    def holds_name(self, module: str, name: str) -> bool:
        """Whether module `module` has an attribute `name`, a submodule
        included. True for a module that is not compiled, whose names are
        not known."""
        source = self.modules.get(module)
        if source is None or source.ast.resolver is None:
            return True
        return (source.ast.resolver.chain.attribute(name) is not None
                or self._exports_unstated(module, name)
                or (run := self.import_run.space(module)) is not None
                and run.submodule(name) is not None
                or (self._macro_registry is not None
                    and self._macro_registry.defines(module, name)))

    def names_class(self, module: str, name: str) -> bool:
        """Whether attribute `name` of module `module` is a class, enum or
        protocol, as far as its modules are analyzed."""
        found = self.definer_of(module, name)
        return found is not None and found.state is TargetState.TYPE

    def _check_parse_reads(self, compiled: 'CompiledModule') -> None:
        """Ask every name read while the module was parsed again, now that its
        chain is complete, and refuse one that means something else."""
        chain = compiled.ast.resolver.chain
        for read in chain.parse_reads:
            if (isinstance(read, ParseRead) and read.within is not None
                    and not read.within()):
                continue
            for name in read.arms if isinstance(read, UnionRead) else (read,):
                if name.answer is None and name.module is None and name is read:
                    # The type resolver asks of a type position's names.
                    continue
                self.settle_read(compiled.name, compiled.name, name.name,
                                 name.loc or chain.bindings.statements[name.index].loc, name.in_body)
                if (name.module is not None
                        and (held := self.import_run.space(compiled.name).submodule(name.name))
                        not in (None, name.module)):
                    self._refuse_unsettled(compiled.name, self._read_line(chain, name), name.name,
                                           f"module '{held}'", f"module '{name.module}'")
            refused = (self._misparsed_union(compiled.ast.resolver, read)
                       if isinstance(read, UnionRead)
                       else self._taken_over_read(compiled.name, chain, read)
                       if read.forms is None
                       else self._misparsed_read(chain, read))
            if refused is not None:
                message, line = refused
                raise CompileError(message, compiled.name, compiled.path, lineno=line)

    @staticmethod
    def _read_line(chain: OuterNames, read: ParseRead) -> int:
        return (read.loc or chain.bindings.statements[read.index].loc).line

    def _taken_over_read(self, module: str, chain: OuterNames,
                         read: ParseRead) -> tuple[str, int] | None:
        """Why the type position `read` is refused: the statements above it
        bind the name to something else than the module's one meaning of it,
        which a later statement gives. None for a name nothing above binds, a
        forward reference, and for a statement naming itself."""
        meant = chain.lookup(read.name)
        if meant is None or meant.layer is Layer.BUILTIN:
            return None
        above = chain.lookup(read.name, above=read.index)
        if (above is None or self._same_outer(module, read.name, above, meant)
                or meant.row is None or meant.row.index <= read.index):
            return None
        parts = [f"'{read.name}' is read here as {self._outer_text(above)}, but "
                 f"{self._binding_text(meant)}"]
        # An import moved below another of the name would still rebind it, and
        # one between the two would rebind the moved line's; a star is written
        # for its other names too.
        between = chain.lookup(read.name, above=meant.row.index)
        if (meant.star is None and self._may_name_type(meant)
                and self._same_outer(module, read.name, above, between)
                and (above.layer is Layer.BUILTIN or meant.layer is Layer.OWN)):
            parts.append(f"for {self._outer_text(meant)}, move that line above")
        return "; ".join(parts), self._read_line(chain, read)

    def _misparsed_read(self, chain: OuterNames,
                        read: ParseRead) -> tuple[str, int] | None:
        """Why `read`, whose answer chose a node's form, is refused: the
        name means something the parser did not know -- a user star's, a loop
        target, or, in a function body, a binding below it."""
        found = chain.lookup(read.name) if read.in_body else None
        if found is None or (found.kind is not None and not found.kind.names_type):
            # A variable the module binds below a body does not change the
            # body's type positions, whatever the wrapper.
            found = chain.lookup(read.name, above=read.index)
        if found is None or read.answer_of(found.pair) == read.answer:
            return None
        if read.answer is not None:
            # The complete chain names the definer, the parser the import.
            if found.target is not None and self._same_target(Target(*read.answer), found.target):
                return None
        elif found.pair is not None:
            # `Box[T]` is the same node whichever generic class `Box` is.
            td = _get_type_def(".".join(found.pair))
            if td is not None and td.param_names:
                return None
        return self._misparsed_text(chain, read, found)

    def _misparsed_union(self, resolver: 'TypeResolver',
                         read: UnionRead) -> tuple[str, int] | None:
        """Why the `|` statement `read` is refused: an arm that is a value
        makes it a value, else one that is a type an alias, and the parser
        took it for the other. An arm the resolver refuses with the advice to
        write its own union as a `type` is left to it."""
        chain = resolver.chain
        arms = [(arm, found) for arm in read.arms
                if (found := chain.lookup(arm.name, above=arm.index)) is not None]
        value = next(((replace(arm, answer=None), found) for arm, found in arms
                     if not self._may_name_type(found)
                     and not resolver.type_statement_advice(arm.name)), None)
        if read.is_alias:
            return self._misparsed_text(chain, *value) if value is not None else None
        form = next((a for a in arms if a[1].pair in a[0].forms), None)
        return (self._misparsed_text(chain, *form)
                if form is not None and value is None else None)

    def _misparsed_text(self, chain: OuterNames, read: ParseRead,
                        found: OuterName) -> tuple[str, int] | None:
        """The refusal, with its line, of `read`, which means `found`."""
        if found.layer is Layer.BUILTIN:
            return None
        line = self._read_line(chain, read)
        if not self._may_name_type(found) and read.answer is None:
            return (f"'{read.name}' on line {line} is read as a type, but "
                    f"{self._binding_text(found)}"), line
        if read.answer is not None:
            return (f"'{read.name}' on line {line} is read as '{'.'.join(read.answer)}', but "
                    f"{self._binding_text(found)}"), line
        module, name = found.pair
        own = chain.lookup(read.name)
        if own.layer is Layer.OWN:
            return (f"'{read.name}' on line {line} is {self._outer_text(found)}, but "
                    f"{self._binding_text(own)} in this module, which TPy reads instead"), line
        if found.layer is not Layer.STAR:
            return None
        renamed = f" as {read.name}" if name != read.name else ""
        advice = (f"; write 'from {module} import {name}{renamed}'"
                  if self.holds_name(module, name) else "")
        return (f"'{read.name}' is bound by {self._star_text(found.star)}, which TPy "
                f"reads after it has parsed this module{advice}"), line

    def _same_outer(self, module: str, name: str, a: OuterName, b: OuterName) -> bool:
        """Whether two answers for `name` in `module` are the same object. A
        star may bring the module's own definition back."""
        own = Target(module, name)
        return self._same_target(a.target or own, b.target or own)

    def _same_target(self, a: Target, b: Target) -> bool:
        x, y = (t if t.name is None else self.definer_of(t.holder, t.name) or t for t in (a, b))
        return x.same(y)

    def _may_name_type(self, found: OuterName) -> bool:
        """Whether `found` is not known to be a value."""
        if found.pair is None:
            return found.kind is not None and found.kind.names_type
        if found.pair in _WRAPPERS:
            # `readonly` is a decorator as well as a type form.
            return True
        definer = self.definer_of(found.target.holder, found.target.name)
        return definer is None or not definer.state.names_value

    @staticmethod
    def _outer_text(found: OuterName) -> str:
        if found.target is None:
            return "the module's own definition"
        if found.target.name is None:
            return f"module '{found.target.module}'"
        return f"'{'.'.join(found.target.pair)}'"

    @staticmethod
    def _star_text(star: ImportRecord) -> str:
        return f"'from {star.written_from or star.from_module} import *' (line {star.loc.line})"

    def _binding_text(self, found: OuterName) -> str:
        to = f" to {self._outer_text(found)}" if found.target is not None else ""
        if found.star is not None:
            return f"{self._star_text(found.star)} binds it{to}"
        if found.row is None:
            return f"the module makes it {self._outer_text(found)}"
        return f"the {found.row.kind.value} on line {found.row.line} binds it{to}"

    def _check_import_rebinds(self, compiled: 'CompiledModule') -> None:
        """Refuse an import statement that rebinds a module-level name the
        module held, unless both bindings are known to be one declaration or
        object. Names resolve once per module, where CPython reads each
        statement's binding; until bindings follow statement order, the
        rebinding is refused. Read from the binding events of the run of the
        imports (`ImportOrder.rebinds`): the binding the import replaces
        against the one it brings in, each identified by `_origin_identity`.
        A submodule of the package is none: Python's import binds it."""
        order = self.import_order
        if order is None:
            return
        module = compiled.name
        for event in order.rebinds(module):
            prior_origin = event.prior
            new = self._origin_identity(module, event.name, event.new)
            prior = self._origin_identity(module, event.name, prior_origin)
            if new == prior and not (event.new.uncertain or prior_origin.uncertain):
                # What TPy reads, by the final tables, is one object; what the
                # run copied has to be one too.
                new, prior = (self._origin_identity(*order.first_binding(module, event.name, o))
                              for o in (event.new, prior_origin))
            if new is not None and new == prior:
                continue
            stmt = prior_origin.stmt
            held = (reached_bindings(compiled.ast).binding_of(prior_origin.stmt, event.name)
                    if prior_origin.stmt is not None else None)
            line = (held.def_loc.line if held is not None and held.def_loc is not None
                    else stmt.line if stmt is not None else None)
            unbound = (event.new.source is not None and event.new.module is None
                       and self._import_identity(*event.new.source) is None)
            tail = "; TPy does not bind it there, where CPython does" if unbound else ""
            raise CompileError(
                f"{import_spelling(event.stmt)} (line {event.stmt.line}) "
                f"rebinds '{event.name}', which line {line} binds to "
                f"{self._origin_word(prior_origin, prior, held)}{tail}; "
                f"rebinding a module-level name by a later import is not "
                f"supported yet",
                compiled.name, compiled.path, lineno=event.stmt.line)

    def _check_one_definition(self, compiled: 'CompiledModule', imports_judged: bool) -> None:
        """Refuse a second definition of a module-level name that is not an
        import (`_check_import_rebinds` judges a later import), and a `del`
        of a defined name, read from the module's bindings as written, in
        source order.
        Until `imports_judged`, a refusal after an import that rebinds the
        name waits for that import's judgement, which refuses it first; an
        import repeating the binding right before it binds the same object,
        so nothing waits for it."""
        bindings = written_bindings(compiled.ast)
        events = sorted([*bindings.redefinitions(), *bindings.deleted_definitions()],
                        key=lambda pair: pair[1].position)
        waiting: set[str] = set()
        for first, b in events:
            if b.kind is RunBindingKind.IMPORT:
                if not imports_judged and not bindings.repeats_prior_import(b):
                    waiting.add(b.name)
                continue
            if b.name in waiting:
                continue
            message = (deletion_message(b.name, first)
                       if b.kind is RunBindingKind.DELETION
                       else redefinition_message(b.name, defined_by(first), first.def_line))
            raise CompileError(message, compiled.name, compiled.path, lineno=b.def_line)

    def _origin_identity(self, module: str, name: str, origin: 'Origin'
                         ) -> tuple[str, str] | None:
        """What binding `origin` of `module`'s `name` binds: a module, the
        declaration an import copies (`_import_identity`; a copy the final
        tables do not resolve is the source module's name itself), or the
        module's own; None for a copy of a compound statement's binding."""
        if origin.uncertain:
            # A copy of a compound statement's binding: which object it is,
            # or whether there is one, the run cannot tell -- unless TPy binds
            # the name in its source module, whose attribute it then is.
            if origin.source is not None:
                source = self.modules.get(origin.source[0])
                if source is not None and origin.source[1] in source.module_attributes:
                    return origin.source
            return None
        if origin.module is not None:
            return ("<module>", origin.module)
        if origin.source is not None:
            return self._import_identity(*origin.source) or origin.source
        return (module, name)

    @staticmethod
    def _origin_word(origin: 'Origin', ident: 'tuple[str, str] | None',
                     held: RunBinding | None) -> str:
        """How a rebinding refusal names the binding an import replaces,
        `held` the binding its statement makes."""
        if ident is not None and ident[0] == "<module>":
            return f"module '{ident[1]}'"
        stmt = origin.stmt
        if stmt is not None and isinstance(stmt.node, ImportRecord):
            return (f"an import of '{ident[0]}.{ident[1]}'" if ident is not None
                    else "an import")
        if held is None:
            return "a binding"
        # A def in its block is a definition, whatever else binds there.
        return "its definition" if held.def_loc is not None else f"its {held.kind.value}"

    def _import_identity(self, module: str, name: str,
                         _seen: 'frozenset[tuple[str, str]]' = frozenset()
                         ) -> tuple[str, str] | None:
        """What `from module import name` binds once `module` has run, read
        from the final tables value reads use: a module, the declaration it
        re-exports, or, for a name only the module's parsed imports bind,
        what that import binds. None when unresolved."""
        compiled = self.modules.get(module)
        if compiled is None or (module, name) in _seen:
            return None
        table = compiled.module_attributes
        cell = table.get(name)
        if cell is not None and cell.binding.kind in (SymbolKind.MODULE, SymbolKind.SUBMODULE):
            info = cell.binding.info
            return ("<module>", info.name if isinstance(info, ModuleInfo)
                    else cell.binding.canonical_name)
        if cell is not None:
            # A re-export's table entry may name an intermediate facade
            # (`typing`): follow it, one hop at a time, to the definition.
            found = resolve_definer(self, module, name)
            if found == (module, name):
                return found
            return self._import_identity(*found, _seen | {(module, name)}) or found
        definer = self.definer_of(module, name)
        if definer is None:
            return None
        if definer.name is None:
            return ("<module>", definer.module)
        at = (definer.holder, definer.name)
        if at[0] not in self.modules or self._exports_unstated(*at):
            # No table to read (a macro module's class): its own name is it.
            return at
        return self._import_identity(*at, _seen | {(module, name)})

    def _import_star_name(self, compiled: 'CompiledModule', star: ImportRecord,
                          name: str) -> None:
        """Hand `name`, which `star` brings, to the import table sema's
        `bind_imports` reads: under the star's source, whose C++ header
        provides it -- one of TPy's own, which has no cell in a relay, under
        its own module."""
        source, original = star.from_module, name
        assert source is not None
        src = self.modules.get(source)
        cell = src.module_attributes.get(name) if src is not None else None
        target = star.star_names[name]
        if target.name is None:
            # A module is bound through the chain (`OuterNames.modules`).
            return
        if cell is None and target.module in _IMPLICIT_MODULES:
            source, original = target.module, target.name
        compiled.ast.imports.setdefault(source, set()).add((original, name))

    def _bind_star_alias_of(self, compiled: 'CompiledModule', star: ImportRecord,
                            name: str) -> None:
        """Bind `name`, a generic recursive alias `star` brings, before any
        annotation resolves: a use through a relay is refused
        (`star_refused_alias`), and a star of the declarer, before or after
        the relay's, replaces that."""
        src = self.modules.get(star.from_module)
        cell = src.module_attributes.get(name) if src is not None else None
        binding = cell.binding if cell is not None else None
        decl = reexported_alias(binding) or (
            binding_alias_decl(binding) if binding is not None
            and binding.defining_module is None else None)
        if decl is not None and decl.is_recursive and decl.type_params:
            self.bind_star_alias(compiled.module_attributes, name, decl,
                                 star.from_module, name)

    def _check_module_all_completeness(self, compiled: 'CompiledModule') -> None:
        """Warn for names listed in `__all__` that the module does not
        actually export.

        CPython raises `AttributeError: module 'M' has no attribute 'X'`
        at star-import time for the same input; TPy's star expansion
        silently drops phantom names, which is a typo trap. A warning
        (rather than error) matches the project's tone for stylistic
        gaps and avoids breaking users with pre-existing typos.

        Runs after `_finalize_declarations` so `module_attributes`
        carries every local def (records / functions / enums /
        protocols / variables / type aliases). The check fires
        unconditionally on every module that defines `__all__`,
        whether or not anyone star-imports it -- parallels the
        parse-time check for non-literal `__all__`.
        """
        ast = compiled.ast
        if ast is None or ast.module_all is None or compiled.analyzer is None:
            return
        # Implicit stdlib modules (tpy / builtins / typing) legitimately
        # list parser-keyword and primitive names in `__all__` that have
        # no `def` / `class` / import surface (e.g. `None`, `tuple`,
        # `auto_own`). Those names route through the parser's keyword
        # table, not `module_attributes`, so the surface check would
        # produce false positives. The check is meant to catch user
        # typos, not police stdlib bootstrap.
        if compiled.name in _IMPLICIT_MODULES:
            return
        surface = set(compiled.module_attributes)
        if ast.resolver is not None:
            surface |= ast.resolver.chain.attribute_names()
        if (run := self.import_run.space(compiled.name)) is not None:
            surface |= run.submodules()
        phantoms = sorted(ast.module_all - surface)
        # Emit on the source module's analyzer so the diagnostic carries
        # the source filename in formatted output, matching where the
        # `__all__` literal physically lives. Using compiler-level
        # diagnostics would attribute the warning to the entry point.
        for name in phantoms:
            compiled.analyzer.ctx.warning_from_loc(
                f"__all__ lists '{name}' which is not defined in this module",
                ast.module_all_loc,
            )

    def _backfill_module_attributes(self, compiled: CompiledModule) -> None:
        """Install a binding for every entry in `compiled.exports.*`
        that doesn't already have one. Skip-if-present so the
        registration paths' bindings (with chain-flattened
        defining_module) are preserved. Re-export attribution is
        recovered from the Info object itself
        (`record_info.defining_module`, `func_info.originating_module`,
        `enum_info.module_name`).
        """
        table = compiled.module_attributes
        exports = compiled.exports
        my_name = compiled.name
        for name, info in exports.records.items():
            if name in table:
                continue
            defining = info.defining_module if info.defining_module != my_name else None
            install_binding(
                table, name, SymbolKind.RECORD, info,
                defining_module=defining,
                canonical_name=(info.name if defining else None),
            )
        for name, fi_list in exports.functions.items():
            if name in table:
                continue
            ult_mod = fi_list[0].originating_module if fi_list else None
            defining = ult_mod if ult_mod and ult_mod != my_name else None
            install_binding(
                table, name, SymbolKind.FUNCTION, fi_list,
                defining_module=defining,
                canonical_name=(fi_list[0].name if defining else None),
            )
        for name, pinfo in exports.protocols.items():
            if name in table:
                continue
            ult_mod = pinfo.module if pinfo.module else None
            defining = ult_mod if ult_mod and ult_mod != my_name else None
            install_binding(
                table, name, protocol_kind_for(pinfo.is_dynamic), pinfo,
                defining_module=defining,
                canonical_name=(pinfo.name if defining else None),
            )
        for name, etype in exports.enums.items():
            if name in table:
                continue
            einfo = enum_info_of(etype)
            ult_mod = einfo.module_name if einfo and einfo.module_name else None
            defining = ult_mod if ult_mod and ult_mod != my_name else None
            install_binding(
                table, name, SymbolKind.ENUM, etype,
                defining_module=defining,
                canonical_name=(etype.name if defining else None),
            )
        for name, vtype in exports.variables.items():
            if name in table:
                continue
            install_binding(table, name, SymbolKind.VARIABLE, vtype)
        for name, alias_info in exports.type_aliases.items():
            if name in table:
                continue
            install_binding(table, name, SymbolKind.TYPE_ALIAS, alias_info)

    def _exports_to_module_info(self, name: str, exports: ModuleExports,
                               compiled: 'CompiledModule | None' = None) -> 'ModuleInfo':
        """Convert ModuleExports to ModuleInfo for unified registry storage.

        Args:
            name: Module name (may be dotted, e.g., "mypackage.submod").
            exports: The module exports to convert.

        Returns:
            ModuleInfo suitable for registry storage.
        """
        from .typesys import ModuleInfo, ModuleVarInfo, FinalType

        functions = dict(exports.functions)

        # A re-export's entry carries its DEFINER's facts (native symbol,
        # pointer slot), so a read through any module's entry renders the
        # definer's storage without walking the chain again.
        native_symbols: dict[str, dict[str, str]] = {}

        def native_symbol(module: str, var: str) -> str | None:
            if module not in native_symbols:
                dep = compiled if module == name else self.modules.get(module)
                native_symbols[module] = (
                    module_native_global_names(dep.ast.top_level_stmts)
                    if dep is not None else {})
            symbol = native_symbols[module].get(var)
            return qualify_native_name(symbol) if symbol is not None else None

        variables = {}
        for k, v in exports.variables.items():
            def_mod, def_name = (
                resolve_definer(self, name, k, SymbolKind.VARIABLE)
                if compiled is not None else (name, k))
            native_name = native_symbol(def_mod, def_name)
            # Non-Final non-value-type globals are stored as T* pointers in C++;
            # native_globals are declared directly via `extern T name;` so they
            # don't add the pointer indirection layer regardless of value-type-ness.
            is_ptr = (not isinstance(v, FinalType)
                      and not v.is_value_type()
                      and native_name is None)
            variables[k] = ModuleVarInfo(
                k, v, is_pointer=is_ptr,
                native_cpp_name=native_name,
                is_final=k in exports.final_variables,
                runtime_final=k in exports.runtime_final_variables,
            )
            if k in exports.final_values:
                _publish_final_value(variables[k], exports.final_values[k])

        is_native = compiled.ast.directives.native_module if compiled else False
        gen_header = not is_native
        includes = list(compiled.ast.directives.includes) if compiled else []
        return ModuleInfo(
            name=name,
            is_builtin=False,
            is_native_module=is_native,
            generates_header=gen_header,
            includes=includes,
            functions=functions,
            variables=variables,
            records=exports.records,
            protocols=exports.protocols,
            type_aliases=exports.type_aliases,
            recursive_union_names=set(exports.recursive_union_names),
            enums=exports.enums,
            reached=set(exports.reached),
            module_attributes=(compiled.module_attributes if compiled else None),
            top_level_imports=(tuple(s for s in compiled.ast.top_level_stmts
                                     if isinstance(s, TpyImport))
                               if compiled else ()),
        )

    def _reindex_builtins_post_finalize(self) -> None:
        """Re-index every implicit-stdlib builtin type record into each
        module's analyzer registry, after all declarations are finalized.

        A module indexes builtins during its own `_finalize_declarations`,
        reading them from its deps' *exports* -- but those are only populated
        once the defining module is itself finalized. The compile order can
        finalize a consumer stdlib module (e.g. `tpy.sync`) before the module
        defining a builtin it uses (`Ptr` in `tpy._core._containers`), because
        `from tpy import Ptr` routes as an implicit-stdlib builtin and records
        no module edge to force the order -- so that builtin never lands in the
        consumer's registry. A layer's bodies are analyzed only after every
        module of the layer is finalized, and it runs once per layer, so
        re-running the indexing here is order-independent: every builtin the
        layer or an earlier one defines has complete exports, and
        `_index_builtin_type_records` (register_builtin_record + type_factory)
        is idempotent.

        "stdlib consumer" is the exact reachable surface, not an arbitrary
        scope: `_compute_compile_order` partitions each layer's implicit-stdlib
        modules, with the modules they import, ahead of that layer's other
        modules, and a layer imports only itself and earlier layers, so by
        the time any module outside that front finalizes every builtin it
        can reach is already indexed -- only a front module (an
        implicit-stdlib one, or a module one imports, `tplib.rc` for
        `tpy.channel`) can be finalized before a builtin it uses. (An
        implicit-stdlib module a later layer brings in -- `tpy.sync` reached by
        the program while `asyncio` was prepared -- is ordered after the
        earlier layers' non-implicit modules, none of which can import it.) And
        only `from tpy import X` is edge-less; every named user import records a
        module edge the topo sort already honors. So this loops over ALL
        analyzers (the consumer side is generic and the extra passes are
        idempotent no-ops), but the only registrations that can actually be
        missing are the implicit-stdlib builtins re-applied here. NOTE: this
        re-runs only `_index_builtin_type_records`, not the sibling
        `register_protocol` / non-builtin `register_record` steps of the same
        finalize loop; whether an intra-stdlib protocol / plain record can be
        stranded the same way is an open, repro-first question (see TODO.md).
        """
        implicit_set = self._implicit_stdlib_set()
        module_infos = [
            self._exports_to_module_info(name, self.modules[name].exports,
                                         self.modules[name])
            for name in implicit_set if name in self.modules
        ]
        for compiled in self.modules.values():
            analyzer = compiled.analyzer
            if analyzer is None:
                continue
            for module_info in module_infos:
                self._index_builtin_type_records(module_info, analyzer)

    def _index_builtin_type_records(self, module_info: 'ModuleInfo',
                                     analyzer: 'SemanticAnalyzer') -> None:
        """Index .py-defined builtin type records by qualified name.

        Sets type_factory on records that need one, populates the qname index
        so get_builtin_record can find these records, and ensures
        extends_protocols includes implemented_protocols.
        """
        for record in module_info.records.values():
            builtin_qname = record.builtin_type_key or f"{module_info.name}.{record.name}"
            if not record.type_factory:
                td = _get_type_def(builtin_qname)
                if td is not None and td.type_factory is not None:
                    record.type_factory = td.type_factory
            for proto in record.implemented_protocols:
                ext_str = str(proto)
                if ext_str not in record.extends_protocols:
                    record.extends_protocols.append(ext_str)
            if record.builtin_type_key:
                analyzer.registry.register_builtin_record(record.builtin_type_key, record)
        # Resolve NominalType self-references in method signatures.
        # When a @builtin_type class references itself in method params/returns
        # (e.g. BytesView.find(sub: BytesView)), the parser creates NominalType
        # because the factory type isn't registered yet. Resolve them now.
        self._resolve_builtin_self_refs(module_info)

    def _resolve_builtin_self_refs(self, module_info: 'ModuleInfo') -> None:
        """Replace NominalType with factory types in builtin record method signatures."""
        from dataclasses import replace as dc_replace
        from .typesys import NominalType
        # Build name -> factory for non-generic builtin types in this module.
        # Generic entries are skipped: self-refs without type_args only make
        # sense for zero-arg factories that resolve to a singleton.
        name_to_factory: dict[str, 'Callable[[], TpyType]'] = {}
        for rec in module_info.records.values():
            btk = rec.builtin_type_key
            if btk:
                td = _get_type_def(btk)
                if td is not None and td.type_factory is not None and not td.param_kinds:
                    name_to_factory[rec.name] = td.type_factory
        if not name_to_factory:
            return
        def resolve(t: TpyType) -> TpyType:
            if isinstance(t, NominalType) and not t.type_args and t.name in name_to_factory:
                return name_to_factory[t.name]()
            return t.map_inner_types(resolve)
        cache = self._resolved_self_ref_records
        for rec in module_info.records.values():
            if rec in cache:
                continue
            cache.add(rec)
            for methods in rec.methods.values():
                for method in methods:
                    for i, p in enumerate(method.params):
                        resolved = resolve(p.type)
                        if resolved is not p.type:
                            method.params[i] = dc_replace(p, type=resolved)
                    resolved_ret = resolve(method.return_type)
                    if resolved_ret is not method.return_type:
                        method.return_type = resolved_ret

    def _check_no_errors(self, compiled: CompiledModule) -> None:
        """Raise if the module has any error-level diagnostics from analysis."""
        if compiled.analyzer:
            for d in compiled.analyzer.diagnostics:
                if d.level == DiagnosticLevel.ERROR:
                    raise CompileError(
                        f"Cannot generate code: module has errors",
                        module_name=compiled.name, path=compiled.path,
                    )

    def generate_code(self, compiled: CompiledModule, output_dir: Path,
                      entry_module_name: str | None = None,
                      options: CodeGenOptions | None = None,
                      flat: bool = False) -> tuple[Path | None, Path | None]:
        """Generate C++ code for a compiled module.

        Args:
            compiled: The compiled module.
            output_dir: Root output directory.
            entry_module_name: Name of the entry point module (for root dir naming).
            options: Code generation options (optional).

        Returns:
            Tuple of (hpp_path, cpp_path). hpp_path is None for native_module
            modules, and cpp_path too unless the module's init does work (its
            .cpp then holds that init alone).
        """
        with activate_compiler(self):
            hpp_path, cpp_path, _sources, _codegen = self._generate_code_impl(
                compiled, output_dir, entry_module_name, options, flat)
            return hpp_path, cpp_path

    def generate_code_and_context(self, compiled: CompiledModule, output_dir: Path,
                                  entry_module_name: str | None = None,
                                  options: CodeGenOptions | None = None,
                                  flat: bool = False
                                  ) -> 'tuple[Path | None, Path | None, ModuleSources, CodeGenContext]':
        """`generate_code` plus the sources written and the codegen ctx they
        were emitted from.

        The snippet-test harness reads MIR verdicts off the THIR caches of the
        very emission it snapshots, and `-vv` prints the sources it writes:
        neither may pay a second codegen pass, which would build each
        resumable frame again over the AST the first build's pre-pass
        rewrote (TODO.md "frame-dup-prepass-locals")."""
        with activate_compiler(self):
            hpp_path, cpp_path, sources, codegen = self._generate_code_impl(
                compiled, output_dir, entry_module_name, options, flat)
            return hpp_path, cpp_path, sources, codegen.ctx

    def _generate_code_impl(self, compiled: CompiledModule, output_dir: Path,
                            entry_module_name: str | None,
                            options: CodeGenOptions | None,
                            flat: bool
                            ) -> 'tuple[Path | None, Path | None, ModuleSources, CodeGenerator]':
        mod_name = compiled.name
        sources, codegen = self._produce_module_sources(compiled, options)

        # Determine root directory name from entry module
        if entry_module_name is None:
            for m in self.modules.values():
                if m.is_entry_point:
                    entry_module_name = m.name
                    break
            else:
                entry_module_name = mod_name

        layout = BuildLayout(output_dir, entry_module_name, flat=flat)
        hpp_path, cpp_path = self.write_module_sources(sources, layout, mod_name)
        return hpp_path, cpp_path, sources, codegen

    def generate_module_sources(self, compiled: CompiledModule,
                                options: CodeGenOptions | None = None) -> ModuleSources:
        """The produce half of `generate_code`: the module's files as data,
        for a caller that writes them later with `write_module_sources`."""
        sources, _codegen = self._produce_module_sources(compiled, options)
        return sources

    def _produce_module_sources(self, compiled: CompiledModule,
                                options: CodeGenOptions | None
                                ) -> 'tuple[ModuleSources, CodeGenerator]':
        with activate_compiler(self):
            self._check_no_errors(compiled)
            assert compiled.analyzer is not None
            codegen = self._make_codegen(compiled, options)
            lowered = self._lower_module(codegen, compiled, compiled.name)
            # One module's emission warns and refuses as the program's does.
            for owner, warning in self._placeholder_warnings(
                    [(compiled, lowered)]):
                assert owner.analyzer is not None
                insert_in_source_order(owner.analyzer.diagnostics, warning)
            sources, printer = self._print_module_sources(
                compiled, AnalyzedModule(lowered), options)
            codegen.printer = printer
            return sources, codegen

    def _count_routed(self, lowered: 'LoweredModule') -> None:
        """Tally `lowered`'s routed plain bodies (`--dump-thir`, the test
        harness's THIR line)."""
        self._thir_routed_bodies += lowered.stats.routed_bodies
        if lowered.thir_functions or lowered.thir_constructors:
            self._thir_routed_names[lowered.module_name] = frozenset(
                [tf.name for tf in lowered.thir_functions.values()]
                + [f"{tc.record_name}.__init__"
                   for tc in lowered.thir_constructors.values()])

    def _print_module_sources(self, compiled: CompiledModule,
                              analyzed: AnalyzedModule,
                              options: CodeGenOptions | None, *,
                              glue: bool = True
                              ) -> 'tuple[ModuleSources, CodeGenerator]':
        """Print one lowered module on a fresh generator: its files as
        data. The extension glue is printed only when `glue` asks (a dump
        prints no glue)."""
        # The extension glue and a cycle member's forward header are emitted
        # here too, so they need the attribution.
        with activate_compiler(self), self._errors_attributed_to(compiled):
            mod_name = compiled.name
            self._count_routed(analyzed.lowered)
            printer = self._make_codegen(compiled, options)
            hpp_code, cpp_code = printer.print_module(analyzed)
            if not hpp_code:
                return ModuleSources(hpp="", cpp=cpp_code), printer
            # Cycle members get a `<mod>_fwd.hpp` so peers can include
            # forward declarations without pulling in full layout.
            fwd_code = glue_code = None
            inputs = analyzed.lowered.inputs
            if inputs.module_cycles.get(mod_name):
                with rendering(env_for(printer.render_envs, RenderUnit.FWD_HEADER)):
                    fwd_code = printer.generate_fwd_header(inputs.module, mod_name)
            if glue and inputs.module.directives.ext_module:
                with rendering(env_for(printer.render_envs, RenderUnit.GLUE)):
                    glue_code = printer.generate_extension_glue(inputs.module, mod_name)
            return ModuleSources(hpp=hpp_code, cpp=cpp_code, fwd=fwd_code,
                                 inl=printer.inl_header_code,
                                 ext_glue=glue_code), printer

    def emit_program(self, modules: 'Iterable[CompiledModule]',
                     options: 'CodeGenOptions | None' = None, *,
                     glue: bool = True,
                     mir: 'ProgramMIR | None' = None,
                     keep: 'Callable[[CompiledModule], bool] | None' = None
                     ) -> ProgramEmission:
        """Lower every module of `modules` (in dependency order), run MIR
        over them where the caller asks (`mir`), then print every module --
        so no module's C++ is written before every body of the program is
        lowered and analyzed. The single-module entry points
        (`generate_code*`, `generate_module_sources`, ...) run the same
        phases on one module.

        `mir`'s warnings are added to the modules' diagnostics only once
        every module printed, as a failed build reports none. `glue` prints
        the extension glue of an ext module (a dump prints none). The
        emission so far is kept on `program_emission`, a failed one
        included; a printed module `keep` does not answer (default: the user
        modules) keeps only its sources and faces."""
        if keep is None:
            keep = self.is_user_module
        emission = self.program_emission = ProgramEmission()
        with activate_compiler(self):
            for compiled in modules:
                self._check_no_errors(compiled)
                assert compiled.analyzer is not None
                codegen = self._make_codegen(compiled, options)
                before = dict(self._thir_face_witnesses)
                start = time.monotonic()
                lowered = self._lower_module(codegen, compiled, compiled.name,
                                             glue=glue)
                emission.modules.append(EmittedModule(
                    compiled, codegen, lowered,
                    lower_faces=_face_delta(before, self._thir_face_witnesses),
                    seconds=time.monotonic() - start))
            # A placeholder's extra `__init__` run warns like MIR's
            # warnings do: once printing succeeded.
            placeholders = self._placeholder_warnings(
                [(m.compiled, m.lowered) for m in emission.modules])
            analyzed: dict[str, AnalyzedModule] = {}
            held: list[tuple[CompiledModule, Diagnostic]] = []
            if mir is not None:
                analyzed, held = mir(self, [(m.compiled, m.lowered)
                                            for m in emission.modules])
            held = placeholders + held
            for module in emission.modules:
                before = dict(self._thir_face_witnesses)
                start = time.monotonic()
                sources, printer = self._print_module_sources(
                    module.compiled,
                    analyzed.pop(module.compiled.name, None)
                    or AnalyzedModule(module.lowered),
                    options, glue=glue)
                module.sources = sources
                module.seconds += time.monotonic() - start
                module.print_faces = _face_delta(before,
                                                 self._thir_face_witnesses)
                if keep(module.compiled):
                    assert module.codegen is not None
                    module.codegen.printer = module.printer = printer
                else:
                    module.codegen = module.lowered = None
            for compiled, warning in held:
                assert compiled.analyzer is not None
                insert_in_source_order(compiled.analyzer.diagnostics, warning)
            emission.held_warnings = held
            return emission

    def _placeholder_warnings(
            self, modules: 'list[tuple[CompiledModule, LoweredModule | None]]'
    ) -> 'list[tuple[CompiledModule, Diagnostic]]':
        """The warning of every placeholder lowering found running an
        `__init__` with effects (`storage_write.PlaceholderRun`), and of
        every generic body's placeholder or slot move an instantiation
        decides (`storage_write.check_open_obligations`, which raises a
        slot move it refuses)."""
        out: list[tuple[CompiledModule, Diagnostic]] = []
        by_func: dict = {}
        for compiled, lowered in modules:
            assert lowered is not None
            for run in lowered.placeholder_runs:
                out.append((compiled, Diagnostic(
                    DiagnosticLevel.WARNING, placeholder_warning(run),
                    run.loc)))
            for func, obligation in lowered.open_obligations:
                by_func.setdefault(id(func), (func, compiled, []))[2].append(
                    obligation)
        if by_func:
            for compiled, diag in check_open_obligations(
                    self, list(by_func.values())):
                out.append((compiled, diag))
        return out

    def write_module_sources(self, sources: ModuleSources, layout: BuildLayout,
                             mod_name: str) -> tuple[Path | None, Path | None]:
        """The write half of `generate_code`: `sources` into `layout`, at the
        paths this compile gives `mod_name` (its include-path overrides and
        collision renames). Returns (hpp_path, cpp_path), None for a file
        the module does not emit: a native module emits no header, and a
        .cpp only for an init that does work."""
        if not sources.hpp and not sources.cpp:
            return None, None
        with activate_compiler(self):
            hpp_path = None
            cpp_path = layout.cpp_path(mod_name)
            if sources.hpp:
                hpp_path = layout.hpp_path(mod_name)
                hpp_path.parent.mkdir(parents=True, exist_ok=True)
                hpp_path.write_text(sources.hpp)
                if sources.fwd is not None:
                    fwd_path = layout.fwd_hpp_path(mod_name)
                    fwd_path.parent.mkdir(parents=True, exist_ok=True)
                    fwd_path.write_text(sources.fwd)
                inl_path = layout.inl_hpp_path(mod_name)
                if sources.inl is not None:
                    inl_path.write_text(sources.inl)
                else:
                    # A stale one would shadow nothing but still be hashed and read.
                    inl_path.unlink(missing_ok=True)
            cpp_path.parent.mkdir(parents=True, exist_ok=True)
            cpp_path.write_text(sources.cpp)

            # The glue TU joins the link set via collect_ext_glue_paths().
            if sources.ext_glue is not None:
                glue_path = cpp_path.with_name(f"{cpp_path.stem}_ext.cpp")
                glue_path.write_text(sources.ext_glue)
                self._ext_glue_cpp_paths.append(glue_path)
            return hpp_path, cpp_path

    def _generate_to_strings(self, compiled: CompiledModule,
                             options: CodeGenOptions | None
                             ) -> 'tuple[tuple[str, str], CodeGenerator]':
        """Generate to strings, returning the lowering generator alongside
        the sources (its printer on `printer`).

        `--dump-thir` needs the lowered module (`codegen.ctx.lowered`), so
        both callers share one routing decision rather than re-deriving it."""
        with activate_compiler(self):
            self._check_no_errors(compiled)
            assert compiled.analyzer is not None
            codegen = self._make_codegen(compiled, options)
            return self._run_codegen(codegen, compiled, compiled.name), codegen

    def generate_code_to_strings(self, compiled: CompiledModule,
                                  options: CodeGenOptions | None = None) -> tuple[str, str]:
        """Generate C++ code and return as strings (no file I/O)."""
        sources, _codegen = self._generate_to_strings(compiled, options)
        return sources

    def generate_inl_and_code_to_strings(
            self, compiled: CompiledModule,
            options: CodeGenOptions | None = None,
    ) -> tuple[str, str, str | None]:
        """`generate_code_to_strings` plus the module's `<mod>_inl.hpp` text
        (None when it emits none), for callers that build what they print."""
        (hpp, cpp), codegen = self._generate_to_strings(compiled, options)
        return hpp, cpp, codegen.printer.inl_header_code

    @property
    def thir_reject_by_node(self) -> IdentityMap:
        """First-reject reason per rejected body, keyed by its AST callable --
        the public read of the diagnostic map `--dump-thir` names reasons
        from."""
        return self._thir_reject_by_node

    def generate_code_and_thir(self, compiled: CompiledModule,
                               options: CodeGenOptions | None = None
                               ) -> 'tuple[tuple[str, str], CodeGenContext]':
        """Sources AND the codegen ctx they were emitted from, in ONE pass.

        A caller wanting both properties of a single emission (the stdlib gate
        byte-diffs the sources and classifies routing off the same ctx) would
        otherwise pay a second full pass whose routing need not even match."""
        sources, codegen = self._generate_to_strings(compiled, options)
        return sources, codegen.ctx

    def collect_thir(self, compiled: CompiledModule,
                     options: CodeGenOptions | None = None,
                     *, tolerate_reject: bool = False) -> 'CodeGenContext':
        """Lower one module (no C++ is printed) and return the lowering ctx,
        whose `lowered` holds every body THIR lowered for it -- what
        `--dump-thir` and `--dump-mir` read.

        A reject propagates by default -- boundary pins read the diagnostic off
        the exception. `tolerate_reject` makes it a SURVEY: every unit --
        function, method, constructor, frame, module init, constant and
        default -- is attempted and a refused one gets its own reason on
        `thir_reject_by_node` instead of ending the pass, which is what lets
        `--dump-thir` name the blocking body rather than print nothing at
        all; the partial ctx is returned."""
        with activate_compiler(self):
            self._check_no_errors(compiled)
            assert compiled.analyzer is not None
            codegen = self._make_codegen(compiled, options)
            self._thir_survey = tolerate_reject
            try:
                self._lower_module(codegen, compiled, compiled.name)
            except CodeGenError as err:
                # A survey ends in the first unit refusal it kept
                # (`defer_or_raise`); any other error is the compiler's.
                if not (tolerate_reject and kept_by_survey(err)):
                    raise
            finally:
                self._thir_survey = False
                self._thir_deferred_rejects = []
            return codegen.ctx

    @contextlib.contextmanager
    def mir_analysis(self, collected: Iterable[tuple[CompiledModule, 'LoweredModule']]
                     ) -> Iterator[MIRProgram]:
        """Build the workspace-wide MIR inputs over lowered modules.

        The caller lowers and reads bodies inside the `with`: MIR reads this
        compilation's TypeDefs (user enums and records are registered per
        compiler), so every lowering must run while the compiler is active."""
        collected = tuple(collected)
        with activate_compiler(self):
            definitions = MIRDefinitions(
                tuple(ctor for _compiled, ctx in collected for ctor in ctx.thir_constructors.values()),
                inherited=tuple(inherited for _compiled, ctx in collected
                                for inherited in ctx.thir_inherited_constructors.values()))
            workspace = analyze_call_workspace(tuple(
                item for compiled, ctx in collected for item in call_definitions(ctx, compiled.name)),
                definitions)
            yield MIRProgram(definitions, workspace)

    def mir_verdicts(self, collected: 'Iterable[tuple[CompiledModule, LoweredModule]]', *,
                     certify_storage: bool,
                     strict: bool = False,
                     on_failure: Callable[[str], None] | None = None
                     ) -> 'tuple[dict[str, AnalyzedModule], list[tuple[CompiledModule, Diagnostic]]]':
        """MIR over lowered modules, between lowering and printing: each
        module's `AnalyzedModule` -- every emitted body's verdict in
        `--dump-mir` order (`verdict_of`) and its lookup by THIR body -- and
        the warnings those verdicts' analyses give (`report_mir_warnings`),
        held for `emit_program` to add once printing succeeded. The build
        and the test harness run this one phase; `certify_storage` asks
        each verdict for the storage certificate too (the harness does, a
        build does not).

        Advisory as the warnings are: a MIR exception costs its body's
        verdict (or, in the workspace, every verdict) and never fails a
        build; `strict` lets it propagate, `on_failure` hears each
        contained one."""
        collected = tuple(collected)

        def contained(failure: Exception, what: str) -> None:
            # A broken fact invariant is a compiler bug, never an advisory
            # failure to contain.
            if strict or isinstance(failure, FactError):
                raise failure
            if on_failure is not None:
                on_failure(f"{what}: {failure!r}")

        def analyzed_module(lowered: 'LoweredModule',
                            pairs: 'Iterable[tuple[MIRBodySource, MIRBodyVerdict]]'
                            ) -> AnalyzedModule:
            pairs = tuple(pairs)
            by_source: IdentityMap = IdentityMap(
                (source.source, verdict) for source, verdict in pairs
                if source.source is not None)
            return AnalyzedModule(lowered, tuple(v for _s, v in pairs), by_source)

        modules: dict[str, AnalyzedModule] = {}
        try:
            with self.mir_analysis(collected) as mir:
                analyzed: IdentityMap = IdentityMap()
                for compiled, lowered in collected:
                    assert compiled.analyzer is not None

                    def body_failed(source: 'MIRBodySource', failure: Exception,
                                    name: str = compiled.name) -> 'MIRBodyVerdict':
                        contained(failure, f"MIR body skipped in {name}")
                        return failed_verdict(source, f"MIR exception: {failure!r}")

                    module = analyzed_module(lowered, enumerate_sourced_bodies(
                        compiled.ast, compiled.analyzer, lowered, compiled.name,
                        mir.definitions, self.thir_reject_by_node, mir.workspace,
                        certify_storage=certify_storage, contain=body_failed))
                    modules[compiled.name] = module
                    analyzed[compiled.ast] = [(v.function, v.analyses) for v in module.verdicts
                                              if v.analyses is not None]
                held = self.report_mir_warnings(collected, mir, analyzed=analyzed, strict=strict,
                                                on_failure=on_failure, hold=True)
        except Exception as failure:
            contained(failure, "MIR workspace skipped")
            # Every body keeps its row: uncovered, for the workspace's failure.
            reason = f"MIR workspace exception: {failure!r}"

            def failed_rows(compiled: CompiledModule, lowered: 'LoweredModule'
                            ) -> 'tuple[tuple[MIRBodySource, MIRBodyVerdict], ...]':
                # The failure may be the enumeration's own: a module whose
                # bodies cannot be listed keeps no rows.
                try:
                    return tuple(
                        (source, failed_verdict(source, reason))
                        for source in enumerate_body_sources(
                            compiled.ast, compiled.analyzer, lowered, compiled.name,
                            self.thir_reject_by_node))
                except Exception as listing:
                    contained(listing, f"MIR bodies unlisted in {compiled.name}")
                    return ()

            with activate_compiler(self):
                return {compiled.name: analyzed_module(lowered, failed_rows(compiled, lowered))
                        for compiled, lowered in collected}, []
        return modules, held

    def report_mir_warnings(self, collected: Iterable[tuple[CompiledModule, 'LoweredModule']],
                            program: MIRProgram | None = None, *,
                            analyzed: IdentityMap[TpyModule, list[tuple['MIRFunction', 'MIRAnalyses']]] | None = None,
                            strict: bool = False,
                            on_failure: Callable[[str], None] | None = None,
                            hold: bool = False
                            ) -> list[tuple[CompiledModule, Diagnostic]]:
        """Add MIR's warnings over lowered modules to each module's
        diagnostics, in source order among sema's, and return them.

        The warnings are each body's `argument_alias` conflicts and its
        definite lifetime hazards (`mir_diagnostics.body_warnings`) over its
        analyses (`collect.lower_and_analyze`): the verdict pass's, which a
        caller inside `mir_analysis` passes as `analyzed` (by the module's
        tree) with its `program`; otherwise every lowered body is analyzed
        here (`lowered_bodies`), over a workspace built here when no
        `program` is given. One site warns once, though the clone bodies of
        an `@auto_readonly` def each find it. `hold` returns them without
        adding them (`emit_program` adds them once printing succeeded).

        MIR is advisory in a compile: an exception inside it costs only that
        body's warnings and never fails the build (`strict` lets it
        propagate, so the test harness still surfaces it as a defect;
        `on_failure` hears each contained one, so `-v` can show it)."""
        collected = tuple(collected)
        if program is None:
            try:
                with self.mir_analysis(collected) as built:
                    return self.report_mir_warnings(collected, built, analyzed=analyzed, strict=strict,
                                                    on_failure=on_failure, hold=hold)
            except Exception as failure:
                # A broken fact invariant is a compiler bug, never an
                # advisory failure to contain.
                if strict or isinstance(failure, FactError):
                    raise
                if on_failure is not None:
                    on_failure(f"MIR workspace skipped: {failure!r}")
                return []
        by_tree: IdentityMap[TpyModule, CompiledModule] = IdentityMap(
            (compiled.ast, compiled) for compiled, _ctx in collected)
        work: list[tuple[CompiledModule, Callable[[], tuple['MIRFunction', 'MIRAnalyses'] | None]]] = []
        if analyzed is not None:
            work = [(compiled, lambda pair=pair: pair) for compiled, _ctx in collected
                    for pair in analyzed.get(compiled.ast, ())]
        else:
            try:
                sources = list(lowered_bodies(
                    ((compiled.ast, compiled.analyzer, ctx, compiled.name)
                     for compiled, ctx in collected if compiled.analyzer is not None),
                    self.thir_reject_by_node))
            except Exception as failure:
                # A broken fact invariant is a compiler bug, never an
                # advisory failure to contain.
                if strict or isinstance(failure, FactError):
                    raise
                if on_failure is not None:
                    on_failure(f"MIR body enumeration skipped: {failure!r}")
                return []
            work = [(by_tree[module], lambda source=source: analyze_source(source, program))
                    for module, source in sources]
        order: IdentityMap[TpyModule, int] = IdentityMap(
            (compiled.ast, index) for index, (compiled, _ctx) in enumerate(collected))
        sites: IdentityMap[TpyModule, CallSites] = IdentityMap()
        seen: set[tuple[int, int, int, str]] = set()
        added: list[tuple[CompiledModule, Diagnostic]] = []
        for compiled, analyze in work:
            try:
                pair = analyze()
                if pair is None:
                    continue
                site = sites.setdefault(compiled.ast, CallSites(compiled.ast, compiled.analyzer))
                warnings = body_warnings(*pair, program, site, strict=strict)
            except Exception as failure:
                # A broken fact invariant is a compiler bug, never an
                # advisory failure to contain.
                if strict or isinstance(failure, FactError):
                    raise
                if on_failure is not None:
                    on_failure(f"MIR body skipped in {compiled.name}: {failure!r}")
                continue
            for warning in warnings:
                loc = warning.loc
                key = (order[compiled.ast], loc.line if loc else 0, loc.column if loc else 0, warning.message)
                if key in seen:
                    continue
                seen.add(key)
                if not hold:
                    insert_in_source_order(compiled.analyzer.diagnostics, warning)
                added.append((compiled, warning))
        # Bodies are analyzed in emission order (methods after functions);
        # a reader gets the warnings in source order, module by module.
        added.sort(key=lambda item: (order[item[0].ast], item[1].loc.line if item[1].loc else 0))
        return added

    def _propagate_package_directives(self) -> None:
        """Reserved for future package-level directive propagation.

        native_module is no longer propagated -- each module must declare
        it explicitly.
        """
        pass

    def _apply_native_namespace_prefix(self) -> None:
        """Validate native_module contents and auto-prefix @native renames.

        Two passes per module:
          1. For native_module only: validate that only @native/@builtin
             entities are present (declaration-only constraint).
          2. For any module with cpp_namespace: auto-prefix module-level
             @native renames that are either empty or contain no `::`.
             Rule: the rename is treated as relative to cpp_namespace
             unless it contains `::` (any occurrence = absolute opt-out).
             Applies to functions, records, and native_global declarations
             with C++ linkage. C-linkage is skipped (global scope by ABI).
             @builtin_type records are skipped -- their emission goes
             through TypeDef.cpp_formatter and the rename is informational.
        """
        # Note: TpyVarDecl.linkage is populated by sema (statements.py), not
        # the parser, so an auto-prefix loop for native_global here would be
        # dead code. Native globals are intentionally emitted at global C++
        # scope (`::name`) -- they model externally-linked symbols whose C
        # ABI names don't depend on the importing module's cpp_namespace.
        from .parse.nodes import FunctionLinkage as FL, RecordLinkage as RL
        def _needs_prefix(rename: str | None) -> bool:
            return not rename or "::" not in rename
        for compiled in self.modules.values():
            if compiled.ast.directives.native_module:
                for func in compiled.ast.functions:
                    if func.linkage == FL.EXPORT_C:
                        raise CompileError(
                            f"@export not allowed in {_NATIVE_MODULE}: "
                            f"'{compiled.name}' is declaration-only",
                            compiled.name, compiled.path,
                            lineno=func.loc.line if func.loc else None)
                    if (not is_binding(func)
                            and not func.builtin_function_key
                            and not func.builtin_decorator_key):
                        raise CompileError(
                            f"non-native function '{func.name}' not allowed "
                            f"in {_NATIVE_MODULE}: '{compiled.name}' is declaration-only",
                            compiled.name, compiled.path,
                            lineno=func.loc.line if func.loc else None)
                for record in compiled.ast.records:
                    if record.linkage == RL.DEFAULT and not record.builtin_type_key:
                        what = (f"methods on enum '{record.enum_companion_of}'"
                                if record.enum_companion_of is not None
                                else f"non-native class '{record.name}'")
                        raise CompileError(
                            f"{what} not allowed "
                            f"in {_NATIVE_MODULE}: '{compiled.name}' is declaration-only",
                            compiled.name, compiled.path,
                            lineno=record.loc.line if record.loc else None)
                for proto in compiled.ast.protocols:
                    raise CompileError(
                        f"protocol '{proto.name}' not allowed in "
                        f"{_NATIVE_MODULE}: '{compiled.name}' is declaration-only",
                        compiled.name, compiled.path,
                        lineno=proto.loc.line if proto.loc else None)
            ns = compiled.ast.directives.cpp_namespace
            if not ns:
                continue
            for func in compiled.ast.functions:
                if (func.linkage == FL.NATIVE
                        and call_spelling(func).kind is not CallSpellingKind.TEMPLATE
                        and _needs_prefix(func.native_name)):
                    func.native_name = f"{ns}::{func.native_name or func.name}"
            for record in compiled.ast.records:
                if (record.linkage == RL.NATIVE
                        and record.builtin_type_key is None
                        and _needs_prefix(record.native_name)):
                    record.native_name = f"{ns}::{record.native_name or record.name}"

    def _validate_ext_module_exports(self) -> None:
        """Thin phase hook: the whole-program ext_module/@export validation
        bodies live in interop/module_validators.py. Imported here, not at
        module level: module_validators imports CompileError back from this
        module, so an eager import would be a cycle."""
        from .interop.module_validators import validate_ext_module_exports
        validate_ext_module_exports(self)

    def _build_namespace_map(self) -> dict[str, str]:
        """Build module_name -> C++ namespace mapping from `__tpy__` "cpp_namespace" settings.

        Rules:
        - Direct directive: module uses the specified namespace as-is.
        - Package inheritance: if __init__.py has a directive, child modules
          use "parent_ns::relative_child" (most-specific parent wins).
        - No directive: default "tpyapp::module_name".
        """
        # Collect direct namespace overrides
        direct: dict[str, str] = {}
        # Package-level overrides (from __init__.py) propagate to children
        package_overrides: dict[str, str] = {}
        for name, compiled in self.modules.items():
            ns = compiled.ast.directives.cpp_namespace
            if ns is not None:
                direct[name] = ns
                if compiled.is_package_init:
                    package_overrides[name] = ns

        ns_map: dict[str, str] = {}
        for name in self.modules:
            if name in direct:
                ns_map[name] = direct[name]
                continue

            # Walk up parent packages (most specific __init__.py first)
            parts = name.split('.')
            resolved = None
            for i in range(len(parts) - 1, 0, -1):
                parent = '.'.join(parts[:i])
                if parent in package_overrides:
                    relative = cpp_module_path('.'.join(parts[i:]))
                    resolved = f"{package_overrides[parent]}::{relative}"
                    break

            if resolved:
                ns_map[name] = resolved
            else:
                ns_map[name] = default_module_namespace(name)
                # Warn if a library module has no namespace override
                compiled = self.modules[name]
                if self._is_lib_module(compiled):
                    self._map_warning(
                        name, "namespace",
                        f"library module '{name}' has no `__tpy__` \"cpp_namespace\" "
                        f"setting (will use default '{ns_map[name]}')")

        return ns_map

    def _opened_namespaces(self, module: str) -> set[str]:
        """The C++ namespaces the header of `module` opens: its own and those
        around it. A declaration-only module opens only the one it is told."""
        directives = self.modules[module].ast.directives
        if directives.native_module and directives.cpp_namespace is None:
            return set()
        return set(itertools.accumulate(self.namespace_map[module].split("::"), "{}::{}".format))

    def _check_submodule_clashes(self) -> None:
        """Refuse a package that itself defines a function, class, enum or
        variable with the C++ name of a submodule's namespace, or a class
        nested in its own class with the qualified name of a type the
        submodule defines. Other clashes are left to the C++ compiler."""
        def refuse(package: 'CompiledModule', module: str) -> NoReturn:
            leaf = module.removeprefix(f"{package.name}.").split(".")[0]
            rows = written_bindings(package.ast)
            raise CompileError(
                f"'{package.name}' defines '{leaf}' and has a submodule '{module}'; "
                f"a program using both is not supported yet", package.name, package.path,
                lineno=next((b.line for stmt in rows.statements
                             for b in rows.statement_bindings(stmt) if b.name == leaf), None))

        types = {name: [t.name for t in [*m.ast.all_records(), *m.ast.all_enums(), *m.ast.protocols]]
                 for name, m in self.modules.items() if not self._plugin_owned(name)}
        nested = {f"{name}.{t}": self.modules[name]
                  for name, held in types.items() for t in held if "." in t}
        for module, held in types.items():
            for t in held:
                if "." not in t and (package := nested.get(f"{module}.{t}")) is not None:
                    refuse(package, module)
            compiled = self.modules[module]
            parent, _, leaf = module.rpartition(".")
            package = self.modules.get(parent)
            cell = package.module_attributes.get(leaf) if package is not None else None
            if (cell is None or cell.binding.defining_module not in (None, parent)
                    or package.ast.directives.native_module
                    or compiled.ast.directives.native_module
                    or self.namespace_map[module]
                    != f"{self.namespace_map[parent]}::{escape_cpp_name(leaf)}"):
                continue
            kind, info = cell.binding.kind, cell.binding.info
            if (kind is SymbolKind.FUNCTION
                    and not any(is_binding(fi) or fi.variant_cpp_name or fi.native_name
                                for fi in info)
                    or kind is SymbolKind.VARIABLE
                    and leaf not in module_native_global_names(package.ast.top_level_stmts)
                    or kind in (SymbolKind.RECORD, SymbolKind.ENUM)
                    and not (enum_info_of(info) or info).is_native):
                refuse(package, module)

    def _map_warning(self, module: str, kind: str, message: str) -> None:
        # The maps are rebuilt for every analysis layer over every module
        # discovered so far; a module's warning is reported once.
        if (module, kind) not in self._map_warnings:
            self._map_warnings.add((module, kind))
            self.diagnostics.append(Diagnostic(DiagnosticLevel.WARNING, message))

    def _is_lib_module(self, compiled: 'CompiledModule') -> bool:
        """Check if a module comes from a library search path (not user code)."""
        if not self.resolver or not compiled.path.is_absolute():
            return False
        for lib_dir in self.resolver.extra_dirs:
            try:
                compiled.path.relative_to(lib_dir)
                return True
            except ValueError:
                continue
        return False

    def _build_include_path_map(self, ns_map: dict[str, str]) -> dict[str, str]:
        """Build module_name -> include path mapping.

        For package __init__ modules with inherited cpp_namespace, derives
        from namespace (e.g. "tpystd::tpy" -> "tpystd/tpy.hpp").
        For private (_-prefixed) submodules with explicit cpp_namespace, uses
        namespace_dir/_leaf.hpp to stay in the same directory tree.
        All other modules use the default module-name-based path.
        """
        ip_map: dict[str, str] = {}
        for name, compiled in self.modules.items():
            # Private submodules with explicit cpp_namespace (sharing their
            # parent's C++ namespace) use namespace_dir/leaf_name.hpp to avoid
            # colliding with the parent's header while staying in the same
            # directory tree (e.g. tpystd::tpy + _types -> tpystd/tpy/_types.hpp).
            if compiled.ast.directives.cpp_namespace is not None:
                leaf = name.rsplit('.', 1)[-1]
                if leaf.startswith('_'):
                    ns = ns_map[name]
                    ip_map[name] = ns.replace('::', '/') + '/' + leaf + '.hpp'
                    continue
            # Derive from namespace if it differs from the default.
            ns = ns_map[name]
            default_ns = default_module_namespace(name)
            if ns != default_ns:
                ip_map[name] = ns.replace('::', '/') + '.hpp'

        # Detect and fix include path collisions: when multiple modules map
        # to the same header (e.g. shared cpp_namespace), disambiguate by
        # appending the module leaf name.
        # Note: module_to_include_path() reads the global _include_path_map
        # which isn't set yet -- it falls through to the name-based default,
        # which is the correct fallback for modules not in ip_map.
        seen: dict[str, str] = {}
        collisions: set[str] = set()
        for name in self.modules:
            path = ip_map.get(name) or module_to_include_path(name)
            if path in seen:
                collisions.add(path)
            seen[path] = name

        for collision_path in collisions:
            for name in self.modules:
                path = ip_map.get(name) or module_to_include_path(name)
                if path == collision_path and name in ip_map:
                    leaf = name.rsplit('.', 1)[-1]
                    base = collision_path.removesuffix('.hpp')
                    new_path = base + '/' + leaf + '.hpp'
                    if new_path in seen and seen[new_path] != name:
                        self._map_warning(
                            name, "include",
                            f"include path collision: '{name}' maps to "
                            f"'{new_path}' which is already used by "
                            f"'{seen[new_path]}'")
                    ip_map[name] = new_path

        return ip_map

    def collect_ext_glue_paths(self) -> list[Path]:
        """Generated CPython extension glue .cpp paths, to add to the link set
        after the per-module codegen loop (populated in write_module_sources)."""
        return list(self._ext_glue_cpp_paths)

    def is_ext_module_build(self) -> bool:
        """True if any compiled module is an ext module -- the build
        emits a PyInit_-exporting .so instead of an executable."""
        return any(c.ast.directives.ext_module for c in self.modules.values())

    def link_entries(self) -> list[tuple[str, str | None]]:
        """The plain `-l` libraries of every module's `__tpy__` "links"
        with their platform filters, deduplicated, in order -- for an
        output that keeps the condition (sources.cmake)."""
        return list(dict.fromkeys(
            entry for compiled in self.modules.values()
            for entry in compiled.ast.directives.link_libs))

    def third_party_entries(self) -> list[tuple[str, str | None]]:
        """The managed third-party libraries of every module's `__tpy__`
        "links" with their platform filters, deduplicated, in order."""
        return list(dict.fromkeys(
            entry for compiled in self.modules.values()
            for entry in compiled.ast.directives.third_party_deps))

    def collect_link_flags(self, target: str) -> list[str]:
        """The `-l` flags of the plain link entries the build `target` (a
        `PLATFORMS` key) admits, deduplicated, in order."""
        return [f"-l{lib}" for lib in admitted_names(self.link_entries(), target)]

    def collect_third_party_deps(self, target: str | None) -> list[str]:
        """The managed third-party library names the build `target` admits,
        deduplicated, in order; every platform's with no target (an output
        that is not built here). Names map to entries in
        ``tpyc.build.third_party._FACTORIES``."""
        return admitted_names(self.third_party_entries(), target)
