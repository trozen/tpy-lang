"""
TurboPython C++ Code Generator

Main orchestrator for generating C++ code from TurboPython AST.
"""

from __future__ import annotations

from types import MappingProxyType
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable, Iterator, Mapping, TextIO, TYPE_CHECKING
import contextlib
import heapq
import io

from ..cpp_names import type_param_cpp_args
from ..typesys import default_read, TpyType, TypeAliasInfo, TypeRegistry, NominalType, SlotKind, UnionType, OwnType, PendingListType, PtrType, NoneType, VoidType, BIGINT, RecordInfo, ProtocolInfo, ModuleRenderEnvs, RenderEnv, active_render_env, ensure_qualified, resolve_int_literals, is_void_like_type, bare_name, has_body, is_binding, RecursiveUnionInfo
from ..identity_map import IdentityMap, IdentitySet
from ..facts import is_published
from ..compilation_context import get_current_compiler, rendering, require_current_compiler
from ..type_def_registry import get_type_def, type_def_of, enum_info_of, protocol_info_of
from ..parse import TpyModule, TpyRecord, TpyFunction, TpyVarDecl, VarLinkage, TpyFieldAccess, TpyEnum
from ..parse.nodes import (TpyArrayLiteral, TpyAssign, TpyAugAssign,
                           TpyBinOp, TpyCall, TpyDictLiteral, TpyIfExpr,
                           TpyMethodCall, TpyReturn, TpySetLiteral,
                           TpySubscript, TpyTupleUnpack, TpyVarargPack,
                           TpyYield, ModuleDirectives, TpyTry, TpyWith)
from ..toolchain import PLATFORMS
from ..resumable_shape import ResumableShape
from .frame_names import recursive_delegation_error
from ..thir.lower.frame import frame_name_of
from ..thir.module import BodyNaming, LoweredModule, ModuleInputs
from .analyzed import AnalyzedModule

from .context import CodeGenContext, CodeGenError, CodeGenOptions, ThirRejectError, module_variable_cpp, module_native_global_names, module_to_cpp_namespace, module_has_cpp_namespace_override, qualified_cpp_name, qualify_native_name, escape_cpp_string, cpp_string_literal_expr, enum_cpp_name
from .types import TypeResolver
from .protocols import ProtocolGenerator
from .records import RecordGenerator, nested_type_qnames
from .functions import (DefaultSite, DefaultUse, FunctionGenerator,
                        declared_as_member,
                        emitted_field_defaults, emitted_param_defaults,
                        lower_default_use)
from . import emit_prims
from .type_resolution import resolve_global_binding_type, resolve_stmt_type_cascade
from .string_dispatch import (
    find_best_discriminator, discriminator_key, case_label,
    STRING_SWITCH_THRESHOLD,
)
from ..symbol_binding import SymbolKind
from ..sema.landings import Boundary, PublishedLandings
from ..thir.faces import rollback_witnesses
from ..thir.reject import (begin_attempt, commit_attempt, defer_or_raise,
                           internal_error, raise_deferred_rejects,
                           reject_or_defer)

if TYPE_CHECKING:
    from ..sema import SemanticAnalyzer
    from ..typesys import ModuleInfo


def _emits_own_cpp(typ: NominalType) -> bool:
    """True if this NominalType's C++ emission bypasses its Python name --
    either via a TypeDef cpp_formatter (builtins like list, str) or via a
    native_name mapping (@native records). In those cases, an imported
    `using PythonName = ...;` alias is dead code: the Python name never
    appears in generated C++."""
    td = type_def_of(typ)
    if td is not None and td.cpp_formatter is not None:
        return True
    return typ.name in active_render_env().native_cpp_names


def _write_settings_include(out: TextIO, header: str, platform: str | None,
                            emitted: set[tuple[str, str | None]]) -> None:
    """One `__tpy__` "includes" entry. A platform-filtered entry is guarded
    by its platform's predefined macro, so the generated C++ is the same
    whatever machine runs tpyc and the build target's preprocessor picks.
    Deduplicated by (header, platform); an unconditional include of the
    header makes its guarded ones redundant."""
    if (header, platform) in emitted or (header, None) in emitted:
        return
    emitted.add((header, platform))
    spelled = header if header.startswith('<') and header.endswith('>') else f'"{header}"'
    if platform is None:
        out.write(f'#include {spelled}\n')
    else:
        out.write(f'#if defined({PLATFORMS[platform].macro})\n'
                  f'#include {spelled}\n'
                  f'#endif\n')


def _native_global_cpp_type(stmt: TpyVarDecl, var_type: TpyType) -> str:
    """A `Final[T] = native_global(...)` binds a constant the runtime
    defines `const` (possibly `constexpr`), so its declaration says so."""
    cpp_type = var_type.to_cpp()
    return f"const {cpp_type}" if stmt.is_final else cpp_type

# Rendered lines (source-echo comments excluded) of a generator `__next__`
# still worth defining inline in `<mod>_inl.hpp`. Measured with the consumer in
# another module, gcc-14 -O3: 29 lines inlined -24%, 41 lines -11%, 53 lines
# -7%, 77 lines -2%, ~84 lines no longer inlined at all; clang-20 inlined none.
_INLINE_NEXT_MAX_LINES = 40


@dataclass
class _ProtocolDeps:
    """Dependency sets computed for protocol ordering."""
    protocol_referenced_records: set[str] = field(default_factory=set)
    bound_protocols: set[str] = field(default_factory=set)
    bound_protocol_records: set[str] = field(default_factory=set)
    early_definition_records: set[str] = field(default_factory=set)
    prereq_protocols: set[str] = field(default_factory=set)
    prereq_protocol_records: set[str] = field(default_factory=set)
    module_record_names: set[str] = field(default_factory=set)
    records_by_name: dict[str, TpyRecord] = field(default_factory=dict)


def _func_needed_class_qnames(func: TpyFunction, registry: TypeRegistry) -> set[str]:
    """Qualified names of what a prototype names inside a class: a nested
    signature type, a default's class-constant owner (`n = Outer.N` spells
    `Outer::N`). A prototype naming any is deferred until those classes are
    complete."""
    out: set[str] = set()
    for _, ptype in func.params:
        nested_type_qnames(ptype, registry, out)
    nested_type_qnames(func.return_type, registry, out)
    for d in map(default_read, func.defaults):
        if isinstance(d, TpyFieldAccess) and d.class_constant_owner is not None:
            out.add(d.class_constant_owner.qualified_name())
    return out


@contextlib.contextmanager
def refuse_or_defer(unit: object) -> Iterator[None]:
    """A unit's own located refusal raised in the block, through the one
    survey deferral (`thir.reject.defer_or_raise`)."""
    try:
        yield
    except CodeGenError as err:
        defer_or_raise(err, unit)


class RenderUnit(Enum):
    """What of a module is lowered or printed, as far as the render env
    goes: the header up to the `using` of the module's own plain union
    aliases (HEADER), the rest of the header (HEADER_TAIL), the .cpp
    (SOURCE), the cycle forward header (FWD_HEADER) and the extension glue
    (GLUE)."""
    HEADER = auto()
    HEADER_TAIL = auto()
    SOURCE = auto()
    FWD_HEADER = auto()
    GLUE = auto()


def env_for(envs: ModuleRenderEnvs, unit: RenderUnit) -> RenderEnv:
    """The render env `unit` lowers and prints under: the declaration env
    for the header up to the module's own union alias `using`s, the body
    env (those aliases spelled by name) for everything printed after."""
    return envs.decl if unit is RenderUnit.HEADER else envs.body


class CodeGenerator:
    """Generates C++ code from TurboPython AST."""

    def __init__(self, analyzer: SemanticAnalyzer, options: CodeGenOptions | None = None):
        self.analyzer = analyzer
        self.options = options or CodeGenOptions()
        self._imported_alias_list: list[tuple[str, str, str, TypeAliasInfo]] | None = None
        self._reexport_bucket_cache: dict | None = None

        # Create context (shared state)
        self.ctx = CodeGenContext(analyzer=analyzer, options=self.options)

        # Create component generators (ordered by dependencies)
        self.protocols = ProtocolGenerator(self.ctx)
        self.types = TypeResolver(self.ctx, self.protocols)
        self.protocols.types = self.types
        self.functions = FunctionGenerator(self.ctx, self.types, self.protocols)
        self.records = RecordGenerator(self.ctx, self.types, self.protocols, self.functions)
        # CPython extension glue (shares the records topo sort for exc-class
        # ordering and the type resolver for exposed-constant types)
        # Imported here, not at module level: extension.py needs this
        # package's context/type_resolution, so an eager import would be a
        # codegen_cpp <-> interop cycle.
        from ..interop.extension import ExtensionGenerator
        self.extension = ExtensionGenerator(self.ctx, self.records, self.types)

        # Async coroutine codegen (state-machine struct + Poll<T> poll())
        from .gen_async import AsyncCoroCodegen
        self.gen_async = AsyncCoroCodegen(
            self.ctx, self.types, self.functions)
        self.records.gen_async = self.gen_async
        # The .cpp-resident genexpr frames by the body creating them, built
        # at first use (`_source_genexprs_of`).
        self._source_genexprs: IdentityMap[TpyFunction | None, list[TpyFunction]] | None = None

    def _body_scope(self, func: TpyFunction | None, lowered: LoweredModule
                    ) -> 'contextlib.AbstractContextManager[None]':
        """The scope body `func` -- a function, a method, a constructor or
        a resumable frame; None for the module init -- lowers in, decided
        once per body and stored (`LoweredModule.body_namings`) for a
        frame's later steps and the print of its closures. A plain body and a
        header frame lower under the declaration env, though the .cpp prints
        them under the body env (TODO.md "Union type argument admission and
        spelling from one fact"); what exists only in the .cpp, under the
        body env. A record's own member hides a type from its plain bodies;
        a frame is a struct of its own."""
        in_source = func is None or self._genexpr_in_source(func)
        plain = func is not None and not (func.is_generator or func.is_async)
        naming = BodyNaming(
            env_for(lowered.render_envs,
                    RenderUnit.SOURCE if in_source else RenderUnit.HEADER),
            plain and self.records.record_shadows(self._method_records.get(func)))
        lowered.body_namings[func] = naming
        return naming.scope()

    def lower_module(self, module: TpyModule, module_name: str = "generated",
                     is_entry_point: bool = True, *,
                     actual_user_modules: set[str],
                     user_module_imports: set[str],
                     implicit_stdlib_modules: set[str],
                     module_cycles: 'Mapping[str, frozenset[str]] | None' = None,
                     inl_modules: 'list[str] | None' = None,
                     emits_inl: bool = False,
                     glue: bool = True) -> LoweredModule:
        """Lower every body and initializer of `module` -- functions,
        methods, constructors, resumable frames and their leaves, `Final`
        globals, class constants, the defaults its declarations print and
        the module init -- into a sealed `LoweredModule`, before any of its
        C++ is printed, in one fixed order (plain bodies, frames and their
        leaves, constant initializers, defaults, the module init). A body
        lowers in its `_body_scope`, every other unit under the render
        env it prints under (`env_for`). `glue`: the extension glue will be
        printed, so its defaults lower too."""
        self.ctx.module_name = module_name
        self.ctx.source_lines = module.source_lines
        self.ctx.module_cycles = module_cycles or {}
        self.ctx.user_module_imports = user_module_imports
        self.ctx.all_user_modules = actual_user_modules
        self.ctx.implicit_stdlib_modules = implicit_stdlib_modules
        # Filter out keyword stubs (@builtin_type classes / @builtin_decorator functions
        # that exist only for import resolution -- no C++ code needed).
        module.records = [
            r for r in module.records
            if not (ri := self.analyzer.registry.get_record(r.name)) or not ri.is_keyword_stub
        ]
        module.functions = [
            f for f in module.functions if not f.builtin_decorator_key
        ]
        envs = self.build_render_env(module)
        lowered = LoweredModule(module_name, envs)
        compiler = require_current_compiler()
        # The channel lowering records placeholder runs and open slot moves
        # on (`storage_write`).
        compiler.lowering_module = lowered
        try:
            lowered.inputs = ModuleInputs(
                module=module, is_entry_point=is_entry_point,
                emits_inl=emits_inl, inl_modules=tuple(inl_modules or ()),
                # The printer picks the module's headers and includes off these:
                # copies the caller and the lowering ctx cannot reach keep them
                # as lowering saw them.
                module_cycles=MappingProxyType(dict(module_cycles or {})),
                user_module_imports=frozenset(user_module_imports),
                all_user_modules=frozenset(actual_user_modules),
                implicit_stdlib_modules=frozenset(implicit_stdlib_modules))
            self.ctx.lowered = lowered
            self._method_records = self._records_of_methods(module)
            self._collect_module_generators(module)
            lowered.same_module_generators = self.gen_async.same_module_generators
            self.ctx.top_level_decls = dict(self.analyzer.ctx.top_level_decls)
            self.ctx.macro_dep_modules = set(self.analyzer.ctx.macro_dep_modules)
            header = env_for(envs, RenderUnit.HEADER)
            with rendering(header):
                self._lower_module_header(module, lowered)
            if not lowered.native:
                frames = self._header_frames(module)
                for func, record_name, _is_async in frames:
                    self._lower_frame(func, record_name, lowered)
                self._lower_frame_leaves(frames, lowered)
                for func in module.functions:
                    if self._genexpr_in_source(func):
                        self._lower_frame(func, None, lowered)
                        self._lower_leaves(func, None, lowered)
                with rendering(header):
                    self._lower_finals(lowered)
                    for record, _shadowed in self._records_in_shadow(module.records):
                        self._lower_class_constants(
                            self.analyzer.registry.get_record(record.name), lowered)
                    self._lower_declaration_defaults(module, lowered)
                if glue and module.directives.ext_module:
                    with rendering(env_for(envs, RenderUnit.GLUE)):
                        for use in self.extension.glue_default_uses(module, module_name):
                            self._lower_default_use(use, lowered)
                with self._body_scope(None, lowered):
                    self._lower_module_init(module, lowered)
            raise_deferred_rejects()
            if not lowered.native:
                # Every unit lowered: each union member sema landed was applied.
                # A native module prints declarations only, no initializer.
                _check_landings_read(self.analyzer.ctx.union_landings)
            lowered.stats.routed_bodies = (len(lowered.thir_functions)
                                           + len(lowered.thir_constructors))
            lowered.seal()
        finally:
            compiler.lowering_module = None
        return lowered

    def _lower_module_header(self, module: TpyModule,
                             lowered: LoweredModule) -> None:
        """Every plain body, and the module's global slots."""
        from ..thir.lower import (
            iter_module_callables as _thir_callables,
            iter_inherited_constructors as _thir_inherited_ctors,
            iter_module_constructors as _thir_ctors,
            lower_constructor as _thir_lower_ctor,
            lower_function as _thir_lower,
            module_native_globals as _thir_native_globals,
        )
        from ..thir.validate import validate_definitions as _thir_validate_definitions

        _ng = _thir_native_globals(module)

        _render_concept = self.protocols.concept_test_cpp

        for f, self_type in _thir_callables(module, self.analyzer):
            # A bodyless binding has no emit at all. A bodied `@dispatch`
            # variant does have one -- the function driver emits it standalone
            # -- so it is lowered like any other body.
            if not has_body(f):
                continue
            if f.is_async or f.is_generator:
                # Resumable-frame bodies lower with their frame
                # (`_lower_frames`), under the "resumable" component.
                continue
            begin_attempt()
            with self._body_scope(f, lowered):
                tf = _thir_lower(f, self.analyzer, self.types.type_to_cpp,
                                 self_type=self_type, native_globals=_ng,
                                 render_resolve=self.types.resolve_type,
                                 render_concept=_render_concept)
            if tf is None:
                reject_or_defer("body", f)
                continue
            lowered.thir_functions[f] = tf
            commit_attempt()
        # The module's bodies together: one definition and at most one access
        # twin per callee identity.
        _thir_validate_definitions(tuple(lowered.thir_functions.values()))
        for rec, init, self_type in _thir_ctors(module, self.analyzer):
            if not has_body(init):
                continue
            begin_attempt()
            with self._body_scope(init, lowered):
                tc = _thir_lower_ctor(rec, init, self.analyzer,
                                      self.types.type_to_cpp,
                                      self_type=self_type,
                                      native_globals=_ng,
                                      render_resolve=self.types.resolve_type,
                                      render_concept=_render_concept)
            if tc is None:
                reject_or_defer("ctor", init,
                                where=f"in the constructor of '{rec.name}'")
                continue
            lowered.thir_constructors[init] = tc
            commit_attempt()
        for rec, inherited in _thir_inherited_ctors(module, self.analyzer):
            lowered.thir_inherited_constructors[rec] = inherited


        from ..parse.nodes import FunctionLinkage
        plan = lowered.globals_plan
        # Collect @native (C++ import) functions for out-of-namespace handling
        plan.native_funcs.extend(f for f in module.functions
                                 if f.linkage == FunctionLinkage.NATIVE)
        # Separate global declarations from other top-level statements early
        # (needed for extern declarations in header)
        # Track seen names and types to handle re-declarations (z = 0; z = 5; -> one global, one assignment)
        # WHICH names get a module slot is sema's verdict, read off
        # `top_level_decls` (`SemanticContext.define_module_global`); this
        # walk only recovers the NODES to emit for them, so the two cannot
        # drift into sema certifying storage the header never declares. A
        # binding made inside a block body at module level, and a synthetic
        # init-scoped temp, are `__tpy_init` locals and are absent there.
        module_slots = self.analyzer.ctx.top_level_decls
        global_decls = plan.global_decls
        final_decls: list[TpyVarDecl] = plan.final_decls
        native_globals: list[TpyVarDecl] = plan.native_globals
        seen_globals: dict[str, TpyType | None] = plan.seen_globals
        for stmt in module.top_level_stmts:
            if isinstance(stmt, TpyVarDecl):
                if stmt.name not in module_slots:
                    # Only a synthetic init-scope temp may be absent: every
                    # other depth-0 declaration is a module slot by sema's own
                    # rule (`is_module_slot_stmt`). Silently skipping one would
                    # emit a header without its storage and surface as an
                    # unlocated g++ error at every use.
                    if not stmt.module_init_local:
                        raise CodeGenError(
                            f"internal: module-level declaration '{stmt.name}' "
                            f"has no module slot; sema did not call "
                            f"define_module_global for it",
                            stmt.loc)
                    continue
                if stmt.name not in seen_globals:
                    # Store the type for this global
                    var_type = resolve_global_binding_type(
                        stmt, self.analyzer, self.types)
                    if isinstance(var_type, OwnType):
                        var_type = var_type.wrapped
                    var_type = resolve_int_literals(var_type, self.analyzer.ctx.default_int_for_literal)
                    seen_globals[stmt.name] = var_type
                    if stmt.linkage != VarLinkage.DEFAULT:
                        native_globals.append(stmt)
                    elif stmt.is_final:
                        final_decls.append(stmt)
                    else:
                        global_decls.append(stmt)
            elif isinstance(stmt, TpyTupleUnpack):
                for i, name in enumerate(stmt.targets):
                    if (name is None or name in seen_globals
                            or name not in module_slots):
                        continue
                    # The module binding sema settled, as for a
                    # declaration: the target's type at this unpack is only
                    # its first binding's.
                    binding = self.analyzer.global_ns.lookup_local(name)
                    var_type = (binding.type if binding is not None
                                and binding.type is not None
                                else stmt.target_types[i])
                    if isinstance(var_type, OwnType):
                        var_type = var_type.wrapped
                    seen_globals[name] = var_type
                    synthetic = TpyVarDecl(
                        name=name, type=var_type, init=None, loc=stmt.loc)
                    global_decls.append(synthetic)

        # Track native global name mappings (Python name -> C/C++ name);
        # the shared helper mirrors the seen_globals dedup above exactly
        # (THIR seeding reads the same map before this method runs).
        self.ctx.native_global_names = module_native_global_names(
            module.top_level_stmts)

        if module.directives.native_module:
            # Declaration-only: nothing past its plain bodies lowers.
            lowered.native = True
            return

        # Store global names for use in expression generation (method/field access)
        lowered.global_names = frozenset(seen_globals.keys())
        # Track Final globals (constexpr/const at namespace scope)
        final_globals = frozenset(stmt.name for stmt in final_decls)
        lowered.final_globals = final_globals
        # Classify globals: non-value-type -> pointer globals (T*)
        # Exclude native globals and final globals
        pointer_globals = {
            name for name, typ in seen_globals.items()
            if typ and not typ.is_value_type()
            and not typ.needs_wrapper()
            and name not in self.ctx.native_global_names
            and name not in final_globals
        }
        # Also include imported non-value-type globals
        for name, cell in (self.analyzer.ctx.module_attributes or {}).items():
            bd = cell.binding
            if bd.kind != SymbolKind.VARIABLE or bd.defining_module is None:
                continue
            binding = self.ctx.analyzer.global_ns.lookup_local(name)
            if binding and binding.type and not binding.type.is_value_type() and not binding.type.needs_wrapper():
                pointer_globals.add(name)
        lowered.pointer_globals = frozenset(pointer_globals)
        lowered.native_global_names = dict(self.ctx.native_global_names)

    def _lower_module_init(self, module: TpyModule,
                           lowered: LoweredModule) -> None:
        """The module init (`__tpy_init`), lowered from the module's
        top-level statements."""
        from ..thir.lower import lower_top_level as _thir_lower_top
        from ..thir.nodes import THIRNoOpStmt
        seen_globals = lowered.globals_plan.seen_globals
        init_info = self.analyzer.registry.get_module(lowered.module_name)
        # Exclude Final globals from init pre-seeding (they live at namespace scope)
        init_globals = {k: v for k, v in seen_globals.items()
                        if k not in self.ctx.final_globals}
        begin_attempt()
        top = _thir_lower_top(
            module, self.analyzer, init_globals,
            final_types={k: v for k, v in seen_globals.items()
                         if k in self.ctx.final_globals},
            render_type=self.types.type_to_cpp,
            render_resolve=self.types.resolve_type,
            render_concept=self.protocols.concept_test_cpp,
            import_init_calls=init_info.init_calls)
        if top is None:
            reject_or_defer("top_level", module)
        else:
            lowered.thir_top_level = top
            commit_attempt()
            # Importers skip the init of a module decided to do no work, so
            # its lowered init must hold nothing: anything else would never
            # run.
            if (not init_info.init_does_work()
                    and not all(isinstance(s, THIRNoOpStmt) for s in top.body)):
                raise CodeGenError(
                    f"internal: module '{lowered.module_name}' was decided to "
                    f"do no init work, but its module-level code lowers to "
                    f"statements")

    def print_module(self, analyzed: 'AnalyzedModule') -> tuple[str, str]:
        """Print the C++ header and source of a module lowered ahead
        (`lower_module`), reading only the lowered module, the MIR verdicts
        and the print options. Called on a generator that lowered nothing:
        what the printer needs is on the `LoweredModule`."""
        lowered = analyzed.lowered
        inputs = lowered.inputs
        module = inputs.module
        module_name = lowered.module_name
        self.analyzed = analyzed
        self.render_envs = lowered.render_envs
        self.ctx.lowered = lowered
        self.ctx.module_name = module_name
        self.ctx.source_lines = module.source_lines
        self.ctx.module_cycles = inputs.module_cycles
        self.ctx.user_module_imports = inputs.user_module_imports
        self.ctx.all_user_modules = inputs.all_user_modules
        self.ctx.implicit_stdlib_modules = inputs.implicit_stdlib_modules
        self.ctx.top_level_decls = dict(self.analyzer.ctx.top_level_decls)
        self.ctx.macro_dep_modules = set(self.analyzer.ctx.macro_dep_modules)
        self.ctx.native_global_names = dict(lowered.native_global_names)
        self.gen_async.same_module_generators = lowered.same_module_generators
        self.inl_header_code: str | None = None
        self._inl_bodies = io.StringIO()
        self._emits_inl = inputs.emits_inl
        self._source_genexprs: IdentityMap[TpyFunction | None, list[TpyFunction]] | None = None
        self._method_records = self._records_of_methods(module)
        self._inl_modules = list(inputs.inl_modules)
        self._init_info = self.analyzer.registry.get_module(module_name)
        if lowered.native:
            # Native modules are declaration-only -- no .hpp; their
            # `__tpy__` "includes" are propagated to importing modules. A
            # .cpp holds the init when its imports do work.
            if not self._init_info.init_does_work():
                return "", ""
            return "", self.functions.gen_native_module_init_source(
                self._init_info.init_callees())
        with contextlib.ExitStack() as stack:
            stack.enter_context(rendering(env_for(self.render_envs,
                                                  RenderUnit.HEADER)))
            self._render_stack = stack
            return self._print_module(module, module_name, inputs.is_entry_point,
                                      inputs.emits_inl)

    def _print_module(self, module: TpyModule, module_name: str,
                      is_entry_point: bool,
                      emits_inl: bool) -> tuple[str, str]:
        plan = self.ctx.lowered.globals_plan
        global_decls, final_decls = plan.global_decls, plan.final_decls
        native_globals, seen_globals = plan.native_globals, plan.seen_globals
        hpp = io.StringIO()
        cpp = io.StringIO()
        self._native_init_targets = [
            t for t in self._init_info.init_callees()
            if (info := self.analyzer.registry.get_module(t)) is not None
            and info.is_native_module]

        self._write_header_preamble(hpp, plan.native_funcs, native_globals, directives=module.directives,
                                    fwd_includes=self._fwd_owned_includes(module))

        self._write_source_preamble(cpp, module)

        # Generate protocol ordering and forward declarations
        record_order = self._generate_protocol_ordering(
            hpp, module, global_decls, final_decls, seen_globals)

        # Generate global definitions in source (before functions)
        for stmt in global_decls:
            self.functions.gen_global_decl(cpp, stmt)
        cpp.write("\n")

        # Generate function definitions (skip template functions -- defined in header)
        for func in module.functions:
            if self._genexpr_in_source(func):
                continue    # emitted above the body that creates it
            if func.is_generator:
                if self._resumable_generator_eligible(func, None):
                    # Generator lowered onto the resumable frame. Non-template
                    # generators emit the __next__ body (see
                    # _emit_generator_next) + finally helpers + factory here;
                    # templated ones (generic / protocol-typed params)
                    # emit inline in the header instead (see the
                    # struct-definition pass), so skip them here.
                    if not self.gen_async._is_templated_coro(func):
                        self._emit_generator_next(cpp, func, None)
                        self.gen_async.gen_coro_finally_top_def(cpp, func)
                        cpp.write("\n")
                        self.gen_async.gen_factory(cpp, func)
                        cpp.write("\n")
                continue
            if func.is_async:
                # Templates are emitted inline in the header (same rule as
                # template functions). For non-template async coros, emit
                # poll() body, optional __finally_top(), and the factory
                # function in the .cpp. `_is_templated_coro` (not bare
                # type_params) so a protocol-typed param -- which also makes
                # the struct a template -- routes to the header, not an
                # out-of-line .cpp body that would fail to link.
                if not self.gen_async._is_templated_coro(func):
                    self.gen_async.gen_coro_poll_def(cpp, func)
                    cpp.write("\n")
                    self.gen_async.gen_coro_finally_top_def(cpp, func)
                    cpp.write("\n")
                    self.gen_async.gen_factory(cpp, func)
                    cpp.write("\n")
                continue
            if not self._function_body_in_source(func):
                continue
            self._emit_source_genexprs(cpp, module, [func])
            self.functions.gen_function_def(cpp, func)
            cpp.write("\n")

        # Method generator __next__() / async __poll__() definitions
        for record in module.all_records():
            for method in record.methods:
                if method.is_generator:
                    # Eligibility is True-or-raises for a generator method;
                    # the call also builds + caches the CFG. Non-template
                    # methods emit the __next__ body (_emit_generator_next)
                    # and finally-top here (templated ones emit inline next to
                    # the struct in the .hpp, see below).
                    if (self._resumable_generator_eligible(method, record.name)
                            and not self.gen_async._is_templated_coro(method, record.name)):
                        self._emit_generator_next(cpp, method, record.name)
                        self.gen_async.gen_coro_finally_top_def(
                            cpp, method, record_name=record.name)
                        cpp.write("\n")
                elif method.is_async and not self.gen_async._is_templated_coro(method, record.name):
                    # Non-template async methods: poll body lands in .cpp.
                    # Template async methods (type params OR a protocol-typed
                    # param) have their poll body emitted inline next to the
                    # struct in the .hpp (see above).
                    self.gen_async.gen_coro_poll_def(
                        cpp, method, record_name=record.name)
                    cpp.write("\n")
                    self.gen_async.gen_coro_finally_top_def(
                        cpp, method, record_name=record.name)
                    cpp.write("\n")

        # Non-trivial method bodies live in the .cpp (matches free-function
        # placement). Trivial bodies stay in the .hpp -- emitted earlier by
        # the matching `mode="def_hpp"` pass in `_generate_protocol_ordering`.
        # A nested record's method definitions sit with its outermost record's.
        family: dict[str, list[TpyFunction]] = {}
        for record in module.all_records():
            family.setdefault(record.name.split(".")[0], []).extend(record.methods)
        for record in record_order:
            self._emit_source_genexprs(cpp, module, family.get(record.name, []))
            self.records.gen_record_method_defs(cpp, record, mode="def_cpp")

        # Generate module init function and main()
        # Always generate __tpy_init for global initialization (Python semantics)
        # Pass ALL top-level statements to init function (including globals)
        # Note: has_user_main=False because users should call main() explicitly at top level,
        # either as `main()` or `if __name__ == "__main__": main()`
        self.functions.gen_module_init_decl(hpp)
        # Pass module name for __name__ variable initialization
        tpy_module_name = self.analyzer.ctx.module_name
        # Imports are now included in top_level_stmts as TpyImport nodes
        # They get emitted as __tpy_init() calls in statement order (Python semantics)
        # Exclude Final globals from init pre-seeding (they live at namespace scope)
        init_globals = {k: v for k, v in seen_globals.items() if k not in self.ctx.final_globals}
        self._emit_source_genexprs(cpp, module, [None])
        # The check above makes a no-work init empty, and an empty init run
        # twice still runs nothing, so it needs no guard.
        self.functions.gen_module_init(
            cpp, module.top_level_stmts, init_globals,
            has_user_main=False, module_name=tpy_module_name,
            guarded=self._init_info.init_does_work())
        # Only generate C++ main() for entry point module
        if is_entry_point:
            self.functions.gen_main(cpp, no_main=self.options.no_main)
        else:
            # For non-entry-point modules, just close the namespace
            self.functions.gen_namespace_close(cpp)

        self._write_header_epilogue(hpp)

        if emits_inl:
            self.inl_header_code = self._inl_header(module)
        elif self._inl_bodies.getvalue():
            raise CodeGenError(
                f"module '{module_name}' emitted inline generator bodies "
                f"but was not told to emit {module_name}_inl.hpp")

        return hpp.getvalue(), cpp.getvalue()

    def _records_of_methods(self, module: TpyModule) -> 'IdentityMap[TpyFunction, TpyRecord]':
        """The record each method of `module` belongs to."""
        records: IdentityMap[TpyFunction, TpyRecord] = IdentityMap()
        for record in module.all_records():
            for method in record.methods:
                records[method] = record
        return records

    # -- Lowering ahead of printing ---------------------------------------

    def _lower_finals(self, lowered: LoweredModule) -> None:
        """Each `Final` global's initializer, in declaration order. The name
        itself is excluded from its own scope: sema rejects a self- or
        forward-reference, so admitting it would seed a binding no
        initializer can legally read."""
        from ..thir.constants import final_global_scope, lower_constant_node
        for stmt in lowered.globals_plan.final_decls:
            var_type = self.functions._resolve_global_type(stmt)
            scope = final_global_scope(
                self.ctx.analyzer,
                (n for n in self.ctx.final_globals if n != stmt.name))
            begin_attempt()
            init = lower_constant_node(
                stmt.init, var_type, self.ctx.analyzer, const_scope=scope,
                render_type=self.types.type_to_cpp,
                render_resolve=self.types.resolve_type)
            if init is None:
                reject_or_defer("final_global",
                                where=f"in the initializer of '{stmt.name}'",
                                loc=stmt.loc)
                continue
            commit_attempt()
            lowered.final_inits[stmt] = init

    def _header_frames(self, module: TpyModule
                       ) -> 'list[tuple[TpyFunction, str | None, bool]]':
        """Every resumable frame the header defines -- (function, owning
        record, async) -- in the order its struct is forward-declared: free
        functions, then methods."""
        frames = [(func, None, func.is_async) for func in module.functions
                  if (func.is_generator or func.is_async)
                  and not self._genexpr_in_source(func)]
        frames += [(method, record.name, method.is_async)
                   for record in module.all_records()
                   for method in record.methods
                   if method.is_generator or method.is_async]
        return frames

    def _lower_frame(self, func: TpyFunction, record_name: str | None,
                     lowered: LoweredModule) -> None:
        """Publish `func`'s resumable frame, of the shape the function is,
        with its signature's admission check where its template header
        asked it: an async frame's before the frame builds, a generator's
        after."""
        with refuse_or_defer(func), self._body_scope(func, lowered):
            if func.is_async:
                self.gen_async.check_protocol_params(func)
            frame = self.gen_async.build_frame(func, record_name)
            if not func.is_async:
                self.gen_async.check_protocol_params(func)
            lowered.thir_resumable_frames[func] = frame

    def _lower_leaves(self, func: TpyFunction, record_name: str | None,
                      lowered: LoweredModule) -> None:
        """Lower the leaves of `func`'s frame body (`lower_resumable`) after
        the frame's own admission check; a refused body (or a frame a
        survey refused) stores None."""
        if func not in lowered.thir_resumable_frames:
            lowered.thir_resumables[func] = None
            return
        naming = lowered.body_namings[func]
        refused = True
        with refuse_or_defer(func), naming.scope():
            self.gen_async._refuse_unbacked_locals(func)
            refused = False
        if refused:
            lowered.thir_resumables[func] = None
            return
        begin_attempt()
        refused = True
        with refuse_or_defer(func), naming.scope():
            leaves = self.gen_async.lower_leaves(
                lowered.thir_resumable_frames[func])
            refused = False
        if refused:
            # Its witnesses count for no printed body.
            rollback_witnesses()
            lowered.thir_resumables[func] = None
            return
        lowered.thir_resumables[func] = leaves
        if leaves is None:
            reject_or_defer("resumable", func)
            return
        commit_attempt()

    def _lower_frame_leaves(self,
                            frames: 'list[tuple[TpyFunction, str | None, bool]]',
                            lowered: LoweredModule) -> None:
        """Lower the leaves of every header frame (`_header_frames`), then
        order the frame structs so each by-value-embedded callee precedes
        its consumer (`resumable_order`).

        Seed order -- async methods, async free, generator free, generator
        methods (each in record/method or source order) -- fed to a STABLE
        topological sort (Kahn's, ready node of smallest seed index first):
        a unit prints in its seed slot unless a dependency forces it later,
        so dependency-free modules keep a fixed, readable order. A genuine
        cycle (mutually recursive inline await, generator self-delegation)
        can't be ordered (cyclic by-value embedding is infinite-size) and is
        rejected with a clean diagnostic."""
        units = sorted(frames, key=lambda unit: (
            (0 if unit[1] is not None else 1) if unit[2]
            else (2 if unit[1] is None else 3)))
        n = len(units)
        if n == 0:
            return
        index = {(frame_name_of(self.ctx.analyzer, f, rn), rn): i
                 for i, (f, rn, _) in enumerate(units)}
        # deps[i] = same-module units whose struct unit i embeds by value (so
        # their definition must precede i's). Cross-module / builtin targets
        # resolve to no index entry and are already complete via their
        # included header.
        deps: list[set[int]] = [set() for _ in range(n)]
        dependents: list[list[int]] = [[] for _ in range(n)]
        for i, (f, rn, is_async) in enumerate(units):
            self._lower_leaves(f, rn, lowered)
            # A refused body (a survey goes on) embeds what its frame does.
            leaves = lowered.thir_resumables[f]
            frame = lowered.thir_resumable_frames.get(f)
            edges = (leaves.embedding_edges if leaves is not None
                     else frame.embedding_edges if frame is not None else ())
            for name, owner in edges:
                j = index.get((name, owner))
                # A self-edge (a coro that inline-awaits itself, a generator
                # that delegates to itself) is kept on purpose: it's a 1-cycle
                # the sort detects and rejects, since the by-value embedding
                # would be infinite-size -- same constraint as mutual
                # recursion.
                if j is not None:
                    deps[i].add(j)
        for i in range(n):
            for d in deps[i]:
                dependents[d].append(i)

        indeg = [len(deps[i]) for i in range(n)]
        ready = [i for i in range(n) if indeg[i] == 0]
        heapq.heapify(ready)
        order: list[int] = []
        while ready:
            i = heapq.heappop(ready)
            order.append(i)
            for k in dependents[i]:
                indeg[k] -= 1
                if indeg[k] == 0:
                    heapq.heappush(ready, k)
        if len(order) != n:
            stuck = next(i for i in range(n) if indeg[i] > 0)
            # A generator can't await, so a cycle through a generator is
            # generator-only -- the stuck unit's kind picks the right wording.
            err = (CodeGenError(
                    f"recursive coroutine embedding involving "
                    f"'{units[stuck][0].name}' is not supported: an inline-"
                    f"awaited or bound coroutine is stored by value in the "
                    f"enclosing frame, so the cycle would be infinite-size. "
                    f"Break the recursion by driving one side through "
                    f"asyncio.create_task (the Task provides the heap "
                    f"indirection) or restructure.",
                    loc=units[stuck][0].loc)
                   if units[stuck][2]
                   else recursive_delegation_error(units[stuck][0].name,
                                                   loc=units[stuck][0].loc))
            defer_or_raise(err, units[stuck][0])
            # A survey prints nothing: the cycle's units keep seed order.
            order = order + [i for i in range(n) if i not in order]
        lowered.resumable_order = [units[i] for i in order]

    def _records_in_shadow(self, records: 'list[TpyRecord]',
                           shadowed: bool = False
                           ) -> 'Iterator[tuple[TpyRecord, bool]]':
        """Every non-native record of `records` and its nested ones, each
        yielded inside the shadow context its declaration prints in
        (`RecordGenerator.gen_record_decl`: a nested record inherits its
        outer record's), with whether that context qualifies local types."""
        for record in records:
            if self.records._is_native(record):
                continue
            shadows = self.records.record_shadows(record)
            with self.records.record_shadow_context(record):
                yield from self._records_in_shadow(record.nested_records,
                                                   shadowed or shadows)
                yield record, shadowed or shadows

    def _lower_declaration_defaults(self, module: TpyModule,
                                    lowered: LoweredModule) -> None:
        """Every default a declaration prints (`emitted_param_defaults`,
        `emitted_field_defaults`, `delegating_ctor_slots`), lowered once per
        landing: a free function's or frame factory's, a record's fields',
        constructor's, delegating zero-argument constructor's and declared
        members'; with the refusals of the defaults no C++ declaration
        prints (`check_default_ctor`, `check_short_calls`). A frame
        constructor prints its parameters' defaults again, outside any
        record: the value lowered for the declaration serves it, except for
        a method of a record whose declaration qualifies local types
        (`qualify_shadowed_nominals`), where it lowers again without (the
        FRAME use)."""
        for func in module.functions:
            if not self._genexpr_in_source(func):
                for use in self._param_default_uses(func, DefaultSite.DECL):
                    self._lower_default_use(use, lowered)
        shadowed_frames: IdentitySet = IdentitySet()
        for record, shadowed in self._records_in_shadow(module.records):
            info = self.analyzer.registry.get_record(record.name)
            for use in emitted_field_defaults(self.ctx, info):
                self._lower_default_use(use, lowered)
            init = record.init_method
            if init is not None and init.params:
                self.records.check_default_ctor(record)
                for use in self._param_default_uses(init, DefaultSite.DECL,
                                                    ctor=True):
                    self._lower_default_use(use, lowered)
                for use in self._delegated_default_uses(record):
                    decl = lowered.default(use.landing, DefaultSite.DECL)
                    if decl is not None:
                        lowered.store_default(use.landing,
                                              DefaultSite.DELEGATE, decl)
                    else:
                        self._lower_default_use(use, lowered)
            for method, _member, _entry in self.records.planned_members(record):
                if shadowed and (method.is_generator or method.is_async):
                    shadowed_frames.add(method)
                for use in self._param_default_uses(method, DefaultSite.DECL):
                    self._lower_default_use(use, lowered)
        self.records.check_short_calls(module.records)
        for func, _record_name, _is_async in lowered.resumable_order:
            for use in self._param_default_uses(func, DefaultSite.FRAME):
                if func in shadowed_frames:
                    self._lower_default_use(use, lowered)
                else:
                    lowered.store_default(use.landing, DefaultSite.FRAME,
                                          lowered.default(use.landing,
                                                          DefaultSite.DECL))

    def _lower_class_constants(self, record_info: 'RecordInfo | None',
                               lowered: LoweredModule) -> None:
        """A class body's constant initializers in declaration order; each
        is in scope for the ones after it (`DOUBLE: Final[int32] = BASE *
        2`), on top of the module's Final globals."""
        from ..thir.constants import (add_constant_scope_entry,
                                      final_global_scope, lower_constant_node)
        if (record_info is None or record_info.is_native
                or not record_info.class_constants):
            return
        const_scope = final_global_scope(self.ctx.analyzer,
                                         self.ctx.final_globals)
        for cc_name, cc_fld in record_info.class_constants.items():
            if cc_fld.default_expr is None:
                continue
            begin_attempt()
            init = lower_constant_node(
                cc_fld.default_expr, cc_fld.type, self.ctx.analyzer,
                const_scope=const_scope,
                render_type=self.types.type_to_cpp,
                render_resolve=self.types.resolve_type,
                qualify=lambda module, name: module_variable_cpp(
                    self.ctx.analyzer.registry, module, name)[0])
            if init is None:
                reject_or_defer("class_const",
                                where=f"in the initializer of '{cc_name}'",
                                loc=cc_fld.loc)
            else:
                commit_attempt()
                lowered.class_constants[cc_fld] = init
            add_constant_scope_entry(const_scope, cc_name, cc_fld.type,
                                     self.ctx.analyzer)

    def _param_default_uses(self, func: TpyFunction, site: DefaultSite, *,
                            ctor: bool = False) -> 'Iterator[DefaultUse]':
        """The parameter defaults `func`'s declaration at `site` prints;
        `ctor`: it is a record's constructor."""
        member = declared_as_member(func, ctor)
        if ((func.is_generator or func.is_async)
                and func not in self.ctx.lowered.thir_resumable_frames):
            return  # a survey refused the frame
        for i, expr, ptype, landing in emitted_param_defaults(self.ctx, func,
                                                              member):
            yield DefaultUse(expr, ptype, SlotKind.PARAM, func, i, landing,
                             site)

    def _delegated_default_uses(self, record: TpyRecord
                                ) -> 'Iterator[DefaultUse]':
        """The defaults record's delegating zero-argument constructor
        passes its `__init__` one (`delegating_ctor_slots`)."""
        init = record.init_method
        for arg in self.records.delegating_ctor_slots(record):
            if arg.default is None:
                continue
            landing = self.analyzer.ctx.default_landings.get(
                SlotKind.PARAM, init, arg.index)
            if (landing is None
                    or landing.module != self.analyzer.ctx.module_name):
                continue  # its print raises the internal error
            yield DefaultUse(arg.default, arg.ptype, SlotKind.PARAM, init,
                             arg.index, landing, DefaultSite.DELEGATE)

    def _lower_default_use(self, use: 'DefaultUse',
                           lowered: LoweredModule) -> None:
        """Lower one printed default; a refused one is the diagnostic its
        print raised."""
        try:
            lowered.store_default(use.landing, use.site, lower_default_use(
                self.ctx, use, render_type=self.types.type_to_cpp))
        except ThirRejectError as err:
            defer_or_raise(err)

    def build_render_env(self, module: TpyModule) -> ModuleRenderEnvs:
        """How `module`'s C++ spells the types it names (`RenderEnv`): its
        own native and nested types, every imported type by its qualified
        name, the unions that render by an alias and the qualified
        spellings a shadowing member needs. `decl` is the env its
        declarations print under; `body` adds the module's own plain union
        aliases, which spell by name once the header has declared their
        `using` (everything printed after it, `print_module`). The only
        writer of render tables: each is filled here, in this order, then
        frozen."""
        native_cpp_names: dict[str, str] = {}
        union_alias_names: dict[tuple[TpyType, ...], str] = {}
        wrapper_cpp_by_key: dict[tuple[str, str], str] = {}
        local_qualified: dict[str, str] = {}

        def register_native(py_name: str, cpp_name: str) -> None:
            native_cpp_names[py_name] = ensure_qualified(cpp_name)

        # Every other module's recursive alias renders by its declaration's
        # qname: a reference carries the declaration, not a local spelling.
        work = RenderEnv(native_cpp_names, union_alias_names,
                         wrapper_cpp_by_key, local_qualified,
                         (self.analyzer.ctx.module_name,
                          frozenset(self.ctx.all_user_modules)))
        # A type rendered while the tables fill reads what is filled so far.
        with rendering(work):
            # A nested type ("Outer.Inner" -> "Outer::Inner") is written directly:
            # `register_native` would add the "::" prefix of a cross-module
            # reference.
            registry = self.analyzer.registry
            own_types: list[tuple[str, RecordInfo | TpyType | ProtocolInfo | None]] = []
            for record in module.all_records():
                record_info = registry.get_record(record.name)
                if "." in record.name:
                    native_cpp_names[record.name] = record.name.replace(".", "::")
                elif record_info and record_info.is_native and record_info.native_name:
                    register_native(record.name, record_info.native_name)
                own_types.append((record.name, record_info))
            # @native enums: register their canonical C++ qname so type-position
            # renderings (`Optional[E]`, `list[E]`, function signatures) resolve
            # to `ns::E` instead of `tpyapp::<module>::E`.
            for enum in module.all_enums():
                enum_type = registry.get_enum(enum.name)
                if "." in enum.name:
                    native_cpp_names[enum.name] = enum.name.replace(".", "::")
                elif enum.is_native and enum_type is not None:
                    einfo = enum_info_of(enum_type)
                    if einfo is not None and einfo.native_name:
                        register_native(enum.name, einfo.native_name)
                own_types.append((enum.name, enum_type))
            for protocol in module.protocols:
                if protocol.is_dynamic and not protocol.cpp_concept:
                    td = get_type_def(f"{self.analyzer.ctx.module_name}.{protocol.name}")
                    own_types.append((protocol.name, td.protocol if td is not None else None))
            # The module's own types by qname too: the loops below add other
            # modules' types by short name, an unbound or star-hidden one
            # included, which must not answer for an own type.
            for name, info in own_types:
                if info is not None and (qname := info.qualified_name()) not in (
                        None, registry.get_builtin_type_key(name)):
                    native_cpp_names[qname] = native_cpp_names.get(name, name)
            # Register C++ names for imported records/enums using their canonical
            # (declaring-module) qname. NominalType.to_cpp() consults these when it
            # has no qname-based formatter on hand. Iterate the full record/enum
            # registries; imported_*_qualification filters out locals and builtins.
            current_module = self.analyzer.ctx.module_name
            for local_name, record_info in self.analyzer.registry.records.items():
                if record_info.is_native and record_info.native_name:
                    register_native(local_name, record_info.native_name)
                    continue
                if record_info.is_native:
                    continue
                qual = self.analyzer.registry.imported_record_qualification(
                    local_name, current_module)
                if qual is not None:
                    register_native(local_name, qualified_cpp_name(*qual))
            # Also key cross-module user records by their canonical qname so
            # NominalType.to_cpp() (qname-first) disambiguates two records sharing
            # a short name from different modules -- the short-name `records` dict
            # holds only one of them, so the loop above can't reach the other.
            for qname, record_info in self.analyzer.registry._user_qname_index.items():
                if record_info.is_native:
                    continue  # native records use their globally-unique native_name
                qual = self.analyzer.registry.record_qualification(record_info, current_module)
                if qual is not None:
                    register_native(qname, qualified_cpp_name(*qual))
            # Qualified spellings for LOCAL records/enums, keyed by qname. Used only
            # under `qualify_shadowed_nominals` (a record whose member shadows a
            # same-named type); default rendering stays the bare short name.
            # Value namespace uses the CODEGEN module name (the one the struct is
            # emitted in, e.g. `repro` for a run entry point), not the analyzer's
            # logical module name (`__main__`); the qname KEY stays the analyzer's.
            emit_module = self.ctx.module_name
            # Per-module: only the current module's local types can be shadowed by
            # its own members (cross-module refs already qualify via native_cpp_names),
            # so a stale entry from another module must not trip the collision gate.
            for local_name, record_info in self.analyzer.registry.records.items():
                if record_info.is_native:
                    continue
                if self.analyzer.registry.imported_record_qualification(
                        local_name, current_module) is None:
                    local_qualified[record_info.qualified_name()] = \
                        qualified_cpp_name(emit_module, local_name)
            for enum in module.all_enums():
                enum_type = self.analyzer.registry.get_enum(enum.name)
                if enum_type is None:
                    continue
                einfo = enum_info_of(enum_type)
                if einfo is not None and einfo.is_native:
                    continue
                qname = enum_type.qualified_name()
                if qname is not None:
                    local_qualified[qname] = qualified_cpp_name(emit_module, enum.name)
            # Local @dynamic protocols render as a bare base-class name (get_dynamic_
            # base_name), so a member shadowing one needs the qualified spelling too.
            for local_name, proto_info in \
                    self.analyzer.registry._protocols_by_local_name.items():
                if not proto_info.is_dynamic or proto_info.cpp_concept:
                    continue  # @native+@dynamic use their cpp_concept name
                if self.analyzer.registry.imported_protocol_qualification(
                        local_name, current_module) is not None:
                    continue  # imported -> already handled via native_cpp_names
                local_qualified[f"{proto_info.module}.{local_name}"] = \
                    qualified_cpp_name(emit_module, local_name)
            # A local recursive alias names its wrapper struct, which a body
            # name may shadow as it may a record: keyed as its type looks it up
            # (a generic instance by its qname, a plain union by its wrapper).
            for alias_name in module.recursive_union_names:
                entry = module.type_aliases.get(alias_name)
                if entry is None:
                    continue
                info = None if entry[2] else entry[0].wrapper_info()
                key = (f"{info.origin}.{info.name}" if info is not None
                       else f"{current_module}.{alias_name}")
                local_qualified[key] = qualified_cpp_name(emit_module, alias_name)
            # Cross-module @dynamic protocols (e.g. `Awaker` imported into
            # `asyncio._executor` from `tpy.coro`) need the same `native_cpp_names`
            # qualification as user records: `NominalType.to_cpp()` consults the
            # map for protocol short names too. Locally-defined @dynamic protocols
            # skip this registration so same-module references emit the bare name.
            # Static protocols are excluded -- they monomorphize and never surface
            # as a runtime C++ type.
            for local_name, proto_info in self.analyzer.registry._protocols_by_local_name.items():
                # @native + @dynamic protocols (e.g. `Throwable` which lives in
                # runtime/cpp/include/tpy/throwable.hpp as ::tpy::Throwable) get
                # their cpp_concept name as the C++ rendering, both for the
                # defining module and for any module that imports them. The
                # imported_protocol_qualification path would otherwise route
                # through the codegen-emitted namespace (`tpystd::tpy::Throwable`)
                # which doesn't exist for @native+@dynamic protocols.
                if proto_info is not None and proto_info.cpp_concept and proto_info.is_dynamic:
                    register_native(local_name, proto_info.cpp_concept)
                    continue
                qual = self.analyzer.registry.imported_protocol_qualification(
                    local_name, current_module)
                if qual is not None:
                    register_native(local_name, qualified_cpp_name(*qual))
            # `submod.X` (after `from pkg import submod`) doesn't import X by
            # short name, so the loop above misses it. Walk each registered
            # dep module's exports to register cross-module qualified names.
            # Locally-defined record short names are excluded so a same-named
            # peer record in a registered dep module never shadows the local
            # `Foo`'s unqualified emission. Without this guard, a workspace
            # that registers all modules into a shared dict (or any path that
            # transitively pulls a peer module with a colliding short name)
            # would misqualify the local record.
            # Two cross-module record cases handled in one walk:
            #   (a) Plain user records imported from a peer module -- qualify
            #       through `record_info.module`.
            #   (b) `@builtin_type`-with-body records (Task and future
            #       siblings) whose stub claims a well-known qname like
            #       `tpy.Task` but whose body lives in a `"cpp_namespace"`-
            #       tagged module (e.g. `asyncio._executor`). These would
            #       otherwise mis-qualify as `tpyapp::<module>::Name`, so the
            #       defining_module + cpp_namespace override path is required.
            # Common skips (already registered, local shadow, @native rename)
            # apply to both; the case split determines which module to qualify
            # through.
            local_short_record_names = {r.name for r in module.records}
            for dep_module in self.analyzer.registry.modules.values():
                if (dep_module.name == current_module
                        or dep_module.name not in self.ctx.all_user_modules):
                    continue
                for short, record_info in dep_module.records.items():
                    if short in native_cpp_names:
                        continue
                    if short in local_short_record_names:
                        continue
                    if record_info.is_native:
                        # @native rename handled above; skip whether or not
                        # native_name is set.
                        continue
                    if record_info.builtin_type_key:
                        # Case (b)
                        if record_info.is_keyword_stub:
                            continue
                        defining = record_info.defining_module
                        if not defining:
                            continue
                        if not module_has_cpp_namespace_override(defining):
                            continue
                        register_native(
                            short, qualified_cpp_name(defining, short))
                    else:
                        # Case (a)
                        if dep_module.is_builtin:
                            continue
                        if record_info.module is None or record_info.module == current_module:
                            continue
                        register_native(
                            short, qualified_cpp_name(record_info.module, short))
                # An enum reached through a module path (`m.Color`) is imported
                # by no short name: key its spelling by qname, the slot
                # `NominalType` reads first.
                if dep_module.is_builtin:
                    continue
                for enum_type in dep_module.enums.values():
                    qname = enum_type.qualified_name()
                    einfo = enum_info_of(enum_type)
                    if qname is None or qname in native_cpp_names or einfo is None:
                        continue
                    if (not (einfo.is_native and einfo.native_name)
                            and einfo.module_name in (None, current_module)):
                        continue
                    register_native(
                        qname, enum_cpp_name(enum_type, current_module, einfo=einfo))
                # The same for a @dynamic protocol, whose short name another
                # module's may take.
                for proto_info in dep_module.protocols.values():
                    if (proto_info.is_dynamic and not proto_info.cpp_concept
                            and proto_info.module not in (None, "", current_module)):
                        register_native(proto_info.qualified_name(), qualified_cpp_name(
                            proto_info.module, proto_info.name))
            # A module-local enum declaration must win its own canonical name --
            # the "also map the canonical name" step below is unconditional
            # otherwise, so it would clobber `native_cpp_names[name]` with the
            # FOREIGN qualified spelling whenever this module also declares its
            # own unrelated enum sharing that short name (an aliased import's
            # canonical name colliding with a local declaration).
            local_enum_names = {e.name for e in module.all_enums()}
            for local_name in list(self.analyzer.registry.enums.keys()):
                qual = self.analyzer.registry.imported_enum_qualification(
                    local_name, current_module)
                if qual is None:
                    continue
                # @native imported enums: use their canonical C++ qname, not
                # the module-qualified spelling.
                enum_type = self.analyzer.registry.get_enum(local_name)
                einfo = enum_info_of(enum_type) if enum_type is not None else None
                if einfo is not None and einfo.is_native and einfo.native_name:
                    qualified = einfo.native_name
                else:
                    qualified = qualified_cpp_name(*qual)
                register_native(local_name, qualified)
                # Also key by canonical qname, mirroring the user-record loop
                # above (`_user_qname_index`). `NominalType._cpp_base_name()`
                # checks the qname-keyed slot FIRST -- any correctly-qualified
                # enum reference (e.g. a var-decl annotation resolved via
                # `resolved[0]`, see type_resolver.py's enum branch) resolves
                # here regardless of what a same-short-named local enum has
                # done to the bare-name slot below.
                register_native(f"{qual[0]}.{qual[1]}", qualified)
                # For aliased imports, also map the canonical name so references
                # that go through NominalType.name resolve too -- unless this
                # module's own local declaration owns that canonical name.
                original_name = qual[1]
                if local_name != original_name and original_name not in local_enum_names:
                    register_native(original_name, qualified)
            # Register native names from builtin type records without type_factory
            # (e.g. TextIO -> tpy::TextFile, ValueError -> tpy::ValueError) so
            # NominalType.to_cpp() resolves even when the type isn't explicitly imported.
            # Skip names that shadow local record definitions in the current module.
            local_record_names = {r.name for r in module.records}
            # Sema registers every implicit module the program compiles, not only
            # this module's closure.
            for record_info in self.analyzer.registry.get_native_builtin_records(
                    self.ctx.all_user_modules):
                if record_info.name not in local_record_names:
                    register_native(record_info.name, record_info.native_name)
            # An imported plain union alias renders by its local name, through
            # the `using` the header declares for it (a recursive one renders by
            # its declaration's qname, below).
            for local_name, src, _orig, decl in self._imported_aliases():
                if decl.type_params or decl.is_recursive:
                    continue
                if not isinstance(decl.body, UnionType):
                    continue
                # A cycle peer's plain alias has no `using` here (its header is
                # not complete when this one is read): the union is spelled out.
                if src in self.ctx.cycle_peers:
                    continue
                union_alias_names[decl.body.members] = local_name
            # Recursive-union wrapper metadata is populated during sema
            # (see analyzer._register_union_wrappers); codegen just reads
            # it via UnionType.wrapper_info() / UnionType.needs_wrapper().
            # Register recursive union aliases so record field rendering resolves
            # e.g. Box[UnionType(Lit, BinOp)] -> Box<Expr>. Local aliases use the
            # unqualified name; imported aliases are qualified to the defining
            # module's namespace so cross-module consumers emit the right C++ type.
            for name in module.recursive_union_names:
                entry = module.type_aliases.get(name)
                if entry is not None:
                    # Generic recursive aliases render via RecursiveAliasInstanceType
                    # (Tree<int>), not the member-tuple union_alias_names map; their
                    # members carry TypeParamRefs that must not pollute it.
                    if entry[2]:
                        continue
                    typ = entry[0]
                    if isinstance(typ, UnionType):
                        union_alias_names[typ.members] = name
                        if typ.wrapper_key is not None:
                            wrapper_cpp_by_key[typ.wrapper_key] = name
            for info in self.ctx.iter_imported_recursive_unions():
                qual = qualified_cpp_name(info.origin, info.name)
                union_alias_names[info.full_members] = qual
                if is_published(info, RecursiveUnionInfo.anchor_key):
                    wrapper_cpp_by_key[info.anchor_key] = qual
                # Also map the short name so AliasRef.to_cpp() (the self-references
                # inside the wrapper's list[Alias] / dict[_, Alias] members) renders
                # the qualified type cross-module -- not just the outer UnionType
                # wrapper (which resolves via the member-keyed union_alias_names
                # above). Without this, `json.dumps([1, 2, 3])` in a module that did
                # not import JsonValue emits a bare, undeclared `std::vector<JsonValue>`.
                # Skip if the short name is already mapped (a local/earlier-imported
                # type of the same name) -- first-write-wins, matching the dep-module
                # record loop above; same-short-name collisions stay a known limit.
                if info.name not in native_cpp_names:
                    register_native(info.name, qual)

        decl = work.frozen()
        # Skip generic aliases: they have no name-level C++ identity, and
        # registering their substituted body under the alias name would
        # collide with downstream code that expects union alias names to
        # be C++-visible.
        body = decl.with_union_aliases(
            (typ.members, name)
            for name, (typ, _loc, type_params, _kinds)
            in module.type_aliases.items()
            if not type_params and isinstance(typ, UnionType))
        return ModuleRenderEnvs(decl=decl, body=body)

    def _init_callee_headers(self) -> list[str]:
        """The regular modules whose init this module's init calls and whose
        header the .hpp does not include itself: a native submodule's
        package is reached through no header."""
        registry = self.analyzer.registry
        out: list[str] = []
        for target in self._init_info.init_callees():
            info = registry.get_module(target)
            if (info is None or not info.generates_header
                    or target == self.ctx.module_name
                    or target in self.ctx.cycle_peers
                    or target in self._hpp_included or target in out):
                continue
            out.append(target)
        return out

    def _function_body_in_source(self, func: TpyFunction) -> bool:
        """A free function whose one body is a plain definition in the .cpp."""
        return not (func.is_generator or func.is_async
                    or self.functions.is_template_function(func))

    def _genexpr_in_source(self, func: TpyFunction) -> bool:
        """A generator expression whose frame lives in the .cpp, whole: only
        the body that creates it can name it, so when that body is a plain
        definition in the .cpp the header has no use for the frame. A body in
        a header (a template, a small method, an inlined function) or a
        resumable frame, which may hold the genexpr's frame by value, keeps
        it in the header."""
        if not func.is_genexpr:
            return False
        root = self.analyzer.ctx.genexpr_roots.get(func)
        if root is None:
            return True     # module level: the init function
        record = self._method_records.get(root)
        if record is None:
            return self._function_body_in_source(root)
        return self.records.member_def_mode(root, record) == "def_cpp"

    def _emit_source_genexprs(
            self, cpp: TextIO, module: TpyModule,
            roots: "list[TpyFunction | None]") -> None:
        """The .cpp-resident genexpr frames the bodies of `roots` create (None
        is the module init), each a whole unit with internal linkage."""
        units = [f for root in roots
                 for f in self._source_genexprs_of(module, root)
                 if self._resumable_generator_eligible(f, None)]
        if not units:
            return
        cpp.write("namespace {\n\n")
        for func in units:
            self.gen_async.gen_coro_struct(
                cpp, func, internal_linkage=True)
            cpp.write("\n")
            self.gen_async.gen_coro_poll_def(cpp, func)
            cpp.write("\n")
            self.gen_async.gen_coro_finally_top_def(cpp, func)
            self.gen_async.gen_factory(cpp, func)
            cpp.write("\n")
        cpp.write("}  // namespace\n\n")

    def _source_genexprs_of(self, module: TpyModule,
                            root: 'TpyFunction | None') -> 'list[TpyFunction]':
        """The .cpp-resident genexpr frames the body of `root` creates (None
        is the module init), in module order."""
        source_genexprs = self._source_genexprs
        if source_genexprs is None:
            source_genexprs = self._source_genexprs = IdentityMap()
            for f in module.functions:
                if self._genexpr_in_source(f):
                    root_of = self.analyzer.ctx.genexpr_roots.get(f)
                    source_genexprs.setdefault(root_of, []).append(f)
        return source_genexprs.get(root, [])

    def _emit_generator_next(self, cpp: TextIO, func: TpyFunction,
                             record_name: str | None) -> None:
        """A non-template generator's `__next__` definition: `inline` in
        `<mod>_inl.hpp` when it is small enough for a consumer to inline,
        otherwise out-of-line in this module's .cpp. The consumer calls it
        once per element, so a small body inlined into the loop is worth it
        -- gcc inlines one only when it is declared `inline`, and only if its
        definition is in the consumer's TU. Past the limit nothing inlines
        it, and every consumer TU would parse it for nothing."""
        inline = False

        def linkage(code_lines: int) -> str:
            nonlocal inline
            # A genexpr in a header body the parser could not foresee (a
            # function templated only by a protocol-typed param) has no inl
            # file to go to.
            inline = (code_lines <= _INLINE_NEXT_MAX_LINES
                      and not (func.is_genexpr and not self._emits_inl))
            return "inline " if inline else ""

        buf = io.StringIO()
        self.gen_async.gen_coro_poll_def(
            buf, func, record_name=record_name, linkage=linkage)
        (self._inl_bodies if inline else cpp).write(buf.getvalue() + "\n")

    def _inl_header(self, module: TpyModule) -> str:
        """`<mod>_inl.hpp`: the inline `__next__` bodies of this module's
        small non-template generators (`_emit_generator_next` picks them),
        which must be visible to every consumer TU. They cannot live in the
        .hpp: a header inside an include cycle (package <-> submodule, import
        cycles) is parsed before the headers it depends on are complete.
        Every .cpp includes the `_inl.hpp` of each dependency after all its
        other headers instead."""
        out = io.StringIO()
        out.write("// Generated by TurboPython Compiler\n")
        out.write("#pragma once\n\n")
        out.write(f'#include "{self._module_to_include_path(self.ctx.module_name)}"\n')
        # Same as the .cpp: cycle peers' complete headers.
        for peer in sorted(self.ctx.cycle_peers):
            if peer != self.ctx.module_name:
                out.write(f'#include "{self._module_to_include_path(peer)}"\n')
        ns = module_to_cpp_namespace(self.ctx.module_name)
        out.write(f"\nnamespace {ns} {{\n\n")
        out.write(self._inl_bodies.getvalue())
        out.write(f"}} // namespace {ns}\n")
        return out.getvalue()

    def _module_to_inl_include_path(self, module_name: str) -> str:
        return self._module_to_include_path(module_name)[:-len(".hpp")] + "_inl.hpp"

    def _resumable_generator_eligible(self, func: "TpyFunction",
                                      record_name: str | None) -> bool:
        """Gate for routing a generator (free function OR method) through
        the resumable state-machine emitter (`gen_async`). For a generator
        it returns True or raises a clean diagnostic -- there is no other
        emitter to fall back to.
        Protocol-typed params are rejected (the for-loop frame field would be
        typed against the abstract concept, not the deduced template param);
        generic generators (`[T]`) are eligible (templated struct + `__next__`
        + factory emit inline in the header). Parameters are captured via the
        async `_classify_params` machinery (value by value, str as
        string_view, reference types by `T&`, `Own[T]` moved in, pointer-repr
        `Optional` as `T*`). Tuple yields use the borrow-form slot via
        the yield-slot representation.

        The decision is memoized on the func: the gate is consulted from
        several orchestration passes, and building the CFG per call would be
        wasteful. `record_name` is therefore required, not defaulted: the
        first caller's value fixes the frame's const verdicts and field
        spellings for every later one, and an omitted owner resolves them off
        a same-named free function (or off nothing).
        """
        # Generic generators (explicit `[T]` type params) are eligible: the
        # resumable emitter is template-aware (struct + __next__ + factory
        # emitted inline in the header for templated coros, exactly like
        # generic async defs). For a generator this returns True or raises
        # a clean diagnostic -- it never returns False (there is no other
        # emitter to fall back to, and every caller falls through on False).
        if not func.is_generator:
            return False
        assert func.generator_yield_type is not None, func.name
        # Static-protocol params (`def gen(it: Iterable[T])`) make the struct
        # a template and are captured as a deduced template arg `T_<pname>`;
        # a direct for-loop over such a param types its iterator frame field
        # against `T_<pname>` (see `_analyze_for_strategy`). Indirect shapes
        # the resumable frame can't yet back with a concrete type (e.g. a
        # protocol param aliased into a local) get a clean reject at
        # frame-field emit rather than a broken C++ build.
        #
        # Backstop: publishing the frame raises a clean located CodeGenError
        # for any shape the resumable lowering can't handle, so a residual
        # unsupported shape surfaces as a diagnostic rather than a silent
        # miscompile.
        return self.gen_async.resumable_frame(func, record_name).eligible

    def _collect_module_generators(self, module: TpyModule) -> None:
        """Populate the same-module generator map the `__for_src` embedding
        resolves callees through, keyed (frame name, owner_record) as the
        embedding edges are (`frame_name_of`)."""
        analyzer = self.ctx.analyzer
        gens: dict[tuple[str, str | None], TpyFunction] = {}
        for record in module.all_records():
            for m in record.methods:
                if m.is_generator:
                    gens[(frame_name_of(analyzer, m, record.name), record.name)] = m
        for f in module.functions:
            if f.is_generator:
                gens[(frame_name_of(analyzer, f, None), None)] = f
        self.gen_async.same_module_generators = gens

    def _emit_resumable_structs(self, hpp: TextIO, module: TpyModule) -> None:
        """Emit every resumable-frame struct definition -- async coros AND
        generators, free functions + methods -- in the order lowering sorted
        them (`LoweredModule.resumable_order`), so each by-value-embedded
        callee precedes its consumer. Five embedding shapes: an
        inline-awaited coro (`std::optional<__coro_callee>`), an `async
        with` manager's `__aenter__`/`__aexit__`, an `async for` source's
        `__anext__`, a delegated generator source (`frame_slot<__gen_callee>`,
        `__for_src`), and an `iter_next` for-source's `__iter__` -- whose
        iterator field is spelled `iter_type_t<S>`, so it needs
        `S::__iter__`'s RETURN TYPE complete."""
        records = {r.name: r for r in module.all_records()}
        shadowed = {r.name: s for r, s in self._records_in_shadow(module.records)}
        for func, rn, is_async in self.ctx.lowered.resumable_order:
            # The out-of-class factory must repeat the in-struct
            # declaration's receiver form, which its member decides.
            member = (self.records.emitted_member(records[rn], func)
                      if rn is not None else None)
            receiver = "" if member is None else member.receiver_suffix
            in_shadow = rn is not None and shadowed.get(rn, False)
            if is_async:
                self._emit_async_coro_unit(hpp, func, rn, receiver=receiver,
                                           shadowed=in_shadow)
            else:
                self._emit_generator_unit(hpp, func, rn, receiver=receiver,
                                          shadowed=in_shadow)

    def _emit_generator_unit(self, hpp: TextIO, func: TpyFunction,
                             record_name: str | None, *, receiver: str,
                             shadowed: bool) -> None:
        """Emit one generator's struct plus the inline definitions
        its shape requires (templated __next__/finally-top/factory; the
        inline out-of-class factory for methods). Non-templated bodies are
        emitted later in the .cpp pass."""
        if record_name is None:
            if self._resumable_generator_eligible(func, None):
                self.gen_async.gen_coro_struct(hpp, func)
                # Templated generators: __next__ body + factory must be
                # inline-in-header (template definitions can't go in the
                # .cpp). Emit right after the struct so they see
                # fully-defined fields. Mirrors the generic async-def
                # branch.
                if self.gen_async._is_templated_coro(func):
                    self.gen_async.gen_coro_poll_def(hpp, func)
                    hpp.write("\n")
                    self.gen_async.gen_coro_finally_top_def(hpp, func)
                    hpp.write("\n")
                    self.gen_async.gen_factory(hpp, func)
            hpp.write("\n")
            return
        if self._resumable_generator_eligible(func, record_name):
            self.gen_async.gen_coro_struct(
                hpp, func, record_name=record_name)
            hpp.write("\n")
            # Templated generator methods (own type params, a proto-typed
            # param, OR a method on a generic class): __next__ body +
            # finally-top must be inline-in-header.
            if self.gen_async._is_templated_coro(func, record_name):
                self.gen_async.gen_coro_poll_def(
                    hpp, func, record_name=record_name)
                hpp.write("\n")
                self.gen_async.gen_coro_finally_top_def(
                    hpp, func, record_name=record_name)
                hpp.write("\n")
            self._emit_resumable_method_factory(hpp, func, record_name,
                                                receiver=receiver, shadowed=shadowed)

    def _emit_async_coro_unit(self, hpp: TextIO, func: TpyFunction,
                              record_name: str | None, *, receiver: str,
                              shadowed: bool) -> None:
        """Emit one async coro's struct plus the inline definitions its shape
        requires (templated poll/finally; the inline factory for methods and
        for templated free functions). Non-templated free-function poll +
        factory bodies are emitted later in the .cpp pass."""
        if record_name is None:
            self.gen_async.gen_coro_struct(hpp, func)
            # Templates (type params OR a protocol-typed param): poll() body
            # must be inline-in-header. Emit right after the struct so it sees
            # fully-defined fields.
            if self.gen_async._is_templated_coro(func):
                self.gen_async.gen_coro_poll_def(hpp, func)
                hpp.write("\n")
                self.gen_async.gen_coro_finally_top_def(hpp, func)
                hpp.write("\n")
                self.gen_async.gen_factory(hpp, func)
            hpp.write("\n")
            return
        self.gen_async.gen_coro_struct(hpp, func, record_name=record_name)
        hpp.write("\n")
        # Templates (type params OR a protocol-typed param OR a method on a
        # generic class): poll() body must be inline-in-header, else the
        # out-of-line .cpp body fails to link against the template struct.
        if self.gen_async._is_templated_coro(func, record_name):
            self.gen_async.gen_coro_poll_def(hpp, func, record_name=record_name)
            hpp.write("\n")
            self.gen_async.gen_coro_finally_top_def(
                hpp, func, record_name=record_name)
            hpp.write("\n")
        # The struct's poll body for a non-templated method goes in the .cpp
        # pass.
        self._emit_resumable_method_factory(hpp, func, record_name,
                                            receiver=receiver, shadowed=shadowed)

    def _emit_resumable_method_factory(self, hpp: TextIO, func: TpyFunction,
                                       record_name: str, *, receiver: str,
                                       shadowed: bool) -> None:
        """The inline out-of-class factory of a generator or async method
        (`_factory_args_forwarded` moves Own[T] / protocol params in), under
        its C++ name and, for a named variant of a set, the plain-name
        forwarder (`method_cpp_names`), which builds the same frame. Printed
        in its record's shadow context, as its in-class declaration is: a
        member may hide a type its parameters name (`shadowed`, as
        `_records_in_shadow` decides it)."""
        with self.records.shadow_context(shadowed):
            struct_name = self.gen_async._struct_name_templated(func, record_name)
            cpp_record = self.protocols.record_cpp_qualifier(record_name)
            # No defaults here: the in-class declaration carries them and C++
            # rejects the same default on both declarations.
            params = self.gen_async._emit_method_params_decl(func, record_name)
            args = self.gen_async._factory_args_forwarded(
                func, receiver=(record_name, "*this"))
            names = self.functions.method_cpp_names(func, record_name)
            for name in names:
                self.gen_async._emit_member_template_headers(
                    hpp, func, record_name=record_name)
                hpp.write(f"inline {struct_name} {cpp_record}::{name}({params}){receiver} {{\n")
                hpp.write(f"    return {struct_name}({args});\n")
                hpp.write(f"}}\n\n")

    def _generate_protocol_ordering(self, hpp: TextIO, module: TpyModule,
                                    global_decls: list, final_decls: list,
                                    seen_globals: dict) -> list[TpyRecord]:
        """Generate protocols, forward declarations, and records in proper order.
        Returns the records' emission order.

        C++ requires forward declarations and concepts to be defined before use.
        This method handles the complex ordering requirements.
        """
        deps = self._collect_protocol_deps(module)
        # Emit before forward decls/concepts so inline references to imported
        # names are in scope (e.g. struct member initializers using `Rc<T>`).
        self._gen_reexport_using_decls(hpp)
        self._generate_forward_decls_and_concepts(hpp, module, deps)
        return self._generate_definitions_and_reexports(
            hpp, module, global_decls, final_decls, seen_globals, deps)

    def _is_native_record(self, record_name: str) -> bool:
        """Check if a record is a native import."""
        record_info = self.analyzer.registry.get_record(record_name)
        return record_info is not None and record_info.is_native

    def _collect_protocol_deps(self, module: TpyModule) -> _ProtocolDeps:
        """Collect all dependency sets needed for protocol ordering."""
        # Exclude native records -- they don't generate C++ structs
        non_native = [r for r in module.records if not self._is_native_record(r.name)]
        deps = _ProtocolDeps(
            module_record_names={r.name for r in non_native},
            records_by_name={r.name: r for r in non_native},
        )

        # Records referenced in protocol signatures, inherited members
        # included: the concept and a @dynamic base spell those too, at the
        # parent's type arguments (`Getter[Later].get`).
        for protocol in module.protocols:
            info = self.analyzer.registry.scan_by_short_name(protocol.name)
            for method_sig in self.protocols.collect_concept_methods(info):
                self.protocols.collect_record_types_from_type(method_sig.return_type, deps.protocol_referenced_records)
                for _, param_type in method_sig.params:
                    self.protocols.collect_record_types_from_type(param_type, deps.protocol_referenced_records)
            for _, field_type in self.protocols.collect_concept_fields(info):
                self.protocols.collect_record_types_from_type(field_type, deps.protocol_referenced_records)

        # User-defined protocols used as bounds on protocol-referenced records
        for record_name in deps.protocol_referenced_records:
            if record_name in deps.module_record_names:
                record = deps.records_by_name[record_name]
                for bound in record.type_param_bounds.values():
                    proto_info = protocol_info_of(bound)
                    if proto_info is None or proto_info.cpp_concept is None:
                        deps.bound_protocols.add(bound.name)

        # Records referenced by bound protocols
        for protocol in module.protocols:
            if protocol.name in deps.bound_protocols:
                for method_sig in protocol.methods:
                    self.protocols.collect_record_types_from_type(method_sig.return_type, deps.bound_protocol_records)
                    for _, param_type in method_sig.params:
                        self.protocols.collect_record_types_from_type(param_type, deps.bound_protocol_records)
                for _, field_type in protocol.fields:
                    self.protocols.collect_record_types_from_type(field_type, deps.bound_protocol_records)

        # Records used as type args to bounded records in protocol signatures
        for protocol in module.protocols:
            if protocol.name in deps.bound_protocols:
                continue
            for method_sig in protocol.methods:
                self.protocols.collect_type_args_of_bounded_records(
                    method_sig.return_type, deps.records_by_name, deps.early_definition_records
                )
                for _, param_type in method_sig.params:
                    self.protocols.collect_type_args_of_bounded_records(
                        param_type, deps.records_by_name, deps.early_definition_records
                    )
            for _, field_type in protocol.fields:
                self.protocols.collect_type_args_of_bounded_records(
                    field_type, deps.records_by_name, deps.early_definition_records
                )

        # Prereq protocols: user-defined protocols that are bounds on bound_protocol_records
        for record_name in deps.bound_protocol_records:
            if record_name in deps.module_record_names:
                record = deps.records_by_name[record_name]
                for bound in record.type_param_bounds.values():
                    proto_info = protocol_info_of(bound)
                    if proto_info is None or proto_info.cpp_concept is None:
                        deps.prereq_protocols.add(bound.name)

        # Records referenced by prereq protocols
        for protocol in module.protocols:
            if protocol.name in deps.prereq_protocols:
                for method_sig in protocol.methods:
                    self.protocols.collect_record_types_from_type(method_sig.return_type, deps.prereq_protocol_records)
                    for _, param_type in method_sig.params:
                        self.protocols.collect_record_types_from_type(param_type, deps.prereq_protocol_records)
                for _, field_type in protocol.fields:
                    self.protocols.collect_record_types_from_type(field_type, deps.prereq_protocol_records)

        return deps

    def _hash_target_cpp(self, record: TpyRecord) -> str | None:
        """The C++ type `std::hash` is specialized for when `record` is
        hashable, else None. `@native`-renamed records use
        `record_info.native_name` (mirrors `_emit_value_type_spec`)."""
        info = self.analyzer.registry.get_record(record.name)
        if not info or "__hash__" not in info.methods:
            return None
        if record.type_params or record.builtin_type_key:
            return None
        return (qualify_native_name(info.native_name)
                if info.native_name
                else qualified_cpp_name(self.ctx.module_name, record.name))

    def _emit_hash_declarations(self, hpp: TextIO, records: list[TpyRecord]) -> None:
        """Declare `std::hash` for each of `records` (all hashable) ahead of
        every record definition, so a struct holding `set[K]` / `dict[K, V]`
        builds whichever of the two is emitted first; the call operator is
        defined after K's struct (`_emit_hash_specialization(declared=True)`)."""
        if not records:
            return
        ns = module_to_cpp_namespace(self.ctx.module_name)
        hpp.write(f"}} // namespace {ns}\n\n")
        for record in records:
            cpp_name = self._hash_target_cpp(record)
            hpp.write(f"template<> struct std::hash<{cpp_name}> {{\n")
            hpp.write(f"    size_t operator()(const {cpp_name}& val) const noexcept;\n")
            hpp.write("};\n")
        hpp.write(f"\nnamespace {ns} {{\n\n")

    def _emit_hash_specialization(self, hpp: TextIO, record: TpyRecord, *,
                                  declared: bool = False) -> None:
        """Emit the std::hash specialization for a hashable record, right
        after its struct definition; with `declared`, only the definition of
        the call operator `_emit_hash_declarations` declared."""
        cpp_name = self._hash_target_cpp(record)
        if cpp_name is None:
            return
        info = self.analyzer.registry.get_record(record.name)
        ns = module_to_cpp_namespace(self.ctx.module_name)
        defer = emit_prims.defer_signals_cpp(info.get_method("__hash__"))
        body = ([defer] if defer is not None else []) + [
            "return static_cast<size_t>(::tpy::__hash__(val));"]
        hpp.write(f"}} // namespace {ns}\n\n")
        if declared:
            head = (f"inline size_t std::hash<{cpp_name}>::operator()"
                    f"(const {cpp_name}& val) const noexcept {{")
            indent = "    "
            tail = ["}"]
        else:
            hpp.write(f"template<> struct std::hash<{cpp_name}> {{\n")
            head = f"    size_t operator()(const {cpp_name}& val) const noexcept {{"
            indent = "        "
            tail = ["    }", "};"]
        hpp.write(head + "\n")
        for line in body:
            hpp.write(f"{indent}{line}\n")
        for line in tail:
            hpp.write(line + "\n")
        hpp.write(f"\nnamespace {ns} {{\n\n")

    def _emit_nested_hash_specializations(self, hpp: TextIO, record: 'TpyRecord') -> None:
        """Emit std::hash specializations for nested records (recursively).

        Skips `@native` nested records -- those are emitted by the
        dedicated native-records pass in `_generate_definitions_and_reexports`.
        Symmetric with `_emit_nested_value_type_specs`.
        """
        for nested_rec in record.nested_records:
            if self._is_native_record(nested_rec.name):
                continue
            self._emit_hash_specialization(hpp, nested_rec)
            self._emit_nested_hash_specializations(hpp, nested_rec)

    def _emit_value_type_spec(self, hpp: TextIO, record: TpyRecord) -> None:
        """Emit `tpy::is_value_type<T>` spec for a ValueType record.

        Called immediately after the record's struct definition so any
        subsequent inline method body / templated call instantiating on
        the record sees the spec. `@native`-renamed records use
        `record_info.native_name` as the qualified C++ type (the rename
        target lives outside the module's namespace).

        Note: no `builtin_type_key` guard, asymmetric with
        `_emit_hash_specialization`. `@builtin_type` ValueType records
        (e.g. `Waker`) rely on this emission today -- there's no
        hand-written spec in `runtime/cpp/include/tpy/type_traits.hpp`
        for them, so the codegen path is load-bearing. Revisit if a
        future `@builtin_type` + `@native` ValueType adds a hand-written
        spec; the resulting duplicate `template<>` would be a hard C++
        error pointing here.
        """
        record_info = self.analyzer.registry.get_record(record.name)
        if not record_info or not record_info.is_value_type:
            return
        ns = module_to_cpp_namespace(self.ctx.module_name)
        base_cpp_name = (qualify_native_name(record_info.native_name)
                         if record_info.native_name
                         else qualified_cpp_name(self.ctx.module_name, record.name))
        hpp.write(f"}} // namespace {ns}\n\n")
        if record.type_params:
            header = self.protocols.gen_record_template_header(
                record.type_params, {}, record_info.type_param_kinds)
            tparams_use = ", ".join(type_param_cpp_args(record.type_params))
            hpp.write(f"{header} struct tpy::is_value_type<{base_cpp_name}<{tparams_use}>> : std::true_type {{}};\n")
        else:
            hpp.write(f"template<> struct tpy::is_value_type<{base_cpp_name}> : std::true_type {{}};\n")
            if record_info.is_native:
                # A slot declared before its first value is built by the
                # C++ default constructor, so its absence is reported here.
                hpp.write(
                    f"static_assert(std::is_default_constructible_v<{base_cpp_name}>, "
                    f"\"@native ValueType '{record.name}' needs a default "
                    f"constructor: a slot declared before its value is "
                    f"built by it\");\n")
        hpp.write(f"\nnamespace {ns} {{\n\n")

    def _emit_nested_value_type_specs(self, hpp: TextIO, record: 'TpyRecord') -> None:
        """Emit value-type specs for nested records (recursively).

        Skips `@native` nested records -- those are emitted by the
        dedicated native-records pass in `_generate_definitions_and_reexports`.
        Emitting here too would produce a duplicate `template<>` (hard C++
        error). Parser today rejects `@native` nested in `@native` but
        permits `@native` nested in a non-native outer, so the duplicate
        path is reachable without this guard.
        """
        for nested_rec in record.nested_records:
            if self._is_native_record(nested_rec.name):
                continue
            self._emit_value_type_spec(hpp, nested_rec)
            self._emit_nested_value_type_specs(hpp, nested_rec)

    def _emit_concept_and_dynamic(self, hpp: TextIO, protocol: 'TpyProtocol') -> None:
        """Emit concept for a protocol, plus base class if @dynamic.

        Adapter specializations (::tpy::Adapter, ::tpy::RefAdapter) are emitted
        separately at global scope via _gen_dynamic_adapter_specs().
        """
        from ..parse import TpyProtocol as _TP
        emitted = self.protocols.gen_concept_decl(hpp, protocol)
        if not emitted:
            return
        if protocol.is_dynamic:
            hpp.write("\n")
            self.protocols.gen_dynamic_base_class(hpp, protocol)
        hpp.write("\n")

    def _generate_forward_decls_and_concepts(
        self, hpp: TextIO, module: TpyModule, deps: _ProtocolDeps
    ) -> None:
        """Generate forward declarations for prereq/bound/protocol-referenced records and concepts."""
        # A protocol method signature can reference a recursive-union wrapper
        # (`def m(self, t: Tree[int32])` / `def m(self, e: Expr)`), which
        # renders inside the concept body as `Tree<int32_t>` / `Expr` -- so the
        # wrapper must be forward-declared before any concept. Covers both
        # generic (template) and non-generic wrappers. Only needed when
        # protocols exist; otherwise the fwd-decl before records (in
        # _generate_definitions_and_reexports) suffices, and skipping here
        # avoids churning protocol-free recursive-alias snapshots.
        emitted_wrapper_fwd = False
        if module.protocols:
            for name, entry in module.type_aliases.items():
                if name in module.recursive_union_names:
                    if entry[2]:
                        header = self.protocols.gen_record_template_header(
                            entry[2], {}, entry[3])
                        hpp.write(f"{header} struct {name};\n")
                    else:
                        hpp.write(f"struct {name};\n")
                    emitted_wrapper_fwd = True
            if emitted_wrapper_fwd:
                hpp.write("\n")

        # Forward declare records referenced by prereq protocols (unconstrained)
        for record_name in sorted(deps.prereq_protocol_records):
            if record_name in deps.module_record_names:
                record = deps.records_by_name[record_name]
                if record.type_params:
                    header = self.protocols.gen_record_template_header(
                        record.type_params, {}, record.type_param_kinds)
                    hpp.write(f"{header} struct {record_name};\n")
                else:
                    hpp.write(f"struct {record_name};\n")

        if deps.prereq_protocol_records & deps.module_record_names:
            hpp.write("\n")

        # Prereq protocol concepts
        for protocol in module.protocols:
            if protocol.name in deps.prereq_protocols:
                self._emit_concept_and_dynamic(hpp, protocol)

        # Forward declare records referenced by bound protocols
        for record_name in sorted(deps.bound_protocol_records):
            if record_name in deps.module_record_names:
                if record_name in deps.prereq_protocol_records:
                    continue
                record = deps.records_by_name[record_name]
                if record.type_params:
                    template_header = self.protocols.gen_record_template_header(
                        record.type_params, record.type_param_bounds or {},
                        record.type_param_kinds)
                    hpp.write(f"{template_header} struct {record_name};\n")
                else:
                    hpp.write(f"struct {record_name};\n")

        if deps.bound_protocol_records & deps.module_record_names:
            hpp.write("\n")

        # Bound protocol concepts (skip prereq protocols already emitted)
        for protocol in module.protocols:
            if protocol.name in deps.bound_protocols and protocol.name not in deps.prereq_protocols:
                self._emit_concept_and_dynamic(hpp, protocol)

        # Fully define records referenced by bound protocols
        for record in module.records:
            if record.name in deps.bound_protocol_records:
                self.records.gen_record_decl(hpp, record)
                self._emit_hash_specialization(hpp, record)
                self._emit_nested_hash_specializations(hpp, record)
                self._emit_value_type_spec(hpp, record)
                self._emit_nested_value_type_specs(hpp, record)
                hpp.write("\n")

        # Full definitions for records that are type args to bounded records
        for record in module.records:
            if record.name in deps.early_definition_records:
                if record.name in deps.bound_protocol_records:
                    continue
                self.records.gen_record_decl(hpp, record)
                self._emit_hash_specialization(hpp, record)
                self._emit_nested_hash_specializations(hpp, record)
                self._emit_value_type_spec(hpp, record)
                self._emit_nested_value_type_specs(hpp, record)
                hpp.write("\n")

        # Forward declare records referenced in protocols (bounds now available)
        for record_name in sorted(deps.protocol_referenced_records):
            if record_name in deps.module_record_names:
                if record_name in deps.early_definition_records:
                    continue
                if record_name in deps.bound_protocol_records:
                    continue
                if record_name in deps.prereq_protocol_records:
                    continue
                record = deps.records_by_name[record_name]
                if record.type_params:
                    template_header = self.protocols.gen_record_template_header(
                        record.type_params, record.type_param_bounds, record.type_param_kinds
                    )
                    hpp.write(f"{template_header} struct {record_name};\n")
                else:
                    hpp.write(f"struct {record_name};\n")

        if deps.protocol_referenced_records & deps.module_record_names:
            hpp.write("\n")

        # Remaining C++20 concepts for user-defined protocols
        for protocol in module.protocols:
            if protocol.name not in deps.bound_protocols and protocol.name not in deps.prereq_protocols:
                self._emit_concept_and_dynamic(hpp, protocol)

    def _gen_function_forward_decl(self, hpp: TextIO, func: TpyFunction) -> bool:
        """Emit the callable's declaration at either signature scheduling point."""
        if self._genexpr_in_source(func):
            return False
        if func.is_generator:
            if not self._resumable_generator_eligible(func, None):
                return False
            return self.gen_async.gen_factory_forward_decl(hpp, func)
        if func.is_async:
            return self.gen_async.gen_factory_forward_decl(hpp, func)
        return self.functions.gen_function_forward_decl(hpp, func)

    def _generate_definitions_and_reexports(
        self, hpp: TextIO, module: TpyModule,
        global_decls: list, final_decls: list, seen_globals: dict, deps: _ProtocolDeps
    ) -> list[TpyRecord]:
        """Generate remaining forward decls, global externs, record definitions, functions, and re-exports."""
        # Hash + is_value_type specs for @native records. The main per-record
        # emit path (`sort_records_by_storage`) filters native records out,
        # so without this pass `val_or_ref_t<NativeT>` lands on the false-type
        # default (T&) in generic instantiations -- wrong ABI for a value type --
        # and any TPy-declared `__hash__` on a native record loses its
        # `std::hash` spec, breaking dict/set use. Emitted before any record
        # body / function body that might instantiate on the native type.
        for record in module.all_records():
            if self._is_native_record(record.name):
                self._emit_hash_specialization(hpp, record)
                self._emit_value_type_spec(hpp, record)

        # Enum class declarations (before records, since records may have enum fields).
        # @native enums skip the declaration entirely -- the user's
        # `__tpy__` "includes" entry provides the C++ enum class.
        # A cycle member's own `_fwd.hpp` (included at the top) carries its
        # top-level enums' definition, EnumUtil declaration and operator<<.
        fwd_enums = self._fwd_header_enums(module)
        for enum in module.enums:
            if enum.is_native or enum in fwd_enums:
                continue
            self._gen_enum_decl(hpp, enum)

        # Top-level EnumUtil specs must be at global scope. Nested enums
        # need their parent struct defined first (emitted after record
        # definitions). @native enums still get EnumUtil (reflection
        # across the binding boundary) but no operator<< -- that's
        # emitted by the user if needed, and TPy's print/repr paths
        # route through __repr__ via the runtime template gated on
        # EnumUtil presence.
        #
        # The `tpy::is_dyn_protocol_base<P>` trait specializations for
        # @dynamic protocols are emitted here too. They have to come
        # before any in-module code that triggers an implicit
        # instantiation of the primary template (which happens whenever
        # `Box<P>`, `Adapter<P, T>`, etc. is referenced -- inline record
        # method bodies emitted later in the same header are the
        # typical culprits). Specializing after that point is a hard
        # C++ error ("specialization after instantiation").
        #
        # The full Adapter / RefAdapter specs are deferred until after
        # records (see below): their override bodies pass protocol-
        # method parameter types (e.g. `Waker`) by value, so those
        # types must be complete at the spec definition site.
        dynamic_protocols = [p for p in module.protocols if p.is_dynamic]
        top_enums = [e for e in module.enums if e not in fwd_enums]
        if top_enums or dynamic_protocols:
            ns = module_to_cpp_namespace(self.ctx.module_name)
            hpp.write(f"}} // namespace {ns}\n\n")
            for protocol in dynamic_protocols:
                self.protocols.gen_dyn_protocol_base_trait(hpp, protocol, ns)
            if top_enums:
                self._gen_enum_util_decls_for(hpp, top_enums)
            hpp.write(f"namespace {ns} {{\n\n")
            for enum in top_enums:
                if enum.is_native:
                    continue
                self._gen_enum_operator_ostream(hpp, enum)

        # Forward declare recursive union wrapper structs (before records,
        # so that record fields like Box[JsonValue] can reference the name)
        emitted_fwd = False
        for name, entry in module.type_aliases.items():
            if name in module.recursive_union_names:
                type_params = entry[2]
                # Wrappers (generic and non-generic) are forward-declared
                # before concepts when the module has protocols (see
                # _generate_forward_decls_and_concepts); avoid a duplicate.
                if module.protocols:
                    continue
                if type_params:
                    header = self.protocols.gen_record_template_header(
                        type_params, {}, entry[3])
                    hpp.write(f"{header} struct {name};\n")
                else:
                    hpp.write(f"struct {name};\n")
                emitted_fwd = True

        # Forward declare remaining records (excluding native records)
        for record in module.records:
            if self._is_native_record(record.name):
                continue
            if record.name in deps.protocol_referenced_records:
                continue
            if record.name in deps.early_definition_records:
                continue
            if record.name in deps.bound_protocol_records:
                continue
            if record.name in deps.prereq_protocol_records:
                continue
            if record.type_params:
                template_header = self.protocols.gen_record_template_header(
                    record.type_params, record.type_param_bounds, record.type_param_kinds
                )
                hpp.write(f"{template_header} struct {record.name};\n")
            else:
                hpp.write(f"struct {record.name};\n")
            emitted_fwd = True
        # Ensure spacing between forward decl section and externs when records exist
        has_non_native_records = any(not self._is_native_record(r.name) for r in module.records)
        if emitted_fwd or has_non_native_records:
            hpp.write("\n")

        def defined_in_loop(record: TpyRecord) -> bool:
            return (record.name not in deps.early_definition_records
                    and record.name not in deps.bound_protocol_records)

        # Declared here; each is defined after its struct in the main loop.
        hash_split = [
            r for r in module.records
            if defined_in_loop(r) and not self._is_native_record(r.name)
            and self._hash_target_cpp(r) is not None]
        hash_split_names = {r.name for r in hash_split}
        self._emit_hash_declarations(hpp, hash_split)

        # Global extern declarations
        for stmt in global_decls:
            self.functions.gen_global_extern(hpp, stmt)
        # Final global declarations (inline constexpr or extern const)
        for stmt in final_decls:
            self.functions.gen_final_global_header(hpp, stmt)
        hpp.write("\n")

        # Imported type alias using-declarations (before function forward
        # decls so signatures can reference alias names like Shape)
        emitted_imported_alias = False
        for local_name, src_mod, original_name, alias_info in sorted(
                self._imported_aliases(), key=lambda e: e[0]):
            # A cycle peer declares only its wrappers ahead of its header
            # (`<peer>_fwd.hpp`); its plain aliases are spelled out here.
            if src_mod in self.ctx.cycle_peers and not alias_info.is_recursive:
                continue
            if alias_info.type_params:
                # Generic non-recursive aliases have no C++-level identity
                # (the source module skipped emission), so `using Local =
                # Src::Original;` would dangle; a generic recursive one
                # renders by its qname. See
                # docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md.
                continue
            alias_type = alias_info.body
            # Skip aliases whose C++ emission bypasses the Python name --
            # the `using PythonName = ...;` would be dead code.
            if isinstance(alias_type, NominalType) and _emits_own_cpp(alias_type):
                continue
            if not isinstance(alias_type, (NominalType, UnionType)):
                continue
            qualified = qualified_cpp_name(src_mod, original_name)
            if local_name == original_name:
                hpp.write(f"using {qualified};\n")
            else:
                hpp.write(f"using {local_name} = {qualified};\n")
            emitted_imported_alias = True
        if emitted_imported_alias:
            hpp.write("\n")

        # Generator struct forward declarations (so factory forward decls
        # can reference the struct type name).
        emitted_gen_fwd = False
        for func in module.functions:
            if self._genexpr_in_source(func):
                continue
            if func.is_generator:
                if self._resumable_generator_eligible(func, None):
                    self.gen_async.gen_coro_forward_decl(hpp, func)
                emitted_gen_fwd = True
            if func.is_async:
                self.gen_async.gen_coro_forward_decl(hpp, func)
                emitted_gen_fwd = True
        # Method generator/async struct forward declarations (before records)
        for record in module.all_records():
            for method in record.methods:
                if method.is_generator:
                    if self._resumable_generator_eligible(method, record.name):
                        self.gen_async.gen_coro_forward_decl(
                            hpp, method, record_name=record.name)
                    emitted_gen_fwd = True
                if method.is_async:
                    self.gen_async.gen_coro_forward_decl(
                        hpp, method, record_name=record.name)
                    emitted_gen_fwd = True
        if emitted_gen_fwd:
            hpp.write("\n")

        # Function forward declarations (before records, so member bodies
        # kept in a struct -- a deduced return -- can call free functions).
        # A prototype naming something inside a class is deferred until the
        # records it names are complete (placed in the record loop below).
        registry = self.analyzer.registry
        deferred_fwd_funcs: list[tuple[TpyFunction, set[str]]] = []
        emitted_fwd_func = False
        for func in module.functions:
            if needs := _func_needed_class_qnames(func, registry):
                deferred_fwd_funcs.append((func, needs))
            elif self._gen_function_forward_decl(hpp, func):
                emitted_fwd_func = True
        if emitted_fwd_func:
            hpp.write("\n")

        # Generic recursive-alias wrapper structs are templates: member
        # completeness is required only at instantiation, not at the template
        # definition, so they precede records that embed them by value (a
        # `Tree[int32]` field needs `Tree` complete). Non-generic wrappers stay
        # after records -- their variant stores the member records by value, so
        # those must be complete first.
        emitted_generic_wrapper = False
        for name, entry in sorted(module.type_aliases.items()):
            typ, _loc, type_params, _kinds = entry
            if name in module.recursive_union_names and type_params:
                self._gen_recursive_union_struct(hpp, name, typ, type_params, _kinds)
                emitted_generic_wrapper = True
        if emitted_generic_wrapper:
            hpp.write("\n")

        # Full record definitions (skip those already defined early)
        sorted_records = self.records.sort_records_by_storage(
            module.records,
            defined_early=deps.early_definition_records | deps.bound_protocol_records)

        # A deferred prototype follows the last record it needs complete, so
        # a body kept in a later record's struct (a deduced return) can call
        # it. One it
        # needs from another module, or from a record defined early, is
        # complete already.
        loop_qnames: dict[str, str] = {}
        for record in sorted_records:
            info = registry.get_record(record.name)
            if defined_in_loop(record) and info is not None:
                loop_qnames[info.qualified_name()] = record.name
        pending_fwd: list[tuple[TpyFunction, set[str]]] = []
        for func, needs in deferred_fwd_funcs:
            waits: set[str] = set()
            for need in needs:
                waits.update(name for q, name in loop_qnames.items()
                             if need == q or need.startswith(q + "."))
            pending_fwd.append((func, waits))

        def emit_ready_fwd(done: str | None) -> None:
            for _func, waits in pending_fwd:
                waits.discard(done)
            ready = [func for func, waits in pending_fwd if not waits]
            if not ready:
                return
            for func in ready:
                self._gen_function_forward_decl(hpp, func)
            hpp.write("\n")
            pending_fwd[:] = [(f, w) for f, w in pending_fwd if w]

        emit_ready_fwd(None)
        for record in sorted_records:
            if not defined_in_loop(record):
                continue
            self.records.gen_record_decl(hpp, record)
            self._emit_hash_specialization(
                hpp, record, declared=record.name in hash_split_names)
            self._emit_nested_hash_specializations(hpp, record)
            # is_value_type spec MUST precede any subsequent inline method
            # body / generator struct / coro struct that template-instantiates
            # on this record. Per-record placement (same pattern as the hash
            # spec above) makes the ordering structural rather than a
            # codegen-pass invariant.
            self._emit_value_type_spec(hpp, record)
            self._emit_nested_value_type_specs(hpp, record)
            hpp.write("\n")
            emit_ready_fwd(record.name)
        # A C-linkage prototype after every record, before any body.
        emitted_c_decl = False
        for func in module.functions:
            if func.has_c_linkage:
                self.functions.gen_c_linkage_decl(hpp, func)
                emitted_c_decl = True
        if emitted_c_decl:
            hpp.write("\n")

        # Dynamic protocol Adapter / RefAdapter specs at global scope.
        # Emitted here (rather than right after the protocol forward
        # decl) so that all value-type records referenced by protocol
        # method signatures are complete -- the Adapter override body
        # passes those types by value, which a function definition
        # requires complete. Subsequent in-module use sites (templated
        # method bodies emitted further down) see the spec.
        if dynamic_protocols:
            ns = module_to_cpp_namespace(self.ctx.module_name)
            hpp.write(f"}} // namespace {ns}\n\n")
            self._gen_dynamic_adapter_specs(hpp, module, dynamic_protocols)
            hpp.write(f"namespace {ns} {{\n\n")

        # EnumUtil + operator<< for nested enums (must come after parent struct definitions)
        nested_enums = [e for e in module.all_enums() if "." in e.name]
        if nested_enums:
            ns = module_to_cpp_namespace(self.ctx.module_name)
            hpp.write(f"}} // namespace {ns}\n\n")
            self._gen_enum_util_decls_for(hpp, nested_enums)
            hpp.write(f"namespace {ns} {{\n\n")
            for enum in nested_enums:
                # Parser currently rejects nested @native enums, but guard
                # defensively so a future relaxation can't silently emit
                # operator<< for a native enum (would conflict with any
                # user-provided one in their C++ namespace).
                if enum.is_native:
                    continue
                self._gen_enum_operator_ostream(hpp, enum)


        # Resumable struct definitions (async coros + generators;
        # after records, so struct fields and inline bodies can use
        # fully-defined user types), topologically ordered by by-value frame
        # embedding: an inline `await callee()` stores `__coro_callee` and a
        # delegated `for x in gen_call():` stores `__gen_callee` (`__for_src`)
        # by value, so the callee's full definition must precede the
        # consumer's. The dependency can point in any direction
        # (method<->free, coro<->generator), so a fixed method-first / source
        # order can't satisfy it. (Forward decls for all these structs are
        # already emitted before records, so only the full-definition order
        # matters.)
        self._emit_resumable_structs(hpp, module)

        # Trivial out-of-line method bodies (single-statement getters /
        # setters / forwarders) stay in the .hpp with ``inline`` so the
        # compiler can inline at the call site without LTO. Larger bodies
        # land in the .cpp via the matching pass at the end of `generate()`.
        # Cycle members skip the inline-in-header pass: any method body
        # that touches a cycle peer's type would need that peer's
        # complete header included from .hpp, which `<peer>_fwd.hpp`
        # doesn't carry.
        #
        # A non-generic recursive-union wrapper stores its member records by
        # value, so it follows the records; a constraint it spells
        # (`Checked[Stream]`) may need a frame or a deduced body complete, and
        # the other bodies may need the wrapper complete (a `list[Expr]`
        # member initializer), so it sits between the two kinds of body.
        inline_bodies = not self.ctx.cycle_peers
        if inline_bodies:
            for record in sorted_records:
                self.records.gen_record_method_defs(
                    hpp, record, mode="def_hpp", deduced=True)

        emitted_wrapper = False
        for name, entry in sorted(module.type_aliases.items()):
            typ, _loc, type_params, _kinds = entry
            if name in module.recursive_union_names and not type_params:
                self._gen_recursive_union_struct(hpp, name, typ, type_params, _kinds)
                emitted_wrapper = True
        if emitted_wrapper:
            hpp.write("\n")
        if inline_bodies:
            for record in sorted_records:
                self.records.gen_record_method_defs(hpp, record, mode="def_hpp")

        # Plain aliases come last: one may spell a constraint over a wrapper
        # or a deduced body (`Checked[Holder[Tree]]`).
        #
        # Non-recursive generic aliases (`type Pair[T] = ...`) are
        # expanded at use sites by the parser-resolver (Phase 1 of
        # generic recursive aliases; see
        # docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md), so they have no
        # C++-level identity and we skip emission entirely.  The body
        # still contains TypeParamRef placeholders, which would render
        # as bare `T` -- invalid C++ at module scope.
        emitted_alias = False
        for name, entry in sorted(module.type_aliases.items()):
            typ, _loc, type_params, _kinds = entry
            if name in module.recursive_union_names:
                continue  # wrapper emitted before records or above
            elif type_params:
                continue  # generic non-recursive alias: no C++ emission
            else:
                cpp_type = self.types.type_to_cpp(typ)
                hpp.write(f"using {name} = {cpp_type};\n")
            emitted_alias = True
        if emitted_alias:
            hpp.write("\n")

        # Template member definitions (members of a class template, member
        # templates, a generic class's `operator[]` / `operator()` / `size()`
        # shims; its friend operators stay in the struct): visible to every
        # instantiation, and placed after every record, prototype, frame and
        # wrapper so a body may use anything the module declares. A deduced
        # return stays in the struct (the plan's "inline").
        template_defs = io.StringIO()
        for record in sorted_records:
            self.records.gen_record_template_defs(template_defs, record)
        if template_defs.getvalue():
            hpp.write(template_defs.getvalue())
            hpp.write("\n")

        # Module-local union aliases spell by name from here on: AFTER the
        # using declaration (to avoid circular `using Shape = Shape;`) but
        # BEFORE function definitions (so signatures use the alias name).
        self._render_stack.enter_context(rendering(env_for(
            self.render_envs, RenderUnit.HEADER_TAIL)))

        # Function declarations (template definitions, stubs, and extern "C";
        # non-template signatures are already forward-declared above)
        emitted_func_decl = False
        for func in module.functions:
            if func.is_generator:
                continue  # The factory is emitted in the source file
            if func.is_async:
                # Async defs go through AsyncCoroCodegen.gen_factory_forward_decl
                # earlier in the pipeline; gen_function_decl would otherwise
                # emit a stray sync template stub for generic async defs.
                continue
            if self.functions.gen_function_decl(hpp, func):
                emitted_func_decl = True

        if emitted_func_decl:
            hpp.write("\n")
        return sorted_records

    def _imported_aliases(self) -> 'list[tuple[str, str, str, TypeAliasInfo]]':
        """(local name, source module, name there, declaration) of every
        type alias the module imports, in import order -- an import a later
        definition shadows included, as its `using` was emitted before."""
        if self._imported_alias_list is None:
            compiler = require_current_compiler()
            out: list[tuple[str, str, str, TypeAliasInfo]] = []
            own = self.analyzer.ctx.module_name
            for local, (src, orig) in self.analyzer.ctx.imported_names.items():
                # The module's own alias of the name is the one its header
                # declares.
                if compiler.own_alias_decl(own, local) is not None:
                    continue
                # The declarer an import records (a star import of a
                # re-exported alias records the alias's own declarer).
                decl = compiler.own_alias_decl(src, orig)
                if decl is not None and not self._names_a_namespace(local):
                    out.append((local, src, orig, decl))
            self._imported_alias_list = out
        return self._imported_alias_list

    def _names_a_namespace(self, name: str) -> bool:
        """Whether C++ has a namespace where an alias `name` in our header
        would stand: a package may import a name one of its submodules has.
        No alias is declared then; what names the object names its
        definition."""
        return (qualified_cpp_name(self.ctx.module_name, name).removeprefix("::")
                in require_current_compiler().cpp_namespaces)

    def _reexport_buckets(self) -> 'dict[SymbolKind, list[tuple[str, str, str, object]]]':
        """The module's imported names by kind, from its attribute cells,
        bucketed once per module."""
        if self._reexport_bucket_cache is not None:
            return self._reexport_bucket_cache
        table = self.analyzer.ctx.module_attributes or {}
        buckets: dict[SymbolKind, list[tuple[str, str, str, object]]] = {
            kind: [] for kind in (SymbolKind.FUNCTION, SymbolKind.RECORD,
                                  SymbolKind.PROTOCOL_DYNAMIC, SymbolKind.ENUM,
                                  SymbolKind.VARIABLE)}
        for name, cell in table.items():
            bd = cell.binding
            if bd.defining_module is None:
                continue  # local definition
            # A name of ours re-imported through a peer (`from n import X
            # as Y` where n imports X from us) needs no alias: use sites
            # resolve it to our own definition, which the alias would
            # precede.
            if bd.defining_module == self.ctx.module_name:
                continue
            # A function's alias may have another name (an overload's, a C
            # symbol).
            if bd.kind is not SymbolKind.FUNCTION and self._names_a_namespace(name):
                continue
            # The binding's `info` carries the kind-specific payload
            # (function infos / RecordInfo / enum NominalType / variable
            # TpyType). Pass it through so the kind-specific blocks
            # below can apply their filters (decorator stubs, native,
            # cpp_template, special_handling) even for direct imports
            # from implicit-stdlib roots where the consumer module's
            # registry isn't populated.
            entry = (name, bd.defining_module, bd.canonical_name, bd.info)
            # @dynamic protocols compile to abstract base classes (real
            # types), so a `using X = ns::Base;` alias works. Static
            # protocols compile to C++ concepts, which need template-form
            # alias syntax incompatible with the bucketing emit path;
            # consumers reach them via full qualification instead.
            bucket = buckets.get(bd.kind)
            if bucket is not None:
                bucket.append(entry)
        for bucket in buckets.values():
            bucket.sort()
        self._reexport_bucket_cache = buckets
        return buckets

    def _gen_reexport_using_decls(self, hpp: TextIO) -> None:
        """Emit `using` declarations for re-exported symbols (functions /
        records / enums / variables), each block from its bucket of the
        final attribute cells (`_reexport_buckets`); the alias bucket is
        emitted ahead of the function forward declarations."""
        buckets = self._reexport_buckets()
        func_reexports = buckets[SymbolKind.FUNCTION]
        record_reexports = buckets[SymbolKind.RECORD]
        protocol_reexports = buckets[SymbolKind.PROTOCOL_DYNAMIC]
        enum_reexports = buckets[SymbolKind.ENUM]
        var_reexports = buckets[SymbolKind.VARIABLE]

        # Re-exported functions
        if func_reexports:
            any_written = False
            for local_name, source_module, original_name, info in func_reexports:
                # Cycle suppression: functions aren't forward-declared
                # in `<peer>_fwd.hpp`, so a `using` for a cycle peer's
                # function would reach into the peer's full header.
                # Consumers qualify through the defining module
                # directly, so this is interop-surface only.
                if source_module in self.ctx.cycle_peers:
                    continue
                # `info` is the FunctionInfo list from the binding (set
                # at install time); prefer it over registry.get_function
                # which is None for direct implicit-stdlib imports
                # bypassing the consumer's local registry.
                func_infos = info if isinstance(info, list) else (
                    self.ctx.analyzer.registry.get_function(local_name))
                # For C-linkage functions, emit an extern "C" re-declaration.
                # Using/alias re-exports don't work because the C++ name may
                # differ from the Python name (e.g., @native("SDL_GetTicks", binding="C") def get_ticks).
                # extern "C" re-decls don't reach into a sub-namespace, so
                # the sibling-cycle suppression below does not apply here.
                if func_infos and (func_infos[0].is_native_c or func_infos[0].is_extern_c):
                    self.functions.gen_extern_c_redecl(hpp, func_infos[0])
                    any_written = True
                    continue
                # Skip decorator stubs and bindings (no TPy definition to name)
                if func_infos and all(
                    fi.is_decorator_stub or is_binding(fi) or fi.special_handling
                    for fi in func_infos
                ):
                    continue
                # Sibling cycle: the same shape as the cycle_peers check
                # above, induced by the parent-walk in
                # `_write_header_preamble` for descendant submodules.
                # Skipped only after the extern "C" re-decl branch since
                # that one doesn't reach into the sub-namespace.
                if self._is_descendant_submodule(source_module):
                    continue
                # Variants of an overload set have their own names, and an
                # alias of one would be a second name no call spells.
                variant_names = [fi.variant_cpp_name for fi in func_infos or ()
                                 if fi.variant_cpp_name is not None]
                if variant_names:
                    for vname in variant_names:
                        if not self._names_a_namespace(vname):
                            hpp.write(f"using {qualified_cpp_name(source_module, vname)};\n")
                            any_written = True
                    continue
                if self._names_a_namespace(local_name):
                    continue
                qualified = qualified_cpp_name(source_module, original_name)
                if local_name == original_name:
                    hpp.write(f"using {qualified};\n")
                else:
                    hpp.write(f"inline auto& {local_name} = {qualified};\n")
                any_written = True
            if any_written:
                hpp.write("\n")

        # Re-exported records / enums. Skip nested types (`.` in name): a
        # `using ::ns::Container::Inner;` at namespace scope is illegal C++
        # (using-declaration for a member at non-class scope); the inner
        # type is accessible through the outer's `using`. Also skip natives
        # / @builtin_type stubs (no namespace declaration to point at).
        # Enums also suppress cycle-peer re-exports (revisitable -- the
        # enum defined in `<peer>_fwd.hpp` would in principle
        # be `using`'d safely).
        def _record_skip(info: object, name: str) -> bool:
            ri = info if isinstance(info, RecordInfo) else (
                self.analyzer.registry.get_record(name))
            return ri is not None and (ri.is_native or ri.is_keyword_stub)

        def _enum_skip(info: object, name: str) -> bool:
            et = info if info is not None else (
                self.analyzer.registry.get_enum(name))
            einfo = enum_info_of(et) if et is not None else None
            return einfo is not None and einfo.is_native

        # Mirrors `protocol_reexports_external` below; downstream record
        # references already use the fully-qualified `::tpystd::X::Foo`
        # form, so the unqualified alias would only matter inside this
        # header and fails the cyclic-include ordering check.
        record_reexports_external = [
            e for e in record_reexports
            if e[1] not in self.ctx.implicit_stdlib_modules
        ]
        # When this module is a package re-exporting records/enums from
        # a descendant submodule, the sub's header pulls in our header
        # via the parent-walk (`_write_header_preamble`), so the
        # following `using ::cur::sub::Name;` lines would otherwise
        # resolve against a not-yet-opened `cur::sub` namespace whenever
        # the sub is compiled first. Forward-declare those types in
        # their (relative) sub-namespace so the using-decls resolve at
        # any include order. Iterate the implicit-stdlib-filtered list
        # so we don't fwd-decl entries the emit-block will drop anyway.
        self._emit_sibling_submodule_fwd_decls(
            hpp, record_reexports_external, enum_reexports,
            _record_skip, _enum_skip)
        self._emit_alias_using_block(hpp, record_reexports_external, _record_skip)

        # Re-exported protocols (@dynamic generates an abstract base
        # class with the protocol's clean name; @static protocols
        # generate a C++ concept. Either way, a `using` declaration
        # makes the name accessible in the consuming module's scope so
        # references like `Box[SomeProto]` resolve at the C++ level.
        # Native marker protocols (NativeIterable, ValueType, etc.)
        # don't define a concept at the user-facing name and skip the
        # `using` -- consumers reach them through `tpy::` qualification.
        def _protocol_skip(info: object, name: str) -> bool:
            # info here is a ProtocolInfo (per symbol_binding); skip
            # native marker protocols (NativeIterable, ValueType, ...).
            # These map to C++ concepts at fixed ::tpy:: qnames and
            # don't have a TPy-generated using target.
            if isinstance(info, ProtocolInfo):
                return info.cpp_concept is not None
            return False

        # Filter out implicit-stdlib sources: the stdlib stub build
        # (each module compiled standalone for caching) doesn't have
        # later-in-chain headers visible yet when the using-declaration
        # is processed. Tpy._core importing typing.Iterable etc. is the
        # canonical case -- those names work via full qualification in
        # downstream emit paths, so skipping the `using` is safe. The
        # cross-module case that DOES need the `using` is outside-stdlib
        # (e.g. asyncio importing protocols from a sibling submodule).
        # Descendant-submodule sources are NOT dropped here unlike the
        # function/variable paths above: a static protocol compiles to
        # a C++ concept (not forward-declarable), and the parent's own
        # .cpp emits bare protocol names in function signatures
        # (e.g. `Box<AnyTask>&&` in asyncio.cpp), relying on this
        # `using` to bring the name into scope. The cycle would only
        # actually fire if the source sub-module itself triggers the
        # parent-walk back via a dotted user-module import; that
        # narrower shape isn't reproduced in the test corpus today.
        protocol_reexports_external = [
            e for e in protocol_reexports
            if e[1] not in self.ctx.implicit_stdlib_modules
        ]
        self._emit_alias_using_block(
            hpp, protocol_reexports_external, _protocol_skip,
            skip_cycle_peers=True)
        self._emit_alias_using_block(
            hpp, enum_reexports, _enum_skip, skip_cycle_peers=True)

        # Re-exported variables. Skip:
        #   - variables whose ultimate source is a native_module (no
        #     namespace path; their use sites resolve via
        #     ModuleVarInfo.native_cpp_name);
        #   - variables sourced from a cycle peer (variables aren't
        #     declared in `<peer>_fwd.hpp`, so a `using` would reach
        #     into the peer's full header);
        #   - variables sourced from a descendant submodule (the sub's
        #     parent-walk pulls us back in, so the `using` would
        #     resolve against a not-yet-opened sub namespace whenever
        #     the sub is compiled first -- mirror of the function path
        #     above). Safe to drop now that `default_to_cpp` routes
        #     default-arg references through the defining module.
        if var_reexports:
            any_written = False
            for local_name, source_module, original_name, _info in var_reexports:
                if (source_module in self.ctx.cycle_peers
                        or self._is_descendant_submodule(source_module)):
                    continue
                src_info = self.analyzer.registry.get_module(source_module)
                if src_info is not None and src_info.is_native_module:
                    continue
                # A native_global in a *regular* module has no
                # `::<module_ns>::<name>` definition (it's substituted inline
                # at use sites via its native symbol), so a re-export alias to
                # it would dangle. Use sites resolve it through
                # ModuleVarInfo.native_cpp_name regardless, same as the
                # native-module-sourced variables skipped above.
                if src_info is not None:
                    src_var = src_info.variables.get(original_name)
                    if src_var is not None and src_var.native_cpp_name is not None:
                        continue
                qualified = qualified_cpp_name(source_module, original_name)
                hpp.write(f"inline auto& {local_name} = {qualified};\n")
                any_written = True
            if any_written:
                hpp.write("\n")

    def _is_descendant_submodule(self, source_module: str) -> bool:
        """True when `source_module` is a strict descendant of the
        current (package) module. Used to identify re-exports that
        induce a parent<->sub header cycle: the sub's parent-walk
        emits our header first, so any `using ::cur::sub::Name;`
        we emit inside our namespace runs while `cur::sub` is mid-
        parsing and hasn't opened yet.
        """
        cur = self.ctx.module_name
        return source_module.startswith(cur + ".")

    def _emit_sibling_submodule_fwd_decls(
        self, hpp: TextIO,
        record_entries: list[tuple[str, str, str, object]],
        enum_entries: list[tuple[str, str, str, object]],
        record_skip: Callable[[object, str], bool],
        enum_skip: Callable[[object, str], bool],
    ) -> None:
        """Emit forward declarations of records/enums re-exported from
        descendant submodules, grouped by relative sub-namespace path.
        Lives inside our own namespace block, so relative names like
        `namespace sub { struct X; }` resolve to `cur::sub::X` and
        satisfy the using-decls emitted just after this block. Skip
        filters mirror the using-decl emitter so we don't fwd-decl
        natives, keyword stubs, or nested-name types that the
        using-decl emitter would also reject.
        """
        cur_ns_prefix = module_to_cpp_namespace(self.ctx.module_name) + "::"
        by_subpath: dict[str, list[str]] = {}

        def add(entry, kind: str, skip_fn: Callable[[object, str], bool]) -> None:
            local_name, source_module, original_name, info = entry
            if not self._is_descendant_submodule(source_module):
                return
            if "." in local_name or "." in original_name:
                return
            if skip_fn(info, original_name):
                return
            # A `cpp_namespace` setting can put the submodule outside our
            # namespace, where a relative forward declaration cannot reach.
            sub_ns = module_to_cpp_namespace(source_module)
            if not sub_ns.startswith(cur_ns_prefix):
                return
            subpath = sub_ns[len(cur_ns_prefix):]
            if kind == "record":
                ri = info if isinstance(info, RecordInfo) else (
                    self.analyzer.registry.get_record(original_name))
                if ri is not None and ri.type_params:
                    # Class template: mirror the full template header from
                    # `gen_record_template_header` so the forward decl
                    # agrees with the sub-header's declaration.
                    header = self.protocols.gen_record_template_header(
                        ri.type_params, ri.type_param_bounds,
                        ri.type_param_kinds)
                    by_subpath.setdefault(subpath, []).append(
                        f"{header} struct {original_name};")
                else:
                    by_subpath.setdefault(subpath, []).append(
                        f"struct {original_name};")
            else:
                # `enum class Name : underlying;` -- underlying must
                # match the definition, so it comes from the enum's
                # EnumInfo, as in `_gen_enum_decl`.
                et = info if info is not None else (
                    self.analyzer.registry.get_enum(original_name))
                einfo = enum_info_of(et) if et is not None else None
                underlying = (einfo.underlying_type.to_cpp()
                              if einfo is not None else "int32_t")
                by_subpath.setdefault(subpath, []).append(
                    f"enum class {original_name} : {underlying};")

        for entry in record_entries:
            add(entry, "record", record_skip)
        for entry in enum_entries:
            add(entry, "enum", enum_skip)

        if not by_subpath:
            return
        for subpath in sorted(by_subpath):
            decls = " ".join(by_subpath[subpath])
            hpp.write(f"namespace {subpath} {{ {decls} }}\n")
        hpp.write("\n")

    def _emit_alias_using_block(
        self, hpp: TextIO,
        entries: list[tuple[str, str, str, object]],
        skip: Callable[[object, str], bool],
        *, skip_cycle_peers: bool = False,
    ) -> None:
        """Emit `using ::ns::Foo;` (or `using Local = ::ns::Foo;`) for
        each entry in `entries`, skipping nested types and entries the
        predicate rejects. Entries are `(local_name, source_module,
        original_name, info)` tuples sourced from the bucketing pass in
        `_gen_reexport_using_decls`. Trailing blank line if anything
        was written.
        """
        if not entries:
            return
        any_written = False
        for local_name, source_module, original_name, info in entries:
            if skip_cycle_peers and source_module in self.ctx.cycle_peers:
                continue
            if "." in local_name or "." in original_name:
                continue
            if skip(info, original_name):
                continue
            qualified = qualified_cpp_name(source_module, original_name)
            params = (list(info.type_params)
                      if isinstance(info, RecordInfo) else [])
            if local_name == original_name:
                hpp.write(f"using {qualified};\n")
            elif params:
                # A class template's alias is an alias template; its bounds
                # stay on the class, checked where it is instantiated.
                parts = self.protocols.gen_record_template_parts(
                    params, {}, info.type_param_kinds)
                hpp.write(f"template<{', '.join(parts)}>\n"
                          f"using {local_name} = "
                          f"{qualified}<{', '.join(type_param_cpp_args(params))}>;\n")
            else:
                hpp.write(f"using {local_name} = {qualified};\n")
            any_written = True
        if any_written:
            hpp.write("\n")

    def _gen_recursive_union_struct(
        self, out: TextIO, name: str, typ: UnionType,
        type_params: 'list[str] | None' = None,
        type_param_kinds: 'list | None' = None,
    ) -> None:
        """Generate a wrapper struct for a recursive union type alias.

        Non-generic (`type JsonValue = ... | list[JsonValue]`):
          struct JsonValue {
              using variant_type = ::tpy::Union<...>;
              variant_type value;
              JsonValue() = default;
              template<typename __tpy_Arg> requires ... JsonValue(__tpy_Arg&& v) : value(...) {}
              bool operator==(const JsonValue&) const = default;
          };

        Generic (`type Tree[T] = T | list[Tree[T]]`): one template per alias
        name. The default ctor / `operator==` are constrained so an
        instantiation with a non-default-constructible / non-comparable T
        loses just that member (clean error at the use site) rather than an
        ill-formed struct.

        `operator==` is defaulted at both shapes and compares the
        `variant_type` member, which is `::tpy::Union` -- the type that owns
        Python's by-value comparison across alternatives. An alias whose leaf
        type has no equality of its own does NOT get a clean use-site error
        from that: `std::variant`'s own `operator==` is not SFINAE-friendly
        (libstdc++ hard-errors inside `<variant>`, and both toolchains report
        `std::equality_comparable` as true for such a variant), so the
        defaulted operator here is neither deleted nor located. That gap is
        `BUGS.md#container-compare-record-without-eq`; it predates the
        `::tpy::Union` spelling and is unchanged by it.
        """
        cpp_members = [
            "std::monostate" if is_void_like_type(m) else self.types.type_to_cpp(m)
            for m in typ.members
        ]
        # `::tpy::Union` regardless of the alias's OVERALL value-ness: the
        # wrapper struct IS the storage form, so its numeric alternatives have
        # to compare by value even when the alias as a whole is not a value
        # type (`type V = int | float | str | list[V]` -- the list member
        # makes it non-value, and `[1] == [1.0]` through it must still be
        # True).
        variant_type = f"::tpy::Union<{', '.join(cpp_members)}>"
        default_req = eq_req = ""
        if type_params:
            header = self.protocols.gen_record_template_header(
                type_params, {}, type_param_kinds or [])
            out.write(f"{header}\n")
            default_req = " requires std::default_initializable<variant_type>"
            eq_req = " requires std::equality_comparable<variant_type>"
        out.write(f"struct {name} {{\n")
        out.write(f"    using variant_type = {variant_type};\n")
        out.write(f"    variant_type value;\n\n")
        out.write(f"    {name}(){default_req} = default;\n")
        # A compiler-owned name: the alias itself may be spelled `T`.
        out.write(f"    template<typename __tpy_Arg>\n")
        out.write(f"        requires std::constructible_from<variant_type, __tpy_Arg&&>\n")
        out.write(f"    {name}(__tpy_Arg&& v) : value(std::forward<__tpy_Arg>(v)) {{}}\n\n")
        out.write(f"    bool operator==(const {name}&) const{eq_req} = default;\n\n")
        self._gen_recursive_alias_text(out, name)
        out.write(f"}};\n")

    @staticmethod
    def _gen_recursive_alias_text(out: TextIO, name: str) -> None:
        """The wrapper's str() and repr() are its held value's, so a top-level
        str member prints unquoted under str() and print(). The value is
        passed as its std::variant base: as the Union itself it would bind the
        generic `__str__(const T&)`, whose operator<< leg reaches this
        wrapper's own operator<< (ADL through the alternatives, then the
        converting constructor) and recurses."""
        base = "const typename variant_type::base_variant&"
        out.write(f"    std::string __str__() const {{\n"
                  f"        return ::tpy::__str__(static_cast<{base}>(value));\n"
                  f"    }}\n")
        out.write(f"    std::string __repr__() const {{\n"
                  f"        return ::tpy::__repr__(static_cast<{base}>(value));\n"
                  f"    }}\n\n")
        out.write(f"    friend std::ostream& operator<<(std::ostream& os, const {name}& v) {{\n")
        out.write(f"        return os << v.__str__();\n")
        out.write(f"    }}\n")

    def _gen_enum_decl(self, out: TextIO, enum) -> None:
        """Generate C++ enum class declaration (no helpers)."""
        enum_type = self.ctx.analyzer.registry.get_enum(enum.name)
        if not enum_type:
            return
        underlying = enum_info_of(enum_type).underlying_type.to_cpp()

        out.write(f"enum class {enum.name} : {underlying} {{\n")
        for member_name, value, _ in enum.members:
            out.write(f"    {member_name} = {value},\n")
        out.write("};\n\n")

    def _gen_dynamic_adapter_specs(self, out: TextIO, module: TpyModule,
                                    dynamic_protocols: list) -> None:
        """Generate ::tpy::Adapter/RefAdapter partial specializations (global scope)."""
        ns = module_to_cpp_namespace(self.ctx.module_name)
        for protocol in dynamic_protocols:
            self.protocols.gen_dynamic_adapter_specs(out, protocol, ns)
            out.write("\n")

    def _gen_enum_util_decls_for(self, out: TextIO, enums: list) -> None:
        """Generate ::tpy::EnumUtil<E> specialization declarations for given enums."""
        cur_module = self.ctx.module_name
        for enum in enums:
            enum_type = self.ctx.analyzer.registry.get_enum(enum.name)
            if not enum_type:
                continue
            einfo = enum_info_of(enum_type)
            underlying = einfo.underlying_type.to_cpp()
            qualified = enum_cpp_name(enum_type, cur_module, absolute=True)
            short_name = bare_name(enum.name)
            member_count = len(enum.members)
            str_is_value = "true" if einfo.str_is_value else "false"
            out.write(f"template<>\n")
            out.write(f"struct tpy::EnumUtil<{qualified}> {{\n")
            out.write(f"    static constexpr std::string_view type_name = \"{short_name}\";\n")
            out.write(f"    static constexpr bool str_is_value = {str_is_value};\n")
            int_valued = "true" if einfo.is_int_enum else "false"
            out.write(f"    static constexpr bool int_valued = {int_valued};\n")
            out.write(f"    static std::string_view name({qualified} e);\n")
            out.write(f"    static const std::array<{qualified}, {member_count}> members;\n")
            out.write(f"    static {qualified} from_value({underlying} v);\n")
            out.write(f"    static {qualified} from_name(std::string_view s);\n")
            out.write(f"    static std::optional<{qualified}> try_parse(std::string_view s);\n")
            out.write(f"}};\n\n")

    def _gen_enum_operator_ostream(self, out: TextIO, enum) -> None:
        """Generate inline operator<< inside user namespace."""
        cpp_name = enum.name.replace(".", "::")
        out.write(f"inline std::ostream& operator<<(std::ostream& __os, {cpp_name} __e) {{\n")
        out.write(f"    return ::tpy::detail::write_enum_str(__os, __e);\n")
        out.write(f"}}\n\n")

    def _gen_enum_source_defs(self, out: TextIO, module: TpyModule) -> None:
        """Generate ::tpy::EnumUtil<E> member definitions in namespace tpy."""
        cur_module = self.ctx.module_name
        out.write("namespace tpy {\n\n")
        for enum in module.all_enums():
            enum_type = self.ctx.analyzer.registry.get_enum(enum.name)
            if not enum_type:
                continue
            einfo = enum_info_of(enum_type)
            underlying = einfo.underlying_type.to_cpp()
            qualified = enum_cpp_name(enum_type, cur_module, absolute=True)
            short_name = bare_name(enum.name)
            member_count = len(enum.members)
            # cpp_of(python_name) -> C++ enumerator name (Python name if no
            # native_member() override). Used at every site that emits a
            # `qualified::<member>` C++ symbol reference. Sites that emit
            # the Python-side string (name() return value, try_parse key)
            # keep the Python name. Built once per enum to avoid O(N**2)
            # over the per-member emission loops.
            _cpp_map = einfo.cpp_member_name_map
            def cpp_of(n: str, _m: dict[str, str] = _cpp_map) -> str:
                return _m.get(n, n)

            # @native enum + explicit values: pin each declared value to the
            # C++ side at compile time. Lives in the .cpp (not the .hpp) so it
            # doesn't bloat every translation unit that includes the header --
            # the assertion still fires at the same point, when this .cpp
            # compiles. auto()/native_member() opt out -- the user did not
            # declare a value.
            if enum.is_native and enum.has_explicit_values:
                for member_name, value, _ in enum.members:
                    out.write(
                        f"static_assert(static_cast<{underlying}>({qualified}::{cpp_of(member_name)}) == {value}, "
                        f"\"TPy-declared value for {short_name}.{member_name} does not match C++ side\");\n"
                    )
                out.write("\n")

            # name()
            out.write(f"std::string_view EnumUtil<{qualified}>::name({qualified} __e) {{\n")
            out.write(f"    switch (__e) {{\n")
            for member_name, _, _ in enum.members:
                out.write(
                    f"        case {qualified}::{cpp_of(member_name)}: "
                    f"return \"{member_name}\";\n"
                )
            # Internal invariant: TPy enum values are always one of the declared
            # cases, so the default is unreachable from well-typed code. Stays
            # panic (not raise<ValueError>) -- the from_value path below already
            # raises ValueError for user-supplied invalid values.
            out.write(f"        default: tpy_panic(\"invalid enum value\");\n")
            out.write(f"    }}\n")
            out.write(f"}}\n\n")

            # members
            out.write(f"const std::array<{qualified}, {member_count}>\n")
            out.write(f"EnumUtil<{qualified}>::members = {{\n")
            for member_name, _, _ in enum.members:
                out.write(f"    {qualified}::{cpp_of(member_name)},\n")
            out.write(f"}};\n\n")

            # from_value(). For @native enums the C++ side is the source
            # of truth for member values, so cases key off the C++
            # enumerator's actual value (not the TPy-declared int, which
            # may be `auto()`-assigned and meaningless for the binding).
            out.write(f"{qualified} EnumUtil<{qualified}>::from_value({underlying} __v) {{\n")
            out.write(f"    switch (__v) {{\n")
            for member_name, value, _ in enum.members:
                if enum.is_native:
                    out.write(
                        f"        case static_cast<{underlying}>({qualified}::{cpp_of(member_name)}): "
                        f"return {qualified}::{cpp_of(member_name)};\n"
                    )
                else:
                    out.write(f"        case {value}: return {qualified}::{member_name};\n")
            out.write(f"        default: raise<ValueError>(\"{{}} is not a valid {enum.name}\", __v);\n")
            out.write(f"    }}\n")
            out.write(f"}}\n\n")

            # try_parse(): keys are Python-side names (user-facing), returns
            # are C++ enumerators (which may differ for @native enums).
            out.write(f"std::optional<{qualified}> EnumUtil<{qualified}>::try_parse(std::string_view __name) {{\n")
            member_names = [name for name, _, _ in enum.members]
            if len(member_names) >= STRING_SWITCH_THRESHOLD:
                self._gen_enum_try_parse_switch(out, qualified, member_names, cpp_of)
            else:
                for member_name in member_names:
                    out.write(
                        f"    if (__name == {cpp_string_literal_expr(member_name)}) "
                        f"return {qualified}::{cpp_of(member_name)};\n"
                    )
            out.write(f"    return std::nullopt;\n")
            out.write(f"}}\n\n")

            # from_name() delegates to try_parse()
            out.write(f"{qualified} EnumUtil<{qualified}>::from_name(std::string_view __name) {{\n")
            out.write(f"    auto __result = try_parse(__name);\n")
            out.write(f"    if (!__result.has_value()) raise<KeyError>(\"{{}}\", __name);\n")
            out.write(f"    return *__result;\n")
            out.write(f"}}\n\n")

        out.write("} // namespace tpy\n\n")

    @staticmethod
    def _gen_enum_try_parse_switch(
        out: TextIO, qualified: str,
        member_names: list[str],
        cpp_of: Callable[[str], str],
    ) -> None:
        """Generate switch-based try_parse for enum with many members.

        `cpp_of` maps Python-side member names to C++ enumerator names
        (identity for tpy-defined enums; honors native_member() overrides
        for @native enums). Members are keyed by Python name (user-facing
        string), returned as their C++ enumerator.
        """
        kind, param, _buckets = find_best_discriminator(member_names)

        # Build bucket -> [member_name] mapping
        buckets: dict[int, list[str]] = {}
        for name in member_names:
            buckets.setdefault(discriminator_key(name, kind, param), []).append(name)

        if kind == "length":
            out.write(f"    switch (__name.size()) {{\n")
            case_indent = "    "
            body_indent = "        "
        else:
            out.write(f"    if (__name.size() >= {param + 1}) {{\n")
            out.write(f"        switch (static_cast<unsigned char>(__name[{param}])) {{\n")
            case_indent = "        "
            body_indent = "            "

        for disc_value in sorted(buckets.keys()):
            names = buckets[disc_value]
            out.write(f"{case_indent}case {case_label(disc_value, kind)}: {{\n")
            for name in names:
                out.write(
                    f"{body_indent}if (__name == {cpp_string_literal_expr(name)}) "
                    f"return {qualified}::{cpp_of(name)};\n"
                )
            out.write(f"{body_indent}break;\n")
            out.write(f"{case_indent}}}\n")

        out.write(f"{case_indent}}}\n")
        if kind == "char_at":
            out.write(f"    }}\n")

    def _module_to_include_path(self, module_name: str, *,
                                 prefer_fwd: bool = False) -> str:
        """Convert dotted module name to include path.

        When `prefer_fwd` is True AND `module_name` is a cycle peer of
        the current module, returns `<mod>_fwd.hpp` instead of
        `<mod>.hpp`. The fwd header carries forward declarations of
        the peer's records / enums / @dynamic protocols so the cyclic
        include resolves without requiring complete types.
        """
        from .context import module_to_include_path
        path = module_to_include_path(module_name)
        if prefer_fwd and module_name in self.ctx.cycle_peers:
            if path.endswith(".hpp"):
                return path[:-len(".hpp")] + "_fwd.hpp"
        return path

    def _write_header_preamble(self, out: TextIO,
                               native_funcs: list[TpyFunction] | None = None,
                               native_globals: list[TpyVarDecl] | None = None,
                               directives: ModuleDirectives | None = None,
                               fwd_includes: list[tuple[str, str | None]] | None = None) -> None:
        out.write("// Generated by TurboPython Compiler\n")
        out.write("#pragma once\n\n")
        out.write('#include <tpy/tpy.hpp>\n')
        included: set[str] = set()
        # What the module's own `_fwd.hpp` already includes is not written
        # again: an unguarded user header must be seen once.
        included_headers: set[tuple[str, str | None]] = set(fwd_includes or ())
        if directives and directives.includes and not fwd_includes:
            for include_path, platform in directives.includes:
                _write_settings_include(out, include_path, platform, included_headers)
            out.write('\n')
        if self.ctx.cycle_peers:
            own_fwd = self._module_to_include_path(self.ctx.module_name, prefer_fwd=True)
            out.write(f'#include "{own_fwd}"\n')
        # Skip implicit stdlib peers we don't actually depend on -- auto-
        # including unrelated peers creates cycles when two stdlib modules
        # cross-reference each other. Strip self-parent prefixes because
        # qname-derived reach collapses `tpy.Foo` to "tpy" even for types
        # defined in this module.
        own_deps = set(self.ctx.user_module_imports) | set(self.analyzer.ctx.reached)
        own_parents = {
            ".".join(self.ctx.module_name.split(".")[:i + 1])
            for i in range(self.ctx.module_name.count("."))
        }
        own_parents.add(self.ctx.module_name)
        own_deps -= own_parents
        # Closed-under-prefixes set of deps: dep `tpy._core._types` makes
        # peer `tpy._core` match (peer is an ancestor of a dep). Direction
        # 1 (peer descends from a dep) still keys on `own_deps` itself --
        # NOT this closure -- because parent-stripping above removed
        # `own_parents` from `own_deps` to suppress self-refs, and a
        # full prefix-closure would re-add them.
        dep_prefix_closure = set(own_deps)
        for dep in own_deps:
            dep_parts = dep.split(".")
            for i in range(1, len(dep_parts)):
                dep_prefix_closure.add(".".join(dep_parts[:i]))

        def _dep_match(peer: str) -> bool:
            if peer in dep_prefix_closure:
                return True
            peer_parts = peer.split(".")
            for i in range(1, len(peer_parts)):
                if ".".join(peer_parts[:i]) in own_deps:
                    return True
            return False

        for implicit_mod in sorted(self.ctx.implicit_stdlib_modules):
            if implicit_mod == self.ctx.module_name:
                continue
            mod_info = self.analyzer.registry.get_module(implicit_mod)
            if mod_info and not mod_info.generates_header:
                continue
            if not _dep_match(implicit_mod):
                continue
            if implicit_mod in self.ctx.all_user_modules:
                include_path = self._module_to_include_path(implicit_mod)
                out.write(f'#include "{include_path}"\n')
                included.add(implicit_mod)
        def emit_native_includes(info) -> None:
            for inc, platform in info.includes:
                _write_settings_include(out, inc, platform, included_headers)

        def emit_header(path: str) -> None:
            out.write(f'#include "{path}"\n')

        self._walk_header_deps(included, emit_native_includes, emit_header)
        # Include macro dependency module headers (from MACRO_DEPS)
        for dep_mod in sorted(self.ctx.macro_dep_modules):
            if dep_mod in included or dep_mod == self.ctx.module_name:
                continue
            module_info = self.analyzer.registry.get_module(dep_mod)
            if module_info and (module_info.is_builtin or not module_info.generates_header):
                continue
            if dep_mod in self.ctx.all_user_modules:
                include_path = self._module_to_include_path(dep_mod)
                out.write(f'#include "{include_path}"\n')
                included.add(dep_mod)
        self._hpp_included = included
        out.write("\n")

        # Native global extern declarations go before the tpyapp namespace
        if native_globals:
            for stmt in native_globals:
                cpp_name = stmt.native_name or stmt.name
                var_type = resolve_stmt_type_cascade(stmt, self.analyzer, self.types)
                if stmt.linkage == VarLinkage.NATIVE_C_ARRAY:
                    # C array global: Ptr[T] -> extern "C" T name[];
                    # The incomplete array type decays to T* when used.
                    if isinstance(var_type, PtrType):
                        elem_cpp = var_type.pointee.to_cpp()
                    else:
                        elem_cpp = var_type.to_cpp()
                    out.write(f'extern "C" {elem_cpp} {cpp_name}[];\n')
                elif stmt.linkage == VarLinkage.NATIVE_C:
                    cpp_type = _native_global_cpp_type(stmt, var_type)
                    out.write(f'extern "C" {cpp_type} {cpp_name};\n')
                else:
                    cpp_type = _native_global_cpp_type(stmt, var_type)
                    ns, bare = FunctionGenerator._split_native_name(cpp_name)
                    if ns:
                        out.write(f"namespace {ns} {{ extern {cpp_type} {bare}; }}\n")
                    else:
                        out.write(f"extern {cpp_type} {bare};\n")
            out.write("\n")

        # Use nested namespace for dotted module names
        ns = module_to_cpp_namespace(self.ctx.module_name)
        out.write(f"namespace {ns} {{\n\n")

    def _walk_header_deps(self, included: set[str],
                          on_native: Callable[[ModuleInfo], None],
                          on_header: Callable[[str], None]) -> None:
        """The module header's dependency includes, in emit order: a native
        module's `__tpy__` "includes" go to `on_native`, a generated header's
        path to `on_header`; `included` names the modules already covered.

        Driven by the union of user_module_imports (today's literal-import
        set) and module_reached (types referenced through field/method
        chains), with parent packages first for dotted modules. Native
        modules have no .hpp to chain through, so the walk recurses through
        their own reach and the consumer sees every native-to-native include.
        """
        chase_visited: set[str] = set()

        def emit_non_native(mod_name: str) -> None:
            if mod_name == self.ctx.module_name or mod_name in included:
                return
            parts = mod_name.split('.')
            for i in range(1, len(parts)):
                parent_pkg = '.'.join(parts[:i])
                if parent_pkg == self.ctx.module_name:
                    continue
                if parent_pkg in self.ctx.all_user_modules and parent_pkg not in included:
                    parent_info = self.analyzer.registry.get_module(parent_pkg)
                    if parent_info is not None and not parent_info.generates_header:
                        # Native-module package init has no .hpp; surface its
                        # raw includes (if any) and mark as visited so we don't
                        # try again for sibling submodules.
                        on_native(parent_info)
                        included.add(parent_pkg)
                        continue
                    if self.ctx.module_name.startswith(f"{parent_pkg}.") and parent_pkg not in seed:
                        # Our package's header may be the one that includes ours.
                        continue
                    on_header(self._module_to_include_path(parent_pkg, prefer_fwd=True))
                    included.add(parent_pkg)
            on_header(self._module_to_include_path(mod_name, prefer_fwd=True))
            included.add(mod_name)

        seed = set(self.ctx.user_module_imports)
        seed.update(self.analyzer.ctx.reached)

        def visit(mod_name: str) -> None:
            if mod_name in chase_visited or mod_name == self.ctx.module_name:
                return
            chase_visited.add(mod_name)
            mod_info = self.analyzer.registry.get_module(mod_name)
            if mod_info is None:
                return
            if mod_info.is_builtin:
                return
            if not mod_info.generates_header:
                # Skip implicit stdlib native shims (decorator stubs, no C++)
                if mod_name in self.ctx.implicit_stdlib_modules:
                    return
                on_native(mod_info)
                for next_mod in sorted(mod_info.reached):
                    visit(next_mod)
                return
            # Non-native: emit the hpp; preprocessor handles its transitive deps.
            emit_non_native(mod_name)
            # A cycle member's header declares against its peers' forward
            # declarations (`<peer>_fwd.hpp`), so a module outside the cycle
            # includes the peers' full headers for what those name: an
            # operator or overload candidate's by-value parameter.
            peers = self.ctx.module_cycles.get(mod_name, frozenset())
            if self.ctx.module_name not in peers:
                for peer in sorted(peers):
                    visit(peer)

        for user_mod in sorted(seed):
            visit(user_mod)

    def _fwd_owned_includes(self, module: TpyModule) -> list[tuple[str, str | None]]:
        """The user C++ headers a cycle member's `_fwd.hpp` includes: when it
        carries a @native enum, whose C++ declaration comes from them, it owns
        the module's directive includes and its native modules' includes, and
        the full header gets them through it. Empty otherwise."""
        if not any(e.is_native for e in self._fwd_header_enums(module)):
            return []
        owned = list(module.directives.includes)

        def collect_native(info: ModuleInfo) -> None:
            owned.extend(info.includes)

        # Only native modules contribute; a generated header (a cycle
        # peer's among them) never lands in the fwd header.
        self._walk_header_deps(set(), collect_native, lambda _path: None)
        return owned

    def generate_fwd_header(self, module: TpyModule, module_name: str) -> str:
        """Emit `<mod>_fwd.hpp` -- forward declarations of every top-level
        record / @dynamic protocol defined in this module's namespace, the
        full definition of its top-level enums (with their EnumUtil
        declaration and operator<<), plus the namespace skeleton itself.
        Cycle peers in the same SCC include this header in place of
        `<mod>.hpp` to break the cyclic complete-type include while keeping
        access to the type names; the module's own header includes it too.

        Carries no record bodies or field layouts, so positions that need
        a peer record complete (by-value fields, container elements,
        concrete inheritance, ...) are rejected up-front by
        `_check_component_completeness`.
        """
        from .context import module_to_cpp_namespace
        ns = module_to_cpp_namespace(module_name)
        fwd_enums = self._fwd_header_enums(module)
        own_enums = [e for e in fwd_enums if not e.is_native]
        out_buf = io.StringIO()
        out_buf.write("// Generated by TurboPython Compiler -- forward declarations for cycle peers\n")
        out_buf.write("#pragma once\n\n")
        if fwd_enums:
            out_buf.write("#include <tpy/tpy.hpp>\n")
            # A @native enum's EnumUtil declaration names the user's C++
            # enum, declared by these headers.
            included_headers: set[tuple[str, str | None]] = set()
            for include_path, platform in self._fwd_owned_includes(module):
                _write_settings_include(out_buf, include_path, platform,
                                        included_headers)
            out_buf.write("\n")
        out_buf.write(f"namespace {ns} {{\n\n")
        # Top-level types only: `struct Outer::Inner;` is ill-formed C++.
        for record in module.records:
            out_buf.write(f"struct {record.name};\n")
        # A recursive alias's wrapper is declarable like a record: a peer
        # spells it at a reference position (`Tree&`) through this header.
        for name, entry in module.type_aliases.items():
            if name not in module.recursive_union_names:
                continue
            if entry[2]:
                header = self.protocols.gen_record_template_header(entry[2], {}, entry[3])
                out_buf.write(f"{header} struct {name};\n")
            else:
                out_buf.write(f"struct {name};\n")
        if own_enums and module.records:
            out_buf.write("\n")
        for enum in own_enums:
            self._gen_enum_decl(out_buf, enum)
        for protocol in module.protocols:
            # @dynamic protocols emit a `struct {Name}` base class that
            # IS forward-declarable. Static (structural) protocols emit
            # only a C++20 concept, which is NOT forward-declarable;
            # cycle peers using a static protocol's name as a template
            # constraint must include the full peer header (a complete-
            # type position for the completeness-graph reject gate).
            if protocol.is_dynamic:
                self.protocols.emit_dynamic_base_forward_decl(out_buf, protocol)
        out_buf.write(f"\n}} // namespace {ns}\n")
        if fwd_enums:
            out_buf.write("\n")
            self._gen_enum_util_decls_for(out_buf, fwd_enums)
            if own_enums:
                out_buf.write(f"namespace {ns} {{\n\n")
                for enum in own_enums:
                    self._gen_enum_operator_ostream(out_buf, enum)
                out_buf.write(f"}} // namespace {ns}\n")
        return out_buf.getvalue()

    def _fwd_header_enums(self, module: TpyModule) -> list[TpyEnum]:
        """The enums a cycle member's `_fwd.hpp` defines in full: they depend
        on nothing else in the module, and a peer's header needs them
        complete (a field default naming a member, a printed value). A
        @native enum contributes its EnumUtil declaration only (the user's
        C++ declares the enum); nested ones need their enclosing record."""
        if not self.ctx.cycle_peers:
            return []
        return list(module.enums)

    def generate_extension_glue(self, module: TpyModule, module_name: str) -> str:
        """Emit the CPython extension glue TU (delegates to ExtensionGenerator)."""
        return self.extension.generate_extension_glue(module, module_name)

    def _write_source_preamble(self, out: TextIO, module: TpyModule) -> None:
        out.write("// Generated by TurboPython Compiler\n")
        # Use full include path from include root (consistent with header includes)
        include_path = self._module_to_include_path(self.ctx.module_name)
        out.write(f'#include "{include_path}"\n')
        # Cycle peers: the .hpp included <peer>_fwd.hpp for each, but
        # the .cpp needs the FULL <peer>.hpp so function bodies can
        # see complete types of cycle peers' records.
        for peer in sorted(self.ctx.cycle_peers):
            if peer == self.ctx.module_name:
                continue
            out.write(f'#include "{self._module_to_include_path(peer)}"\n')
        for callee in self._init_callee_headers():
            out.write(f'#include "{self._module_to_include_path(callee)}"\n')
        # Inline generator bodies, ours and our dependencies'. They come after
        # every header above, which is what they need: a body may name anything
        # those headers declare, and inside an include cycle a header is parsed
        # before its own dependencies are complete.
        for inl_mod in self._inl_modules:
            out.write(f'#include "{self._module_to_inl_include_path(inl_mod)}"\n')
        out.write("\n")
        if self._native_init_targets:
            self.functions.gen_init_decls(out, self._native_init_targets)
        # EnumUtil definitions go before user namespace (they live in namespace tpy)
        if module.all_enums():
            self._gen_enum_source_defs(out, module)
        ns = module_to_cpp_namespace(self.ctx.module_name)
        out.write(f"namespace {ns} {{\n\n")

    def _write_header_epilogue(self, out: TextIO) -> None:
        ns = module_to_cpp_namespace(self.ctx.module_name)
        out.write(f"}} // namespace {ns}\n")


def _check_landings_read(table: 'PublishedLandings') -> None:
    """Every union member sema published for the module was applied by the
    conversion that builds the union there: any other is a position whose
    C++ picks the member some other way. An internal error, as the THIR
    validator's."""
    unread = table.unread()
    if not unread:
        return
    raise internal_error(
        "union.unread_landing",
        "the union member sema landed was never applied by the conversion "
        "at: " + "; ".join(_landing_position(b, path) for b, path in unread),
        getattr(unread[0][0].holder, "loc", None))


_HOLDER_KINDS: dict[type, str] = {
    TpyVarDecl: "declaration", TpyAssign: "assignment",
    TpyAugAssign: "augmented assignment", TpyReturn: "return",
    TpyYield: "yield", TpyCall: "call", TpyMethodCall: "method call",
    TpyBinOp: "operator", TpySubscript: "subscript",
    TpyArrayLiteral: "list literal", TpySetLiteral: "set literal",
    TpyDictLiteral: "dict literal", TpyIfExpr: "conditional expression",
    TpyVarargPack: "*args pack",
}


def _landing_position(b: 'Boundary', path: tuple) -> str:
    """A boundary in source terms: the statement or expression kind, the
    position in it, the element path and the line."""
    kind = _HOLDER_KINDS.get(type(b.holder), "expression")
    field, index = b.role
    where = field if index is None else f"{field} {index}"
    elem = (" element " + ".".join(map(str, path))) if path else ""
    loc = getattr(b.holder, "loc", None)
    line = f" (line {loc.line})" if loc is not None else ""
    return f"{kind} {where}{elem}{line}"
