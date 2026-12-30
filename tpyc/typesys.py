"""
TurboPython Type System

Defines the core types available in TurboPython:
- int32: 32-bit integer (maps to int32_t)
- Ptr[T]: Mutable pointer (maps to T*)
- Ptr[readonly[T]]: Read-only pointer (maps to const T*)
- Array[T, N], Span[T], list[T], dict[K, V]: Container types
- User-defined records (classes)
- NominalType: User-defined records/protocols and module-defined generics
"""

from __future__ import annotations
import math
from contextlib import contextmanager
from dataclasses import dataclass, field, replace as dc_replace
from enum import Enum, auto
from types import MappingProxyType
from typing import Any, Callable, ClassVar, Collection, Iterable, Iterator, Mapping, NamedTuple, NoReturn, Optional, Protocol, Sequence, TYPE_CHECKING, TypeVar

from . import qnames
from .codegen_error import CodeGenError
from .cpp_names import escape_cpp_name, qualified_cpp_name, type_param_cpp_name
from .compilation_context import compiled_module, get_current_compiler, require_current_compiler
from .identity_map import IdentityMap, IdentitySet, Shared
from .module_names import declared_qname
from .symbol_binding import SymbolKind, is_kind, walk_attribute_chain
from .facts import (FACT_CHECKS, Kind, Seal, check_trait_query, current_state,
                    fact, is_published, note_fallback_read, records_unsolved)

if TYPE_CHECKING:
    from .sema.storage_walk import StorageKey
    from .sema.own_copy import OptTraitKey
    from .type_def_registry import TypeDef
    from .parse.nodes import TpyArrayLiteral, TpyListRepeat, TpyListComprehension, TpyCall, TpyDictLiteral, TpyExpr, TpyFunction, TpyImport, TpyMethodCall, TypeRefNode, TpyExceptHandler


# Toggled (default off) only by qualified_type_str, so diagnostics can render
# module-qualified nominals without changing ordinary str(type). While set, a
# class of `_qualify_local_module` keeps the name it has there.
_qualify_nominals_in_str = False
_qualify_local_module: str | None = None

# Toggled (default off) by codegen only while emitting a record whose member
# name shadows a same-named local type. While set, a local record/enum leaf
# renders as its fully-qualified C++ spelling (`::tpyapp::mod::Name`) so the
# member can't shadow the type reference. Off everywhere else -> bare name.
_qualify_shadowed_nominals = False
# Set together with it where a spelling must survive ANY name in scope: a
# standard type renders `::std::vector` and a fixed-width integer
# `::std::int32_t`, since a C++ parameter or local may be named `std` or
# `int32_t` too.
_qualify_std_scalars = False
# Set together with it where a union alias the type resolver spells must
# follow the shadow rule too (a frame's holders); a record's declarations
# keep the alias name (TODO.md "Always fully-qualify local type references").
_qualify_shadowed_aliases = False


@contextmanager
def qualify_shadowed_nominals(nominals: bool = True, *, scalars: bool = False,
                              aliases: bool = False, inherit: bool = True):
    """Render local nominal leaves fully-qualified for the duration -- used
    around the C++ emission of a record whose member shadows a same-named
    type (`nominals`); `scalars` qualifies the standard types and
    fixed-width integers as well, `aliases` the union aliases the type
    resolver spells. Each adds to what encloses the block; with `inherit`
    off the block drops that."""
    global _qualify_shadowed_nominals, _qualify_std_scalars, _qualify_shadowed_aliases
    prev = (_qualify_shadowed_nominals, _qualify_std_scalars,
            _qualify_shadowed_aliases)
    base = prev if inherit else (False, False, False)
    _qualify_shadowed_nominals = base[0] or nominals
    _qualify_std_scalars = base[1] or scalars
    _qualify_shadowed_aliases = base[2] or aliases
    try:
        yield
    finally:
        (_qualify_shadowed_nominals, _qualify_std_scalars,
         _qualify_shadowed_aliases) = prev


def qualifying_shadowed_aliases() -> bool:
    """Whether a frame's holders are being spelled by the shadow rule
    (`qualify_shadowed_nominals(aliases=True)`): the type resolver then
    spells a union alias as `UnionType.to_cpp` does rather than by its
    name, and the module's own frame structs qualified."""
    return _qualify_shadowed_aliases


def spell_std(cpp: str) -> str:
    """A standard type's C++ spelling `std::...`, rooted at the global
    namespace (`::std::...`) under `qualify_shadowed_nominals(scalars=True)`
    -- read by every formatter that spells a `std::` type."""
    return f"::{cpp}" if _qualify_std_scalars else cpp


def qualifying_shadowed_nominals() -> bool:
    """Whether names that a caller's local could shadow spell their
    namespace here (under `qualify_shadowed_nominals`)."""
    return _qualify_shadowed_nominals


def qualifying_std_scalars() -> bool:
    """Whether a fixed-width integer spells `::std::int32_t` here (under
    `qualify_shadowed_nominals(scalars=True)`) -- read by its TypeDef's
    formatter, where its C++ spelling is decided."""
    return _qualify_std_scalars


def qualified_type_str(t: 'TpyType', local_module: str | None = None) -> str:
    """Render `t` like `str(t)` but with user class leaves (records, enums)
    qualified by their defining module (`red.Tag`, `list[m.Outer.Inner]`);
    a class of `local_module` -- the module being analyzed -- keeps its name
    there (`Outer.Inner`)."""
    global _qualify_nominals_in_str, _qualify_local_module
    prev = (_qualify_nominals_in_str, _qualify_local_module)
    _qualify_nominals_in_str, _qualify_local_module = True, local_module
    try:
        return str(t)
    finally:
        _qualify_nominals_in_str, _qualify_local_module = prev


def disambiguated_pair(expected: 'TpyType', actual: 'TpyType',
                       local_module: str | None = None) -> tuple[str, str]:
    """Render `(expected, actual)` for an `expected X, got Y` diagnostic.

    When the two read alike but are distinct types -- the same string
    (`Tag` vs `Tag`, `list[Tag]` vs `list[Tag]`) or two classes sharing a
    name (`Box` vs `Box[int]` of another module) -- qualify both
    (`qualified_type_str`) so the (correct) rejection is legible
    (`red.Tag` / `blue.Tag`); otherwise leave them plain.
    """
    e, a = str(expected), str(actual)
    same_name = (isinstance(expected, NominalType) and isinstance(actual, NominalType)
                 and expected.name == actual.name and not same_class(expected, actual))
    if e != a and not same_name:
        return e, a
    eq = qualified_type_str(expected, local_module)
    aq = qualified_type_str(actual, local_module)
    if eq != aq:
        return eq, aq
    return e, a


class TypeParamKind(Enum):
    """Kind of type parameter in a generic type."""
    TYPE = "type"  # A type parameter like T
    INT = "int"    # An integer literal like N


def bare_name(name: str) -> str:
    """Strip the dotted prefix from a (possibly nested) qualified name.

    `rsplit` returns the original string when the separator is absent, so
    this is safe for both `Foo` and `Outer.Inner` shapes.
    """
    return name.rsplit(".", 1)[-1]


def implicit_error_return(name: str) -> str | None:
    """The bare exception name a method called `name` carries as its error
    return when it declares none: the iterator step (`__next__`) signals
    exhaustion through `StopIteration`."""
    return "StopIteration" if name == "__next__" else None


def async_error_return_refusal(method: str, owner: str, error_return: str,
                               explicit: bool) -> str:
    """The refusal of an async method carrying an error return; `explicit`
    says its producer declared it, else it is `implicit_error_return`'s."""
    if explicit:
        return (f"async def + @error_return is not yet supported on "
                f"async method '{method}' of '{owner}'")
    # Not a "yet": a `for` never awaits __next__ (CPython loops over
    # coroutine objects), so an async one is no iterator step at all.
    return (f"async def {method} is not supported on '{owner}': a `for` "
            f"calls {method} without awaiting it; for async iteration "
            f"define __anext__ and use `async for`")


def qualify_exception_name(
    name: str, registry: 'TypeRegistry', current_module: str | None = None,
) -> str:
    """Qualify a bare exception name with its defining module.

    Returns 'module.Name' for cross-module error_return matching.
    Prefers the builtins module (the public namespace) over internal
    submodules that happen to be compiled first.

    `current_module` (when provided) is excluded from the registry-
    modules iteration -- a module never finds its *own* ModuleInfo
    entry in the workspace-shared dict during its own analyze. This
    preserves the legacy per-analyzer invariant under the shared
    `registry.modules` from Phase 1.

    Resolution order:

    1. Already-qualified names pass through unchanged.
    2. If the analyzer's local registry has a record entry for `name`
       with a known defining module, use that. This guarantees that
       sub-phase 3 (decl) and sub-phase 4 (body) agree on the
       qualified shape regardless of which peer modules have been
       registered into the shared dict in between -- exact-string
       `func.error_return == qualified_exc` comparisons in
       statements.py rely on both sides producing identical strings.
       For locally-defined exceptions, `RecordInfo.module` is set in
       sub-phase 2 (`register_records_and_protocols`) so it's stable
       by the time exception qualification runs.
    3. Fall back to the public builtins module when applicable.
    4. Finally, scan the workspace-shared modules dict (excluding self).
    """
    if '.' in name:
        return name
    # Local-record fast path: when the analyzer's per-module registry has
    # a record entry for `name`, that record carries the *defining*
    # module via `RecordInfo.module` (set in sub-phase 2). Returning
    # this directly:
    #   1. Stabilizes the qname across decl/body sub-phases regardless
    #      of which peer modules' decl passes have populated the
    #      workspace-shared `registry.modules` dict in between.
    #   2. Honors the design's "defining qname" rendering policy: a
    #      package init that re-exports `JsonError` from
    #      `tplib.json.parser` resolves to the parser-defining qname,
    #      not the surface re-export. Codegen then matches the
    #      current module and emits the bare local name.
    local_record = registry.get_record(name)
    if local_record is not None and local_record.module:
        return f"{local_record.module}.{name}"
    # Prefer builtins -- it's the public namespace for built-in exceptions.
    # Without this, iteration order would find them in tpy._builtins._exceptions
    # (compiled first) instead of the public builtins module.
    builtins_mod = registry.get_module("builtins")
    if builtins_mod and name in builtins_mod.records:
        if local_record is None or local_record is builtins_mod.records[name]:
            return f"builtins.{name}"
        # User shadowed the builtin -- fall through to local resolution
    # Find the defining module. Skip modules whose record is shadowed
    # by a local definition.
    for mod_name, mod_info in registry.modules.items():
        if mod_name == current_module:
            continue
        if name in mod_info.records:
            if local_record is not None and local_record is not mod_info.records[name]:
                continue
            return f"{mod_name}.{name}"
    return name


def error_cpp(error: str | None, analyzer) -> str | None:
    """The C++ error type an `@error_return(error)` declaration wraps its
    result with (`error_return_to_cpp`); None for no declaration."""
    return (error_return_to_cpp(error, analyzer.ctx.module_name, analyzer.registry)
            if error else None)


def error_return_to_cpp(name: str, current_module: str | None,
                        registry: 'TypeRegistry') -> str:
    """Map a qualified exception name to its C++ type name, as any use of
    the class spells it (`exception_record_cpp`). An aliased import
    (`from X import error as MyErr`) finds its record under the alias."""
    bare = bare_name(name)
    record = registry.find_record(bare)
    if record is not None and (record.native_name or record.name != bare
                               or record.qualified_name() == name):
        return exception_record_cpp(record, current_module)
    if "." in name:
        module_path, short = name.rsplit(".", 1)
        if module_path == current_module:
            return short
        return qualified_cpp_name(module_path, short)
    return name


def exception_record_cpp(record: 'RecordInfo', current_module: str | None) -> str:
    """The C++ type of the class `record` where `current_module` names it (a
    catch, a raise, a static call): its `@native` name, else its name in the
    module that declares it -- a package may have no alias of an import --,
    else (declared here) its own name, nested classes `::`-joined. None for
    `current_module` always qualifies."""
    if record.native_name:
        return record.native_name
    declaring = record.defining_module or record.module
    if declaring in (None, current_module):
        return local_class_cpp(record.qualified_name(), record.name)
    return qualified_cpp_name(declaring, record.name)


def handler_exception_record(handler: 'TpyExceptHandler', registry: 'TypeRegistry',
                             current_module: str | None) -> 'RecordInfo | None':
    """The class an except clause catches: the one sema resolved it to
    (`resolved_type`), or for a clause the compiler synthesized after sema
    (an `async for`'s `StopAsyncIteration`) the class its name qualifies
    to."""
    if handler.resolved_type is not None:
        return registry.get_record_for_type(handler.resolved_type)
    return registry.find_record_by_qname(qualify_exception_name(
        handler.exception_type, registry, current_module))


# The tables a module's C++ names its types by (`RenderEnv`) are one value
# per module, built by codegen (`CodeGenerator.build_render_env`)
# and installed on the active `Compiler` only by `compilation_context.
# rendering`. Readers below use `get_current_compiler()` with an empty
# fallback so the type system stays usable from contexts without an active
# compiler (e.g. REPL display, isolated unit tests).


@dataclass(frozen=True)
class RenderEnv:
    """How one module's C++ spells the types it names: the qualified name of
    each imported, native or nested type (`native_cpp_names`, by short name
    and by qname), the alias a union renders by (`union_alias_names`, by its
    members), the wrapper struct of each recursive alias
    (`wrapper_cpp_by_key`, by (defining module, name)), the qualified
    spelling of each local type a shadowing member would hide
    (`local_qualified_cpp_names`, by qname) and the module and user modules
    a generic recursive alias qualifies against
    (`recursive_alias_render_scope`). A value: a module's lowering and its
    printing read the same one, whichever modules are handled between."""
    native_cpp_names: Mapping[str, str]
    union_alias_names: Mapping[tuple['TpyType', ...], str]
    wrapper_cpp_by_key: Mapping[tuple[str, str], str]
    local_qualified_cpp_names: Mapping[str, str]
    recursive_alias_render_scope: tuple[str, frozenset[str]] | None

    EMPTY: ClassVar['RenderEnv']

    def frozen(self) -> 'RenderEnv':
        """This env with its tables read-only."""
        return RenderEnv(MappingProxyType(dict(self.native_cpp_names)),
                         MappingProxyType(dict(self.union_alias_names)),
                         MappingProxyType(dict(self.wrapper_cpp_by_key)),
                         MappingProxyType(dict(self.local_qualified_cpp_names)),
                         self.recursive_alias_render_scope)

    def with_native_names(self, overlay: Mapping[str, str]) -> 'RenderEnv':
        """This env with `overlay`'s native names over its own."""
        if not overlay:
            return self
        return dc_replace(self, native_cpp_names=MappingProxyType(
            {**self.native_cpp_names, **overlay}))

    def with_union_aliases(
            self, entries: Iterable[tuple[tuple['TpyType', ...], str]]
    ) -> 'RenderEnv':
        """This env with each (members, alias) of `entries` over its own
        union aliases, in order."""
        names = dict(self.union_alias_names)
        for members, alias in entries:
            names[members] = alias
        return dc_replace(self, union_alias_names=MappingProxyType(names))


@dataclass(frozen=True)
class ModuleRenderEnvs:
    """A module's two render envs: `decl`, what its declarations print
    under, and `body`, which adds its own plain union aliases (spelled by
    name once the header has declared their `using`)."""
    decl: RenderEnv
    body: RenderEnv


RenderEnv.EMPTY = RenderEnv(MappingProxyType({}), MappingProxyType({}),
                            MappingProxyType({}), MappingProxyType({}), None)


def active_render_env() -> RenderEnv:
    """The render env installed on the active compiler, or the empty one."""
    compiler = get_current_compiler()
    if compiler is None:
        return RenderEnv.EMPTY
    return compiler.render_env


def _native_cpp_names_view() -> Mapping[str, str]:
    """The active module's native C++ names; empty outside a codegen pass,
    so `NominalType.to_cpp()` there renders the bare `self.name`."""
    return active_render_env().native_cpp_names


def _local_qualified_cpp_names_view() -> Mapping[str, str]:
    """The active module's local-type qualified spellings (qname ->
    `::tpyapp::mod::Name`), consulted only under
    `_qualify_shadowed_nominals`."""
    return active_render_env().local_qualified_cpp_names


def shadowed_local_cpp_name(module_qname: 'str | None') -> 'str | None':
    """Qualified C++ spelling for a local record/enum while shadow-qualification
    is active, else None. For codegen sites that render a callee from a bare
    name rather than through `NominalType.to_cpp()` (e.g. a local ctor call)."""
    if not _qualify_shadowed_nominals or module_qname is None:
        return None
    return _local_qualified_cpp_names_view().get(module_qname)


def is_bound_spelling(name: str) -> bool:
    """Whether `name` is the display spelling of a callee dispatched on the
    binding it carries (`parse.nodes.bound_callee`): no scope binds it."""
    return name.startswith("<")


def local_class_cpp(qname: str | None, name: str) -> str:
    """The C++ spelling of a class, enum or exception declared in the module
    being emitted: fully qualified inside a record whose member shadows it
    (a method body names the module's class, as CPython does), else its own
    name, nested classes `::`-joined."""
    return (shadowed_local_cpp_name(qname)
            or "::".join(escape_cpp_name(part) for part in name.split(".")))


def ensure_qualified(name: str) -> str:
    """Ensure a global C++ name is fully qualified (prefixed with ::).

    Names already starting with :: are returned as-is.
    Single-name and namespaced names both get :: prepended (e.g.
    "BuildOpts" -> "::BuildOpts", "tpy::Foo" -> "::tpy::Foo"). Forcing the
    leading :: avoids ambiguity when generated code is emitted inside
    `namespace tpyapp::<module>` and a same-named symbol could exist there.
    """
    if name.startswith("::"):
        return name
    return f"::{name}"


def recursive_alias_cpp_name(qname: str) -> str | None:
    """The C++ name of the generic recursive alias `qname` (`module.name`)
    in the module being generated (`RenderEnv.recursive_alias_render_scope`):
    another user module's alias qualified from its qname, None for the
    module's own (rendered by its spelling) or outside a codegen pass."""
    scope = active_render_env().recursive_alias_render_scope
    if scope is None or "." not in qname:
        return None
    own, user_modules = scope
    module, name = qname.rsplit(".", 1)
    if module == own or module not in user_modules:
        return None
    return qualified_cpp_name(module, name)


def _wrapper_cpp_by_key_view() -> Mapping[tuple[str, str], str]:
    """The active module's C++ name of each non-generic recursive alias's
    wrapper, keyed by (defining module, name)."""
    return active_render_env().wrapper_cpp_by_key


def union_storage_cpp(ptr_u: 'UnionType') -> str:
    """The value-variant STORAGE spelling for a ptr-variant union slot
    (`__slot_N`): the expanded union, fully qualified. An alias name could
    belong to a module the slot's translation unit never includes, or be
    shadowed there by a local of the same name."""
    with qualify_shadowed_nominals(scalars=True):
        return ptr_u.to_cpp()


# Builtins that are always ReturnException. Pre-seeded into each
# Compiler.return_exception_names because _funcs.py (which uses
# @error_return(StopIteration)) may be compiled before _exceptions.py
# registers StopIteration as ReturnException.
# Stored as bare names -- is_return_exception strips module prefixes.
BUILTIN_RETURN_EXCEPTIONS: frozenset[str] = frozenset({"StopIteration"})


def register_return_exception(name: str) -> None:
    """Register an exception type as ReturnException (return-only, used with @error_return)."""
    require_current_compiler().return_exception_names.add(name)


def error_return_matches(a: str | None, b: str | None) -> bool:
    """Check if two error_return type names refer to the same exception type.

    Both arguments are `qualify_exception_name` outputs, i.e. canonicalized
    to the *defining*-module qname, so a re-exported type resolves to the same
    qname through every import path and the full-string compare still matches
    it. Comparing bare names instead would conflate two genuinely distinct
    exceptions that share a short name across modules (each module's own
    `AppError`, `re.error`, ...).
    """
    if a is None or b is None:
        return a is b
    return a == b


def is_return_exception(name: str) -> bool:
    """Check if an exception type name is registered as ReturnException.

    Accepts both bare ('JsonError') and module-qualified ('tplib.json.JsonError')
    names -- extracts the bare name for matching since a ReturnException type
    is ReturnException regardless of which module references it.
    """
    compiler = get_current_compiler()
    bare = bare_name(name)
    if compiler is None:
        return bare in BUILTIN_RETURN_EXCEPTIONS
    return bare in compiler.return_exception_names


def is_exception_type(name: str, registry: 'TypeRegistry') -> bool:
    """Check if a record type inherits from Exception or BaseException.

    Accepts both bare ('ValueError') and module-qualified ('re.error') names.
    Dotted names route through find_record_by_qname so a same-bare-named local
    class doesn't shadow the qualified target. A caller holding the class
    asks `is_exception_record`.
    """
    if "." in name:
        child = registry.find_record_by_qname(name)
    else:
        child = registry.find_record(name)
    return child is not None and is_exception_record(child, registry)


def is_exception_record(child: 'RecordInfo', registry: 'TypeRegistry') -> bool:
    """Whether the class `child` inherits from Exception or BaseException."""
    from tpyc import qnames
    for qname in (qnames.EXCEPTION, qnames.BASE_EXCEPTION):
        base = registry.find_record_by_qname(qname)
        if base is not None and (child is base or registry.is_subclass_of_record(child, base)):
            return True
    return False


def register_protocol_module(protocol_name: str, module_name: str) -> None:
    """Register the module that identifies a protocol (`ProtocolInfo.module`),
    for qualified_name() lookups.

    Builtins are registered first and never overwritten by user protocols.
    """
    proto_modules = require_current_compiler().protocol_modules
    if protocol_name not in proto_modules:
        proto_modules[protocol_name] = module_name


def get_protocol_qname(protocol_name: str) -> str | None:
    """Get the qualified name for a protocol from the global registry."""
    compiler = get_current_compiler()
    if compiler is None:
        return None
    mod = compiler.protocol_modules.get(protocol_name)
    if mod:
        return f"{mod}.{protocol_name}"
    return None


def impl_proto_matches_name(impl_proto: 'NominalType', protocol_name: str,
                            target_qname: str | None = None) -> bool:
    """Check if an implemented protocol matches a target by qualified name.

    Uses qualified_name() on impl_proto and `Compiler.protocol_modules`
    to avoid false matches with user protocols that shadow builtin names.
    Falls back to short name if qualified names aren't available.

    Args:
        target_qname: Pre-computed qualified name for the target protocol.
            If None, computed from protocol_name via `Compiler.protocol_modules`.
    """
    impl_qname = impl_proto.qualified_name()
    if impl_qname:
        if target_qname is None:
            target_qname = get_protocol_qname(protocol_name)
        if target_qname:
            return impl_qname == target_qname
    return impl_proto.name == protocol_name


def clear_all_compilation_state() -> None:
    """Full reset for a new compilation (called once per tpyc invocation)."""
    from tpyc.type_def_registry import clear_dynamic_type_defs
    _evaluating_send.clear()
    _evaluating_sync.clear()
    _evaluating_movable.clear()
    _evaluating_drop.clear()
    _evaluating_loan.clear()
    _evaluating_alias_value.clear()
    clear_dynamic_type_defs()


class ValueForm(Enum):
    """A type's C++ value category -- the storage/borrow form it lowers to.

    A general per-type property (not tuple-specific): the same categories drive
    standalone variable/param/return lowering and tuple-element lowering. The
    C++ *consequence* is context-dependent (a standalone `BORROW_REF` is a `T&`
    reference; a tuple-member `BORROW_REF` must be a pointer because a reference
    can't be a `std::tuple` member), but the category is the same.

    PTR_OPTIONAL (nullable pointer) and BORROW_REF (non-null borrow) stay
    distinct even though both can spell `T*`: they differ in nullability and
    access semantics, so collapsing them would risk wrong null / subscript /
    comparison handling.
    """
    VALUE = "value"            # value type: copied, rendered `T` everywhere.
    OWN = "own"                # Own[T]: moved by value.
    TYPE_PARAM = "type_param"  # generic `T`: val_or_ref proxies.
    PTR_OPTIONAL = "ptr_opt"   # pointer-repr Optional[non-value] (or forced
                               #   pointer-repr): storage `std::optional<T>`,
                               #   borrow `T*` (nullable).
    BORROW_REF = "borrow_ref"  # plain non-value (record/list/dict/set/recursive-
                               #   union wrapper): storage `T`, borrow `T&`.


class ReturnPassing(Enum):
    """How a type is returned in the generated C++ -- the convention
    `to_cpp_return` / `to_cpp_return_const` spell, as a fact a consumer can
    read without parsing the spelling (`ParamPassing`'s sibling)."""
    VALUE = "value"          # by value in the type's storage form (`to_cpp`)
    REFERENCE = "reference"  # `T&` / `const T&`
    POINTER = "pointer"      # a borrow pointer (`T*`, `Union<A*, B*>`)
    ELEMENTS = "elements"    # a `std::tuple` (or an optional one) of each
                             #   inner type's return form, a reference as a
                             #   pointer
    VIEW = "view"            # a distinct view (`std::string_view`)
    TRAIT = "trait"          # a template-dependent form (`val_or_ref_t<T>`)


def _guard_trait_queries(cls: type) -> None:
    """Test mode: the trait queries `cls` defines itself run the trait-query
    guard first (`facts.check_trait_query`)."""
    for name, what in (("is_send", "Send"), ("is_sync", "Sync")):
        method = vars(cls).get(name)
        if method is not None:
            setattr(cls, name, _trait_query_guarded(method, what))


def _trait_query_guarded(method: Callable[['TpyType'], bool], what: str
                         ) -> Callable[['TpyType'], bool]:
    def guarded(self: 'TpyType') -> bool:
        check_trait_query(what)
        return method(self)
    guarded.__name__ = method.__name__
    guarded.__qualname__ = method.__qualname__
    guarded.__doc__ = method.__doc__
    return guarded


@dataclass(frozen=True)
class TpyType:
    """Base class for all TurboPython types."""

    # Every TpyType carries a tuple of type arguments (possibly empty).
    # NominalType overrides with an instance field; primitives and most
    # structurals inherit the empty default. No annotation -- dataclass
    # subclasses would otherwise pick it up as an inherited field.
    type_args = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Every override of the trait queries is guarded, so an early reader
        # is caught whatever type it asks about.
        if FACT_CHECKS:
            _guard_trait_queries(cls)

    def value_form(self) -> 'ValueForm':
        """This type's C++ value category (see `ValueForm`). Base: value types
        are VALUE, every other (non-value) type is a borrowed reference."""
        return ValueForm.VALUE if self.is_value_type() else ValueForm.BORROW_REF

    def to_cpp(self) -> str:
        """Return the C++ representation of this type.

        If the type has a registered cpp_formatter in the TypeDef registry
        (primitives, containers), use it. Otherwise subclasses override.
        """
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        if td is not None and td.cpp_formatter is not None:
            return td.cpp_formatter(self.type_args)
        raise NotImplementedError

    def is_pointer(self) -> bool:
        """Return True if this is a pointer type."""
        return False

    def qualified_name(self) -> Optional[str]:
        """Return the fully qualified type name for module lookup, or None if not a module type."""
        return None

    def wrapper_info(self) -> Optional["RecursiveUnionInfo"]:
        """Return the wrapper-struct identity if this type is a recursive
        union alias body, else None. Overridden by `UnionType`. Defaulted
        here on the base so call sites can use it without a type guard
        (`typ.wrapper_info()` works for any TpyType)."""
        return None

    def needs_wrapper(self) -> bool:
        """True if this type's C++ form requires a wrapper struct
        (recursive union alias). Defaulted on the base; overridden by
        `UnionType`."""
        return False

    def _nominal_td(self) -> Optional["TypeDef"]:
        """Return TypeDef for NominalType instances only.

        Pending* types and LiteralType delegate `qualified_name()` to
        their resolved form but should not inherit behavior from the
        registry -- their class overrides (or base-class defaults) are
        the source of truth. Structural wrappers with registered
        TypeDefs (currently just `tpy.Ptr`) have their own method
        overrides, so falling through to defaults here is also correct.
        """
        from tpyc.type_def_registry import type_def_of
        if not isinstance(self, NominalType):
            return None
        return type_def_of(self)

    def is_value_type(self) -> bool:
        """Return True if this is a value type (copy semantics).

        Value types include primitive types like int32, BigInt, Bool, char, str.
        These types should be copied when accessed from containers.

        Object types (RecordType, etc.) return False and should
        use reference semantics when accessed from containers.
        """
        td = self._nominal_td()
        if td is not None:
            return td.is_value_type
        return False

    def copy_is_cheap(self) -> bool:
        """Whether a copy of this type is known to cost no more than its
        move: a value type whose copy allocates nothing, and every member
        it holds in place (a tuple's, an Optional's, a union's) likewise. An
        indirection copies its handle, never its referent. An open type
        parameter is never known cheap, whatever its bound: it may be
        instantiated at `str`."""
        if not self.is_value_type() or self.is_expensive_copy():
            return False
        if is_indirection_type(self):
            return True
        return all(t.copy_is_cheap() for t in self.inner_types())

    def is_trivially_destructible(self) -> bool:
        """Return True if the C++ type has a trivial destructor.

        Approximation: value types without heap storage. Correct for
        primitives, views, pointers, enums, tuples of trivial types.
        Conservative for non-value types (always returns False even if
        the C++ type is actually trivially destructible, e.g. Span).
        """
        return self.is_value_type() and not self.is_expensive_copy()

    def is_expensive_copy(self) -> bool:
        """Return True if copying this value type involves heap allocation."""
        td = self._nominal_td()
        if td is not None:
            return td.is_expensive_copy
        return False

    def subscript_borrows(self) -> bool:
        """Return True if a subscript result can borrow from this container's element
        storage (i.e. the result is a view into the container, not an owned copy).
        Source-mutation tracking at the call site ensures the borrow stays valid.
        User-defined types can opt in once borrow-source annotation (6.7) is implemented."""
        td = self._nominal_td()
        if td is not None:
            return td.subscript_borrows
        return False

    def is_send(self) -> bool:
        """Return True if this type is safe to transfer across threads.

        Default: value types are Send (copied, no aliasing). Override for
        pointer-like types (Ptr, Span) and containers (list, dict).
        """
        from tpyc.type_def_registry import resolve_send_sync
        td = self._nominal_td()
        if td is not None:
            resolved = resolve_send_sync(td.is_send, self.type_args)
            if resolved is not None:
                return resolved
        return self.is_value_type()

    def is_sync(self) -> bool:
        """Return True if this type is safe to share references across threads.

        Default: value types are Sync (no mutable shared state). Override for
        mutable containers (list, dict) and pointer types.
        """
        from tpyc.type_def_registry import resolve_send_sync
        td = self._nominal_td()
        if td is not None:
            resolved = resolve_send_sync(td.is_sync, self.type_args)
            if resolved is not None:
                return resolved
        return self.is_value_type()

    def is_movable(self) -> bool:
        """Return True if this type can be relocated (its C++ move ctor is
        available). Default True: almost everything moves -- primitives and
        views by memcpy, containers/Box/Rc by pointer-steal, records member-
        wise. Non-movable only for owner-managed inline storage of a non-
        trivially-relocatable element (UninitArrayStorage) and records that
        transitively own one without __move__ / are @nomove. Composite types
        (Own/Optional/tuple/union/readonly) override to delegate to members."""
        return True

    def drop_runs_user_code(self) -> bool:
        """Whether destroying a value of this type may run user code: a
        class's `__del__`, a generator's or coroutine's pending `finally`,
        or a destructor the compiler cannot see into. Such a value's
        destruction is observable (and may read storage it borrows), so a
        resumable frame orders it after what it borrows and a loop holding
        it as its source releases it on leaving. Conservative: a type that
        cannot be shown to run nothing answers True. Base: the value
        families own no user objects; any other type is unknown here."""
        return not self.is_value_type()

    def value_ops_run_user_code(self) -> bool:
        """Whether any builtin operation on a value of this type -- a copy, a
        comparison, a hash, formatting, destruction -- may run user code.
        The sibling of `drop_runs_user_code` for every operation at once: a
        class (its dunders), a protocol, a callable or a type parameter may,
        the scalar and string families and builtin containers of them run
        only runtime code. Conservative like its sibling: a type not shown
        to run nothing answers True. Base: a callable may; a wrapper or an
        aggregate (`Own`, `readonly`, a reference, `Optional`, a union, a
        tuple) is what it holds; a leaf runs nothing only when it is a
        value family; any other type is unknown here."""
        if isinstance(self, CallableType):
            return True
        inner = self.inner_types()
        if inner:
            return any(t.value_ops_run_user_code() for t in inner)
        return not self.is_value_type()

    def to_cpp_return(self) -> str:
        """Return the C++ representation for function return types.

        Value types return by value (T).
        Object types return by reference (T&) to avoid hidden copies.
        Use Own[T] when returning newly constructed objects by value.
        """
        if self.return_passing() is ReturnPassing.REFERENCE:
            return f"{self.to_cpp()}&"
        return self.to_cpp()

    def to_cpp_return_const(self) -> str:
        """Return the C++ representation for const method return types.

        Value types return by value (T).
        Object types return by const reference (const T&) since the method
        cannot return a mutable reference to a member of a const object.
        """
        if self.return_passing() is ReturnPassing.REFERENCE:
            return f"const {self.to_cpp()}&"
        return self.to_cpp()

    def return_passing(self) -> ReturnPassing:
        """The passing convention of this type's return form -- the fact
        `to_cpp_return` and `to_cpp_return_const` spell. Every class
        overriding the return render overrides this beside it."""
        if self.is_value_type():
            return ReturnPassing.VALUE
        return ReturnPassing.REFERENCE

    def to_cpp_param_type(self) -> str:
        """Return just the C++ parameter type (no variable name).

        Uses the TypeDef's param_cpp_formatter when registered (handles
        per-primitive overrides like str -> std::string_view). Otherwise
        defaults: value types = to_cpp(), non-value = to_cpp() + "&".
        """
        td = self._nominal_td()
        if td is not None and td.param_cpp_formatter is not None:
            return td.param_cpp_formatter(self.type_args)
        if self.is_value_type():
            return self.to_cpp()
        return f"{self.to_cpp()}&"

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        """The passing convention of this type's parameter form -- the fact
        `param_decl_cpp` spells, const at `signature_const`. Every class
        overriding the parameter render overrides this beside it."""
        td = self._nominal_td()
        if td is not None and td.param_passing is not None:
            return td.param_passing
        if self.is_value_type():
            return ParamPassing.VALUE
        return ParamPassing.CONST_REF if signature_const else ParamPassing.MUT_REF

    def held_by_value(self) -> tuple['TpyType', ...]:
        """The parts this type's storage form (`to_cpp`) holds BY VALUE --
        what a definition holding that form needs complete; `self` among them
        is this type's own C++ class. `types_held_by_value` follows the parts
        down. Base: a class holds itself and its type arguments, a borrowing
        view (`Span`, `StrView`, ...) none of what it views. A class whose
        storage form holds its inner types otherwise -- through a pointer, or
        without a C++ class of its own -- overrides this."""
        if _is_borrowing_view_type(self):
            return (self,)
        return (self,) + tuple(arg for arg in self.type_args
                               if isinstance(arg, TpyType))

    def param_decl_cpp(self, const: bool = False) -> str:
        """The C++ type a parameter of this type is declared with -- and a
        value built for the parameter (an open slot's None) is typed by.

        Mutable (`const` False): value types (primitives, views) `T`, object
        types (containers, records) `T&`; a type with a
        param_mut_cpp_formatter (bytearray) its registered mutable form
        (`::tpy::ByteArray&`) -- its param_cpp_formatter encodes the const
        form for non-mutating use. Const: value types by value `T`, object
        types by const reference `const T&`. Every class overriding the
        parameter render overrides this.
        """
        td = self._nominal_td()
        if not const:
            if td is not None and td.param_mut_cpp_formatter is not None:
                return td.param_mut_cpp_formatter(self.type_args)
            return self.to_cpp_param_type()
        if td is not None and td.param_cpp_formatter is not None:
            return td.param_cpp_formatter(self.type_args)
        if self.is_value_type():
            return self.to_cpp()
        return f"const {self.to_cpp()}&"

    def to_cpp_tag(self) -> str:
        """This type spelled as a C++ template or form-trait ARGUMENT
        (`f<T>`, `param_val_or_ref_t<T>`): an open type parameter keeps its
        owned tag there, where every object position (`to_cpp`) holds its
        storage form."""
        return self.to_cpp()

    def to_cpp_stored(self) -> str:
        """Return the C++ type for storage in containers that cannot hold
        references (std::expected, std::optional).

        Default: same as to_cpp(). Overridden by RefType to produce
        val_or_ref<T> which stores non-value types as pointers.
        """
        return self.to_cpp()

    def stored_form_differs(self) -> bool:
        """Whether `to_cpp_stored` spells this type otherwise than its plain
        form -- a `val_or_ref<...>` somewhere in it. Overridden beside each
        `to_cpp_stored` that can differ."""
        return False

    def is_ref_param(self) -> bool:
        """Return True if this type is passed by mutable reference as a parameter."""
        return not self.is_value_type()

    def param_needs_copy_for_reassign(self) -> bool:
        """Return True if reassigned params need a mutable local copy.

        Types passed as const ref (BigInt, str) cannot be reassigned in-place,
        so the codegen renames the param and emits a local mutable copy.
        """
        td = self._nominal_td()
        if td is not None:
            return td.param_needs_copy_for_reassign
        return False

    def get_element_type(self) -> Optional['TpyType']:
        """Return the element type for container types, or None for non-containers."""
        td = self._nominal_td()
        if td is not None and td.element_of is not None:
            return td.element_of(self.type_args)
        return None

    def needs_explicit_element_target(self) -> bool:
        """Return True if array literals need explicit element type targeting.

        Array and Span need explicit conversions in their initializer lists.
        Dynamic containers (list, etc.) handle implicit conversions.
        """
        td = self._nominal_td()
        if td is not None:
            return td.needs_explicit_element_target
        return False

    def inner_types(self) -> tuple['TpyType', ...]:
        """Return inner/wrapped types for traversal.

        Override in wrapper types (Own, Ptr, List, etc.) to expose inner types.
        """
        return ()

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        """Return copy of this type with new inner types.

        Override in wrapper types (Own, Ptr, List, etc.) to support reconstruction.
        """
        return self

    def map_inner_types(self, fn: Callable[['TpyType'], 'TpyType']) -> 'TpyType':
        """Apply fn to all inner/wrapped types and return new type."""
        inner = self.inner_types()
        if not inner:
            return self
        mapped = tuple(fn(t) for t in inner)
        # Identity check: NominalType has compare=False fields (_module_qname,
        # is_dynamic_protocol) that == would miss. Use `is` to be safe.
        if all(new is old for new, old in zip(mapped, inner)):
            return self
        return self.with_inner_types(mapped)


if FACT_CHECKS:
    _guard_trait_queries(TpyType)


@dataclass(frozen=True)
class VoidType(TpyType):
    """Void type (for functions returning nothing)."""

    def value_ops_run_user_code(self) -> bool:
        # Nothing to copy, compare or destroy.
        return False

    def to_cpp(self) -> str:
        return "void"

    def __str__(self) -> str:
        return "None"

    def qualified_name(self) -> Optional[str]:
        return "builtins.None"

    def to_cpp_return(self) -> str:
        return "void"

    def to_cpp_return_const(self) -> str:
        return "void"

    def return_passing(self) -> ReturnPassing:
        return ReturnPassing.VALUE


@dataclass(frozen=True)
class IntLiteralType(TpyType):
    """Unresolved integer literal - can coerce to int32 or BigInt.

    This type represents integer literals before they're resolved to a
    concrete type. It coerces to int32 or BigInt based on context:
    - int32 + IntLiteral -> int32
    - BigInt + IntLiteral -> BigInt
    - IntLiteral + IntLiteral -> configured default (int32 by default)

    value tracks the known literal value (including computed results from
    constant-folded binops like 2+3). None means the value is unknown.
    """
    value: int | None = None

    def to_cpp(self) -> str:
        # Should be resolved before codegen; fallback to literal value
        if self.value is None:
            return "0"
        return str(self.value)

    def __str__(self) -> str:
        if self.value is None:
            return "IntLiteral"
        return f"IntLiteral({self.value})"

    def is_value_type(self) -> bool:
        return True


@dataclass(frozen=True)
class PendingNumType(TpyType):
    """The numeric type of a value over literal-seeded function locals whose
    type is decided when their function body has been analyzed: the join of
    the settled types of the locals `cells` names (`tpyc/sema/pending_num.py`)
    and of `floor`, a concrete type or None. `is_float` says which family
    the locals are, the integers or the floats. Never reaches codegen."""
    cells: frozenset[int] = frozenset()
    floor: 'TpyType | None' = None
    is_float: bool = False

    def to_cpp(self) -> str:
        raise RuntimeError("PendingNumType should be settled before codegen")

    def __str__(self) -> str:
        return "float" if self.is_float else "int"

    def is_value_type(self) -> bool:
        return True


class LiteralTag(Enum):
    """Type-tag for a `Literal[...]` member. Disambiguates True from 1 and
    similar bool-vs-int collisions that compare equal in Python."""
    STR = "str"
    INT = "int"
    BOOL = "bool"
    # `None`: never a `Literal[...]` member, only the value a local bound
    # once to `None` holds (`FunctionTrackingState.constant_locals`).
    NONE = "none"


@dataclass(frozen=True)
class LiteralValue:
    """A typed literal value. Distinguishes True from 1 via tag."""
    tag: LiteralTag
    value: str | int | bool | None

    def __str__(self) -> str:
        if self.tag is LiteralTag.STR:
            return f'"{self.value}"'
        return str(self.value)


@dataclass(frozen=True)
class LiteralType(TpyType):
    """Literal[value1, value2, ...] -- unified annotation and enrichment type.

    Single-value instances (from enrichment at call sites) carry one value.
    Multi-value instances (from Literal["r", "w"] annotations) carry the set.

    Delegates all C++ codegen methods to base_type, so Literal["r", "w"]
    behaves identically to str for code generation.
    """
    base_type: TpyType
    values: tuple[LiteralValue, ...]
    # A str local's storage is decided after its body (view or owned); a
    # Literal-typed local carries that pending entry here, outside equality,
    # so its value set compares as the annotation's. It rides on the type,
    # the channel a `PendingStrType` local's var id uses, because THIR reads
    # a name's storage off the expression type and nothing maps a type back
    # to its binding (TODO.md "A name read's storage lives on the read or
    # its binding, not on its type").
    storage: Optional['PendingViewType'] = field(
        default=None, compare=False, hash=False, repr=False)

    def to_cpp(self) -> str:
        return self.base_type.to_cpp()

    def __str__(self) -> str:
        vals = ", ".join(str(v) for v in self.values)
        return f"Literal[{vals}]"

    def qualified_name(self) -> Optional[str]:
        return self.base_type.qualified_name()

    def is_value_type(self) -> bool:
        return self.base_type.is_value_type()

    def is_expensive_copy(self) -> bool:
        return self.base_type.is_expensive_copy()

    def to_cpp_param_type(self) -> str:
        return self.base_type.to_cpp_param_type()

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        return self.base_type.param_passing(signature_const)

    def param_decl_cpp(self, const: bool = False) -> str:
        return self.base_type.param_decl_cpp(const)

    def to_cpp_return(self) -> str:
        return self.base_type.to_cpp_return()

    def to_cpp_return_const(self) -> str:
        return self.base_type.to_cpp_return_const()

    def return_passing(self) -> ReturnPassing:
        return self.base_type.return_passing()

    def param_needs_copy_for_reassign(self) -> bool:
        return self.base_type.param_needs_copy_for_reassign()

    def get_element_type(self) -> Optional['TpyType']:
        # LiteralType is a value-set refinement, not a container -- iteration
        # isn't meaningful for it. Preserve the historical "None" answer
        # regardless of what base_type would say.
        return None

    def is_str_base(self) -> bool:
        """True when this Literal is over string values."""
        from .type_def_registry import is_str_type
        return is_str_type(self.base_type)

    def is_int_base(self) -> bool:
        """True when this Literal is over integer values.

        base_type is always a resolved concrete int type (fixed-width int or
        BigInt), never IntLiteralType -- so is_integer_type suffices.
        """
        return is_integer_type(self.base_type)

    def is_bool_base(self) -> bool:
        """True when this Literal is over bool values."""
        from .type_def_registry import is_bool_type
        return is_bool_type(self.base_type)

    def contains(self, tag: LiteralTag, value: str | int | bool) -> bool:
        """Check if a tagged value is in this Literal's value set."""
        return LiteralValue(tag, value) in self.values

    def admits(self, actual: TpyType) -> bool:
        """Whether a value of type `actual` is proven one of this set's: a
        `Literal` within it, or an int literal of one of its values. Any
        other type is a runtime value the set does not prove."""
        if isinstance(actual, LiteralType):
            return all(v in self.values for v in actual.values)
        return (isinstance(actual, IntLiteralType) and self.is_int_base()
                and actual.value is not None
                and self.contains(LiteralTag.INT, actual.value))

    def narrowed(self, values: tuple[LiteralValue, ...]) -> 'LiteralType':
        """The same binding holding a subset of the values."""
        return dc_replace(self, values=values)


@dataclass(frozen=True)
class FloatLiteralType(TpyType):
    """Unresolved float literal - adapts to float32 or float64 based on context.

    Like IntLiteralType, this represents a float literal (2.0, 1.5) before context
    determines whether it's float64 or float32. Default is float64.

    - float32 * FloatLiteral -> float32 (literal adapts to context)
    - float * FloatLiteral -> float
    - FloatLiteral * FloatLiteral -> float (default)
    """
    value: float | None = None

    def to_cpp(self) -> str:
        # Should be resolved before codegen; fallback to literal value
        if self.value is None:
            return "0.0"
        return repr(self.value)

    def __str__(self) -> str:
        return "float"

    def is_value_type(self) -> bool:
        return True


@dataclass(frozen=True, eq=False)
class TypeParamRef(TpyType):
    """Unresolved type parameter reference (e.g., T in class Stack[T]).

    Used during parsing and semantic analysis of generic class definitions.
    When the generic class is instantiated with concrete types, TypeParamRef
    is substituted with the actual type.

    For TYPE kind (default):
    - C++ Code Generation Semantics (using ::tpy::is_value_type trait):
      - Parameters: Use `::tpy::param_val_or_ref_t<T>` which resolves to:
        - `const T&` for value types (immutable, compiler optimizes small types)
        - `T&` for object types (allows mutation per Python semantics)
      - Returns: Use `::tpy::val_or_ref_t<T>` which resolves to:
        - `T` for value types (return by value)
        - `T&` for object types (mutable reference, Python semantics)
      - Const returns: Use `::tpy::val_or_cref_t<T>` which resolves to:
        - `T` for value types
        - `const T&` for object types

    For INT kind:
    - Represents a compile-time integer constant (e.g., N in Matrix[T, N: int])
    - Maps to std::size_t in C++
    - Can be used as values in expressions (e.g., int32(N))

    Bounded type parameters (e.g., T: Comparable) store the bound protocol.
    """
    name: str
    # Codegen concern only: excluded from eq/hash so TypeParamRef("T") with and
    # without bound are considered the same type for type-checking purposes.
    bound: Optional['NominalType'] = field(default=None, compare=False, hash=False)
    kind: TypeParamKind = TypeParamKind.TYPE

    def __eq__(self, other: object) -> bool:
        # The storage form `Unowned(T)` (`UnownedParam`) is `T` to every
        # type question; only its render and its substitution differ.
        if not isinstance(other, TypeParamRef):
            return NotImplemented
        return self.name == other.name and self.kind == other.kind

    def __hash__(self) -> int:
        return hash((self.name, self.kind))

    @property
    def cpp_name(self) -> str:
        return type_param_cpp_name(self.name)

    def to_cpp(self) -> str:
        # Every object position -- a local, a slot, an element, a member of
        # an Optional / union / tuple, a pointee -- holds the storage form,
        # a complete type at `T = Own[X]` where the tag is not.
        if self.kind is TypeParamKind.INT:
            return self.cpp_name
        return f"::tpy::storage_t<{self.cpp_name}>"

    def to_cpp_tag(self) -> str:
        return self.cpp_name

    def substituted(self, replacement: 'TpyType') -> 'TpyType':
        """This parameter replaced by its binding `replacement`."""
        return replacement

    def __str__(self) -> str:
        return self.name

    def is_value_type(self) -> bool:
        if self.kind == TypeParamKind.INT:
            # INT type params are std::size_t values
            return True
        if is_value_type_bound(self.bound):
            return True
        # Unknown at definition time - the trait decides at C++ instantiation
        return False

    def param_needs_copy_for_reassign(self) -> bool:
        # A value-bounded `T` parameter is held in its parameter form (a
        # const reference, or a view at `str`): rebinding it needs the
        # mutable owned local its concrete value twin gets.
        return self.kind is TypeParamKind.TYPE and self.is_value_type()

    def drop_runs_user_code(self) -> bool:
        # Any instantiation, a value-bounded one included, may carry a class
        # with `__del__`; only an INT param is a plain number.
        return self.kind != TypeParamKind.INT

    def copy_is_cheap(self) -> bool:
        return self.kind == TypeParamKind.INT

    def value_ops_run_user_code(self) -> bool:
        return self.kind != TypeParamKind.INT

    def value_form(self) -> 'ValueForm':
        # A value-bounded / INT type param is a value; otherwise the generic
        # proxy category (val_or_ref_t<T>), neither a plain value nor a ref.
        return ValueForm.VALUE if self.is_value_type() else ValueForm.TYPE_PARAM

    def to_cpp_param_type(self) -> str:
        if self.kind == TypeParamKind.INT:
            return "std::size_t"
        return f"::tpy::param_val_or_ref_t<{self.to_cpp_tag()}>"

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        return ParamPassing.VALUE if self.kind == TypeParamKind.INT else ParamPassing.TRAIT

    def param_decl_cpp(self, const: bool = False) -> str:
        if self.kind == TypeParamKind.INT:
            # INT params are passed by value (they're std::size_t)
            return "std::size_t"
        if not const:
            # The trait answers the instantiation's own parameter form: the
            # value, a view or a const reference at a value type, `T&`
            # otherwise.
            return f"::tpy::param_val_or_ref_t<{self.to_cpp_tag()}>"
        # Not `const T&`: at a type whose parameter form is a distinct view
        # (`str`, `bytes`) that slot cannot bind the caller's read, and inside a
        # generic body there is nothing to materialize because `T` is not fixed.
        # `param_val_or_cref_t` const-qualifies a mutable reference and passes
        # every other form through, so a reference instantiation keeps
        # `const T&`.
        return f"::tpy::param_val_or_cref_t<{self.to_cpp_tag()}>"

    def to_cpp_return(self) -> str:
        if self.kind == TypeParamKind.INT:
            return "std::size_t"
        if self.return_passing() is ReturnPassing.VALUE:
            # The trait's value arm, spelled out: a value-bounded T returns
            # its storage form (`std::string` at `T = Own[str]`).
            return self.to_cpp()
        # Use trait-based return type: T for value types, T& for object types
        return f"::tpy::val_or_ref_t<{self.to_cpp_tag()}>"

    def to_cpp_return_const(self) -> str:
        if self.kind == TypeParamKind.INT:
            return "std::size_t"
        if self.return_passing() is ReturnPassing.VALUE:
            return self.to_cpp()
        # Use trait-based return type: T for value types, const T& for object types
        return f"::tpy::val_or_cref_t<{self.to_cpp_tag()}>"

    def return_passing(self) -> ReturnPassing:
        if self.kind == TypeParamKind.INT or self.is_value_type():
            return ReturnPassing.VALUE
        return ReturnPassing.TRAIT


@dataclass(frozen=True)
class TypeHole(TpyType):
    """A type the source leaves to the value: `_` in an annotation, or the
    argument a bare `Final` / `ClassVar` stands for. Every hole is filled
    from its declaration's value (`TypeOps.fill_type_holes`) before
    anything reads that declaration's type, so a hole reaching a C++ or
    trait question is a compiler defect, raised rather than answered.
    `hole_id` tells two source `_`s apart."""
    hole_id: int
    kind: TypeParamKind = TypeParamKind.TYPE

    def _unfilled(self) -> NoReturn:
        raise RuntimeError("internal: type hole '_' read before it was filled")

    def __str__(self) -> str:
        return "_"

    def to_cpp(self) -> str:
        self._unfilled()

    def is_value_type(self) -> bool:
        self._unfilled()

    def value_form(self) -> 'ValueForm':
        self._unfilled()

    def is_send(self) -> bool:
        self._unfilled()

    def is_sync(self) -> bool:
        self._unfilled()


def contains_hole(t: 'TpyType | int') -> bool:
    """Whether `t` is, or holds at any depth, a `TypeHole`; walked as
    `contains_type_param` walks, so an INT-kind hole in `Array[T, _]`
    counts."""
    if isinstance(t, TypeHole):
        return True
    if not isinstance(t, TpyType):
        return False
    if isinstance(t, NominalType) and t.type_args:
        return any(contains_hole(a) for a in t.type_args)
    return any(contains_hole(inner) for inner in t.inner_types())


def hole_needs_value_message(position: str) -> str:
    """The refusal of a `_` at `position` (with its article: "a
    parameter"), a type no value comes with to deduce it from."""
    return (f"'_' needs a value to deduce its type from, and {position} "
            f"has none; write the type")


def undeduced_hole_message(annotation: 'TpyType | str', value: str,
                           example: TpyType) -> str:
    """The refusal of a declaration whose value leaves a hole of its
    `annotation` open (`[]`, `None`); `value` is the value as written and
    `example` the annotation with a type in each hole."""
    return (f"cannot deduce '_' in '{annotation}' from '{value}'; write the "
            f"type (e.g. '{example}')")


def hole_param(hole: 'TypeHole') -> 'TypeParamRef':
    """The type parameter hole `hole` stands for where it is solved as one
    (`TypeOps.fill_type_holes`) or left open (a lambda's result)."""
    return TypeParamRef(f"_#{hole.hole_id}", kind=hole.kind)


def replace_holes(t: 'TpyType', fn: Callable[['TypeHole'], 'TpyType']
                  ) -> 'TpyType':
    """`t` with each hole replaced by `fn(hole)`, an INT-kind one in a
    nominal type's arguments included."""
    if isinstance(t, TypeHole):
        return fn(t)
    if type(t) is NominalType and t.type_args:
        args = tuple(replace_holes(a, fn) if isinstance(a, TpyType) else a
                     for a in t.type_args)
        if all(a is b for a, b in zip(args, t.type_args)):
            return t
        return NominalType(t.name, args, t.is_protocol, t._module_qname,
                           t.is_dynamic_protocol)
    return t.map_inner_types(lambda inner: replace_holes(inner, fn))


@dataclass(frozen=True, eq=False)
class UnownedParam(TypeParamRef):
    """`Unowned(T)`: the storage form of an open type parameter `T` -- `T`
    with a top-level `Own` removed (C++ `::tpy::storage_t<T>`). A call in a
    generic body whose binding to the body's `T` came only from positions
    that agree with `X` and `Own[X]` alike gets it as its type argument, so
    at `T = Own[P]` the nested call is instantiated at `P`, as the
    hand-written twin infers. Equal to `T` for every type question; built
    only through `unowned`, which collapses once `T` is substituted."""

    def to_cpp_tag(self) -> str:
        # As a type argument: `X` at `own_arg<X>`, but `const C` (`T :=
        # readonly[C]`) stays const, where storage (`to_cpp`) owns a `C`.
        return f"::tpy::unowned_t<{self.cpp_name}>"

    def substituted(self, replacement: 'TpyType') -> 'TpyType':
        return unowned(replacement)

    def param_decl_cpp(self, const: bool = False) -> str:
        if not const:
            return super().param_decl_cpp(const)
        return f"::tpy::param_val_or_cref_t<{self.to_cpp()}>"


def stored_element(t: 'TpyType | int') -> 'TpyType | int':
    """An element position's type: `Own` on an element of a container that
    owns its elements is redundant (`list[Own[P]]` is `list[P]`)."""
    return t.wrapped if isinstance(t, OwnType) else t


def unowned(t: 'TpyType') -> 'TpyType':
    """`Unowned(t)`: `t` with a top-level `Own` removed; an open type
    parameter stays open as its storage form (`UnownedParam`)."""
    if isinstance(t, OwnType):
        return t.wrapped
    if type(t) is TypeParamRef and t.kind is TypeParamKind.TYPE:
        return UnownedParam(t.name, t.bound, t.kind)
    return t


class ArgPos(Enum):
    """Where a type argument is spelled (`type_arg_cpp`)."""
    # A function template's argument or a form trait's (`f<T>`,
    # `param_val_or_ref_t<T>`), and an argument of a class, recursive alias
    # or `@dynamic` protocol TPy emits: the twin's spelling, `const C` at
    # `T := readonly[C]` (`Hold[readonly[C]]` is `Hold<const C>`), `Own[X]`
    # keeping its tag.
    FUNCTION = "function"
    # A value constructed or held: the owned `C`.
    STORAGE = "storage"
    # A reference, pointer, view or expected payload: keeps the const.
    BORROW = "borrow"


def type_arg_cpp(arg: 'TpyType', pos: ArgPos,
                 render: 'Callable[[TpyType], str]') -> str:
    """THE C++ spelling of a type argument at position `pos`. An `Own[X]`
    function or class argument is the owned tag `::tpy::own_arg<X>` unless
    it is plain `X` (the tag over an open parameter peels a tag the
    parameter already carries, `Own[Own[P]]` is `Own[P]`); a held or
    borrowed one is `X`. An open `T` (`T := readonly[C]` is `const C`) and
    a `readonly[C]` take the form of the position."""
    if isinstance(arg, OwnType):
        if pos is ArgPos.FUNCTION and not arg.is_plain():
            inner = unwrap_readonly(arg.wrapped)
            if isinstance(inner, TypeParamRef):
                # The open parameter's storage form (`to_cpp`).
                return f"::tpy::own_arg<{inner.to_cpp()}>"
            return f"::tpy::own_arg<{render(arg.wrapped)}>"
        if pos is ArgPos.FUNCTION:
            return render(arg.wrapped)
        return type_arg_cpp(arg.wrapped, pos, render)
    if isinstance(arg, TypeParamRef):
        if arg.kind is not TypeParamKind.TYPE:
            return arg.to_cpp_tag()
        if pos is ArgPos.FUNCTION:
            return arg.to_cpp_tag()
        if pos is ArgPos.BORROW:
            return f"::tpy::unowned_t<{arg.cpp_name}>"
        return arg.to_cpp()
    if isinstance(arg, ReadonlyType) and (
            pos is ArgPos.BORROW or arg.stored_form_differs()):
        # A borrow keeps the const of a value type too (`span<const int>`).
        inner = unwrap_readonly(arg.wrapped)
        if pos is ArgPos.STORAGE:
            return type_arg_cpp(inner, pos, render)
        if isinstance(inner, TypeParamRef):
            if pos is ArgPos.FUNCTION:
                return f"::tpy::readonly_arg_t<{inner.to_cpp_tag()}>"
            return f"const {type_arg_cpp(inner, pos, render)}"
        return f"const {render(inner)}"
    return render(arg)


def deduced_borrow_arg(arg: 'TpyType') -> Optional[str]:
    """The borrow form a DEDUCED borrow of an `arg` element (`auto&&`,
    `auto&`, `auto*`, a `begin_elem_t` pointee) takes its const from
    (`borrow_like_cpp`), or None where the deduction already has it. The
    source holds the storage form, so only an open `T` or `Unowned(T)`
    (`C` stored, `const C` borrowed at `T := readonly[C]`) needs it."""
    inner = unwrap_own(unwrap_readonly(unwrap_send_sync(unwrap_own(arg))))
    if isinstance(inner, TypeParamRef) and inner.kind is TypeParamKind.TYPE:
        return type_arg_cpp(inner, ArgPos.BORROW, lambda t: t.to_cpp())
    return None


def borrow_like_cpp(borrow: str, deduced: str) -> str:
    """The deduced type `deduced` with the const of `borrow`
    (`deduced_borrow_arg`)."""
    return f"::tpy::borrow_like_t<{borrow}, {deduced}>"


def is_native_template(td: Optional["TypeDef"]) -> bool:
    """Whether the C++ template behind this TypeDef is hand-written native
    code (an `@native` stub) rather than a struct TPy emits."""
    return td is not None and td.record is not None and td.record.is_native


def holds_arg_storage_form(td: Optional["TypeDef"]) -> bool:
    """Whether this template's C++ instantiates an open `T` argument as its
    storage form `::tpy::storage_t<T>` (`template_args_cpp`): a
    hand-written native template, or one owning its elements."""
    return is_native_template(td) or (td is not None and td.owns_elements)


def native_storage_arg(td: Optional["TypeDef"]) -> bool:
    """Whether sema reads an open `T` argument of this template as its
    storage form (`Unowned(T)`, `P` at `Own[P]`), as its C++ holds it
    (`holds_arg_storage_form`) -- so `load() -> T` over an open `T` reads
    `Unowned(T)`, the hand-written twin's lent `P`
    (`build_type_substitution`). A template owning its elements keeps `T`:
    its elements' ownership is the `owns_elements` rule's."""
    return holds_arg_storage_form(td) and not td.owns_elements


def own_arg_is_identity(td: Optional["TypeDef"]) -> bool:
    """Whether an `Own[X]` type argument of this template is part of the
    instantiation's identity (`C[Own[P]]` is not `C[P]`): a generic class
    TPy emits itself. A native template's `Own` argument marks element
    ownership instead, and its open `T` argument is the storage form."""
    return (td is not None and td.record is not None
            and not td.record.is_native
            and td.record.builtin_type_key is None)


def forms_class_arg(td: Optional["TypeDef"]) -> bool:
    """Whether this template is a class or `@dynamic` protocol TPy emits,
    whose open `T` argument takes the CLASS form (`type_arg_cpp`)."""
    if own_arg_is_identity(td):
        return True
    return (td is not None and td.protocol is not None
            and td.protocol.is_dynamic)


def spells_readonly_arg_const(td: Optional["TypeDef"]) -> bool:
    """Whether this template spells a `readonly[T]` argument `const T`: only a
    declared borrowing view does. A borrow handle over readonly elements is a
    const handle (the runtime views specialize on it); a storage template owns
    its element, and C++ containers and allocators reject a const one."""
    from tpyc.type_def_registry import declares_borrowing_view
    return declares_borrowing_view(td)


# An INT type parameter is a C++ `std::size_t`: every argument fits 0..this.
INT_TYPE_ARG_MAX = 2**64 - 1


def int_type_arg_cpp(arg: int, owner: str, param: str) -> str:
    """An integer type argument's C++ spelling. Every integer type argument
    reaches C++ here, so the range is enforced here too: sema's located
    check covers the positions it walks, this one every position."""
    if not 0 <= arg <= INT_TYPE_ARG_MAX:
        raise CodeGenError(
            f"integer type argument {param} = {arg} of '{owner}' is out of "
            f"range (0 to {INT_TYPE_ARG_MAX})")
    # A literal past int64 has no signed C++ type; the parameter it
    # instantiates is a `std::size_t`.
    return f"{arg}ULL" if arg > 2**63 - 1 else str(arg)


def template_args_cpp(owner: str, td: Optional["TypeDef"], args: Sequence[object],
                      render: Callable[['TpyType'], str]) -> str:
    """The C++ template argument list of `owner[args]`; `td` is the
    template's TypeDef (its parameter names and readonly spelling)."""
    names = td.param_names if td is not None else ()
    return ", ".join(
        int_type_arg_cpp(arg, owner, names[i] if i < len(names) else f"#{i + 1}")
        if isinstance(arg, int) and not isinstance(arg, bool)
        else template_type_arg_cpp(
            arg, identity=own_arg_is_identity(td),
            class_arg=forms_class_arg(td),
            storage=holds_arg_storage_form(td),
            const_readonly=spells_readonly_arg_const(td), render=render)
        for i, arg in enumerate(args))


def template_type_arg_cpp(arg: object, *, identity: bool, storage: bool,
                          const_readonly: bool,
                          render: Callable[['TpyType'], str],
                          class_arg: bool = False) -> str:
    """One type argument of a template whose TypeDef facts are given: an
    open `T` or an `Own[X]` of a class TPy emits (`forms_class_arg`,
    `own_arg_is_identity`) its CLASS form, an open `T` of a template
    holding that (`holds_arg_storage_form`) its STORAGE form, or its BORROW
    form at a declared borrowing view (`spells_readonly_arg_const`); any
    other open `T` its FUNCTION form, a `readonly[X]` at a borrowing view
    its BORROW form."""
    if ((class_arg and isinstance(arg, (TypeParamRef, ReadonlyType)))
            or (identity and isinstance(arg, OwnType))):
        return type_arg_cpp(arg, ArgPos.FUNCTION, render)
    # `Send[T]` / `Sync[T]` hold `T`'s own C++: a marker, no form of its own.
    held = unwrap_send_sync(arg) if isinstance(arg, TpyType) else arg
    if storage and isinstance(held, TypeParamRef):
        return type_arg_cpp(
            held, ArgPos.BORROW if const_readonly else ArgPos.STORAGE, render)
    if not isinstance(arg, TpyType):
        return str(arg)
    if isinstance(arg, TypeParamRef):
        return type_arg_cpp(arg, ArgPos.FUNCTION, render)
    if const_readonly and isinstance(arg, ReadonlyType):
        return type_arg_cpp(arg, ArgPos.BORROW, render)
    return render(arg)


def varargs_elem_cpp(elem: 'TpyType', render: Callable[['TpyType'], str]) -> str:
    """The element argument of a `*args` pack's `varargs<...>`. The parameter
    and the call-site pack both spell it here: a const mismatch between the two
    is a C++ conversion error."""
    from tpyc.type_def_registry import get_type_def
    return template_type_arg_cpp(
        elem, identity=False, storage=False,
        const_readonly=spells_readonly_arg_const(get_type_def("tpy.varargs")),
        render=render)


@dataclass(frozen=True)
class NominalType(TpyType):
    """A named type: user-defined record/protocol, or module-defined generic.

    During parsing, is_protocol defaults to False (unknown).
    After registration in sema, is_protocol is set correctly.

    For generic types like Stack[T] or Sequence[T]:
    - type_args stores the concrete type arguments (e.g., (int32,) for Stack[int32])

    For generic records with integer type parameters like Matrix[T, N: int]:
    - type_args can contain both TpyType and int values (e.g., (int32, 8))

    For module-defined types (e.g. user-library generics):
    - _module_qname stores the qualified name
    - Behavior (methods, constructors) is looked up via the module system
    """
    name: str
    type_args: tuple['TpyType | int', ...] = ()
    is_protocol: bool = False
    # Nominal identity = qualified name + type args.  Included in
    # equality and hash so `pkg_a.Foo` vs `pkg_b.Foo` (or `Foo` bare
    # vs `mod.Foo`) never collapse via set/dict dedup.  Do NOT use
    # `==` to bridge a parser placeholder with its resolved
    # counterpart -- `same_class` / `same_base_type` (module-level
    # helpers below) answer that.
    _module_qname: str | None = field(default=None)
    is_dynamic_protocol: bool = field(default=False, compare=False, hash=False)

    @property
    def is_record(self) -> bool:
        """Return True if this is a record type (not a protocol)."""
        return not self.is_protocol

    @property
    def is_user_record(self) -> bool:
        """Return True if this is a user-defined record (not a builtin stub,
        not a protocol, not an unresolved parser placeholder).

        Consults the TypeDef registry (populated by sema's register_record for
        every user-declared class); placeholders with no `_module_qname` yield
        no registry entry and return False. The previous definition tested
        `not _module_qname` directly -- the Post-Phase-D invariant #1 anti-
        pattern of treating missing qname as a semantic shortcut.
        """
        if self.is_protocol:
            return False
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        return td is not None and td.record is not None and td.record.builtin_type_key is None

    def with_protocol_flag(self, is_protocol: bool) -> 'NominalType':
        """Return a copy with is_protocol set."""
        if self.is_protocol == is_protocol:
            return self
        return NominalType(self.name, self.type_args, is_protocol, self._module_qname,
                         self.is_dynamic_protocol)

    def _cpp_base_name(self) -> str:
        """C++ base name (no type args), preferring a qname-keyed mapping.

        `native_cpp_names` is also keyed by short name, which collides for
        two records sharing a short name imported from different modules;
        the canonical qname disambiguates them (codegen registers both keys).
        """
        # Shadow-qualification: while emitting a record whose member name
        # shadows a same-named local type, a local record/enum must render
        # fully-qualified so the member can't hijack the type reference.
        if _qualify_shadowed_nominals and self._module_qname is not None:
            shadowed = _local_qualified_cpp_names_view().get(self._module_qname)
            if shadowed is not None:
                return shadowed
        view = _native_cpp_names_view()
        if self._module_qname is not None:
            qualified = view.get(self._module_qname)
            if qualified is not None:
                return qualified
        registered = view.get(self.name)
        if registered is not None:
            return registered
        # native_cpp_names skips factory-backed builtins and is filled only at
        # codegen, and a dict view is rendered outside codegen too: read its stub.
        td = self._nominal_td()
        if is_native_template(td) and td.record.native_name:
            return td.record.native_name
        return self.name

    def to_cpp_base_name(self) -> str:
        """Return the C++ name without type arguments."""
        return self._cpp_base_name()

    def held_by_value(self) -> tuple['TpyType', ...]:
        # A structural protocol is a template parameter constrained by its
        # concept, which must be complete wherever the signature is spelled.
        if self.is_protocol and not self.is_dynamic_protocol:
            return (self,)
        # A generic class TPy emits holds what its fields and bases hold under
        # the arguments: `Handle[T]` storing a `Ptr[T]` holds no `T`.
        if self.is_emitted_generic_class():
            from tpyc.type_def_registry import type_def_of
            return (self,) + tuple(_fields_and_parents_under_args(
                type_def_of(self).record, self.type_args))
        return super().held_by_value()

    def is_emitted_generic_class(self) -> bool:
        """An instantiation of a generic class TPy emits itself (a user or
        tplib class with type arguments, not a `@native` one): its C++
        declarations are generated, so they may ask about the arguments."""
        if not self.type_args or self.is_protocol:
            return False
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        if td is not None and td.record is not None:
            return own_arg_is_identity(td)
        # Declared in a module whose records are being registered: its
        # TypeDef comes with its registration.
        compiler = get_current_compiler()
        return self.qualified_name() in getattr(
            compiler, "declared_generic_classes", ())

    def to_cpp(self) -> str:
        if self.is_protocol and not self.is_dynamic_protocol:
            # Structural protocol: template parameter placeholder
            return "T"
        # Per-qname cpp formatter (registry overrides the default {name}<{args}>
        # rendering for builtins whose C++ spelling is more than the stub's
        # `@native` name plus its arguments).
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        if td is not None and td.cpp_formatter is not None:
            return td.cpp_formatter(self.type_args)
        # Check for native C++ name mapping. `RenderEnv.native_cpp_names`
        # is populated during codegen setup -- includes @native records,
        # imported records, AND @builtin_type-with-body records
        # (registered via the `record_info.builtin_type_key` loop in
        # codegen_cpp/generator.py).
        cpp_name = self._cpp_base_name()
        if self.type_args:
            args = template_args_cpp(self.name, td, self.type_args,
                                     lambda a: a.to_cpp())
            return f"{cpp_name}<{args}>"
        return cpp_name

    def __str__(self) -> str:
        name = self.name
        # Builtins (`list`, `dict`, ...) never collide cross-module, so only
        # qualify user classes -- qualifying `list` to `builtins.list` is noise.
        if _qualify_nominals_in_str and (self.is_user_record
                                         or _enum_info_of(self) is not None):
            qname = self.qualified_name()
            if qname and qname != f"{_qualify_local_module}.{self.name}":
                name = qname
        if self.type_args:
            args = ", ".join(
                str(t) if isinstance(t, TpyType) else str(t)
                for t in self.type_args
            )
            return f"{name}[{args}]"
        return name

    def qualified_name(self) -> Optional[str]:
        if self._module_qname:
            return self._module_qname
        if self.is_protocol:
            compiler = get_current_compiler()
            if compiler is not None:
                mod = compiler.protocol_modules.get(self.name)
                if mod:
                    return f"{mod}.{self.name}"
        return None

    def is_value_type(self) -> bool:
        # Builtin qnames whose TypeDef declares value-ness (Span, dict views,
        # iterator adapters, primitives, ...) answer directly.
        # Record-category TypeDefs fall through to the RecordInfo.is_value_type
        # flag, which sema sets when the record implements the ValueType
        # marker protocol.
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        if td is not None:
            if td.is_value_type:
                return True
            if td.record is not None and td.record.is_value_type:
                return True
        return False

    def is_send(self) -> bool:
        # TypeDef override (builtin qname behavior) takes precedence over
        # record-level registration -- e.g. list's native stub has no
        # disqualifying fields and would be registered as Send, but the
        # TypeDef says list[T] is Send only when T is.
        from tpyc.type_def_registry import type_def_of, resolve_send_sync
        td = type_def_of(self)
        if td is None:
            note_fallback_read(self, "send")
            return self.is_value_type()
        resolved = resolve_send_sync(td.is_send, self.type_args)
        if resolved is not None:
            return resolved
        rec = td.record
        if rec is None:
            return self.is_value_type()
        if rec.send_override is not None:
            return rec.send_override
        if (rec.send_override_when is not None
                and _conditional_override_holds(rec.send_override_when, self.type_args)):
            return True
        if not rec.type_params:
            return rec.is_send
        # Generic record: re-walk under use-site type_args. The cycle
        # guard returns True on re-entry (greatest fixed point) so
        # self-referential generics like `Tree[T]: children: list[Tree[T]]`
        # terminate.
        if self in _evaluating_send:
            return True
        _evaluating_send.add(self)
        try:
            for sub in _fields_and_parents_under_args(rec, self.type_args):
                if not (sub.is_send() or contains_type_kind_param(sub)):
                    return False
            return True
        finally:
            _evaluating_send.discard(self)

    def is_sync(self) -> bool:
        from tpyc.type_def_registry import type_def_of, resolve_send_sync
        td = type_def_of(self)
        if td is None:
            note_fallback_read(self, "sync")
            return self.is_value_type()
        resolved = resolve_send_sync(td.is_sync, self.type_args)
        if resolved is not None:
            return resolved
        rec = td.record
        if rec is None:
            return self.is_value_type()
        if rec.sync_override is not None:
            return rec.sync_override
        if (rec.sync_override_when is not None
                and _conditional_override_holds(rec.sync_override_when, self.type_args)):
            return True
        if not rec.type_params:
            return rec.is_sync
        if self in _evaluating_sync:
            return True
        _evaluating_sync.add(self)
        try:
            for sub in _fields_and_parents_under_args(rec, self.type_args):
                if not (sub.is_sync() or contains_type_kind_param(sub)):
                    return False
            return True
        finally:
            _evaluating_sync.discard(self)

    def is_movable(self) -> bool:
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        rec = td.record if td is not None else None
        if rec is None:
            return True
        # @nomove (explicit) wins; __move__ supplies a relocating move so the
        # owner is movable regardless of its members (mirrors the __copy__
        # escape from nocopy propagation).
        if rec.move_override is not None:
            return rec.move_override
        if rec.has_move:
            return True
        if not rec.type_params:
            return rec.is_movable
        # Generic record: re-walk under use-site type_args. Cycle guard
        # returns True on re-entry (movable unless proven otherwise).
        if self in _evaluating_movable:
            return True
        _evaluating_movable.add(self)
        try:
            for sub in _fields_and_parents_under_args(rec, self.type_args):
                if not (sub.is_movable() or contains_type_kind_param(sub)):
                    return False
            return True
        finally:
            _evaluating_movable.discard(self)

    def value_ops_run_user_code(self) -> bool:
        from tpyc.type_def_registry import (
            RUNTIME_CONTAINER_CATEGORIES, RUNTIME_VALUE_CATEGORIES,
            type_def_of)
        td = type_def_of(self)
        # A class's own dunders, a protocol's implementer, a frame's cleanup,
        # an unknown builtin: user code, or not shown otherwise. The scalar
        # families are judged by category: their TypeDef carries a stub
        # record for their methods, not a user class.
        if td is None or isinstance(self, ConcreteFrameType):
            return True
        if td.category in RUNTIME_VALUE_CATEGORIES:
            return False
        if td.category in RUNTIME_CONTAINER_CATEGORIES:
            # A builtin container runs user code only through its elements.
            return any(a.value_ops_run_user_code()
                       for a in self.type_args if isinstance(a, TpyType))
        return True

    def drop_runs_user_code(self) -> bool:
        from tpyc.type_def_registry import TypeCategory, type_def_of
        td = type_def_of(self)
        if td is None:
            return not self.is_value_type()
        if td.category is TypeCategory.PROTOCOL:
            # Whatever implements it may run anything.
            return True
        args = [a for a in self.type_args if isinstance(a, TpyType)]
        rec = td.record
        if rec is None or rec.is_native:
            # A builtin or @native type's own destructor is library code; what
            # it runs of the user's is its elements' destructors.
            return any(a.drop_runs_user_code() for a in args)
        if rec.has_del:
            return True
        # A self-referential class (`children: list[Node]`) adds no user code
        # by recursing into itself: least fixed point.
        if self in _evaluating_drop:
            return False
        _evaluating_drop.add(self)
        try:
            return any(sub.drop_runs_user_code()
                       for sub in _fields_and_parents_under_args(
                           rec, self.type_args))
        finally:
            _evaluating_drop.discard(self)

    def get_element_type(self) -> Optional['TpyType']:
        # Per-qname override (e.g. Span/SpanIter reshape a readonly[T] element:
        # strip for a value element, keep for a reference element).
        from tpyc.type_def_registry import type_def_of
        td = type_def_of(self)
        if td is not None and td.element_of is not None:
            return td.element_of(self.type_args)
        # Container categories default to "first type_arg is the element".
        # Pre-migration this branch gated on `self._module_qname`; that was
        # the Post-Phase-D invariant #1 anti-pattern (qname-as-shortcut).
        # Now that user records carry _module_qname too, dispatch on category
        # so Tagged[T] (RECORD) doesn't claim its first type_arg as element.
        if td is not None and td.category in _ELEMENT_FROM_FIRST_ARG_CATEGORIES:
            for arg in self.type_args:
                if isinstance(arg, TpyType):
                    return arg
        return None

    def inner_types(self) -> tuple['TpyType', ...]:
        # Only return actual types; skip integer values and integer-kind
        # TypeParamRefs (e.g. N in Array[T, N: int]) -- those are not
        # traversable element types.
        return tuple(
            t for t in self.type_args
            if isinstance(t, TpyType)
            and not (isinstance(t, TypeParamRef) and t.kind == TypeParamKind.INT)
        )

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        # Reconstruct type_args preserving non-traversable positions (ints
        # and integer-kind TypeParamRefs -- see inner_types).
        new_args: list[TpyType | int] = []
        type_iter = iter(types)
        for arg in self.type_args:
            if isinstance(arg, TpyType) and not (
                    isinstance(arg, TypeParamRef) and arg.kind == TypeParamKind.INT):
                new = next(type_iter)
                new_args.append(self.substituted_arg(arg, new))
            else:
                new_args.append(arg)
        return NominalType(self.name, tuple(new_args), self.is_protocol, self._module_qname,
                         self.is_dynamic_protocol)

    def substituted_arg(self, old: 'TpyType', new: 'TpyType | int') -> 'TpyType | int':
        """Type argument `old` of this type replaced by `new`. An `Own`
        that arrives by substituting a type parameter at an element of a
        container that owns its elements is redundant (`list[T]` at
        `T = Own[P]` is `list[P]`); a written `dict[K, Own[V]]` keeps its."""
        if (isinstance(old, TypeParamRef) and isinstance(new, OwnType)):
            td = self._nominal_td()
            if td is not None and td.owns_elements:
                return stored_element(new)
        return new


def same_class(a: 'TpyType', b: 'TpyType') -> bool:
    """`a` and `b` name one class (record, enum or protocol) at any type
    arguments: by qualified name, and by short name only where a side has
    none (a parser placeholder) -- so `a.Box[X]` and `b.Box[X]`, or a nested
    `m.Outer.Inner` and a local `Outer.Inner`, are never one class.

    The one definition of class identity across the parse/resolve
    boundary; strict `==` stays the comparison for resolved types in
    sets, dicts and unions."""
    if not (isinstance(a, NominalType) and isinstance(b, NominalType)):
        return False
    qa, qb = a.qualified_name(), b.qualified_name()
    if qa and qb:
        return qa == qb
    return a.name == b.name


def same_base_type(a: 'TpyType', b: 'TpyType') -> bool:
    """Type equivalence for inheritance graph walks and pointer coercions:
    one class (`same_class`, so pre-resolve parent placeholders still match
    their resolved counterparts) at the same type arguments; everything
    else uses Python equality."""
    if isinstance(a, NominalType) and isinstance(b, NominalType):
        return same_class(a, b) and a.type_args == b.type_args
    return a == b


def substitute_type_params_structural(
    typ: TpyType, subst: dict[str, TpyType | int],
) -> TpyType:
    """Replace TypeParamRef nodes in `typ` with values from `subst`.

    Structural walk: an INT-kind parameter in a type-argument slot (`N` in
    `Array[T, N]` or a record's `Inline[T, N]`) takes its integer from
    `subst`; one missing from `subst` passes through unchanged. The sema
    layer has a more capable `TypeOps.substitute_type_params` in
    type_ops.py that handles representation choices (e.g. Optional
    pointer repr); this one is for typesys-internal callers that only
    need structural replacement. The result is settled
    (`settled_substitution`), as every substitution's is.
    """
    return settled_substitution(typ, _substitute_structural(typ, subst))


def _substitute_structural(typ: TpyType, subst: dict[str, TpyType | int]) -> TpyType:
    # Keeps every inner readonly: a handle's referent stays const storage.
    if isinstance(typ, TypeParamRef):
        return typ.substituted(subst[typ.name]) if typ.name in subst else typ
    collapsed = _collapse_readonly_arg(
        typ, lambda t: _substitute_structural(t, subst))
    if collapsed is not None:
        return collapsed
    # NominalType.type_args can hold raw ints (Array[T, N]); map_inner_types
    # only walks TpyType entries, so mixed args need direct handling to
    # preserve the int slots.
    if type(typ) is NominalType and typ.type_args:
        new_args: list = []
        changed = False
        for arg in typ.type_args:
            if isinstance(arg, TypeParamRef) and arg.name in subst:
                repl = subst[arg.name]
                new_args.append(typ.substituted_arg(arg, arg.substituted(repl))
                                if isinstance(repl, TpyType) else repl)
                changed = True
            elif hasattr(arg, "map_inner_types"):
                new = _substitute_structural(arg, subst)
                new_args.append(new)
                if new is not arg:
                    changed = True
            else:
                new_args.append(arg)
        if changed:
            return NominalType(
                typ.name, tuple(new_args), typ.is_protocol,
                typ._module_qname, typ.is_dynamic_protocol,
            )
        return typ
    return substitute_inner_types(
        typ, lambda t: _substitute_structural(t, subst))


def substitute_type_params_simple(
    typ: TpyType, subst: dict[str, TpyType],
) -> TpyType:
    """Replace TypeParamRef nodes via `map_inner_types` -- the codegen-side
    substitution. `TypeResolver.substitute_type_params` delegates here and
    THIR lowering resolves call-site param slots through the same function,
    so the two emit paths cannot drift. Unlike the structural variant above
    it does not special-case Array's raw-int `type_args` slot. The result
    is settled (`settled_substitution`)."""
    return settled_substitution(typ, _substitute(typ, subst, None))


def substitute_types_unsettled(typ: TpyType,
                               subst: dict[str, TpyType]) -> TpyType:
    """`Self` and the TypeParamRefs of `subst` replaced at any depth (via
    `map_inner_types`), the result not yet settled: sema's
    `TypeOperations.substitute_types` / `substitute_self` settle it."""
    return _substitute(typ, subst, subst.get("Self"))


def substitute_self(typ: TpyType, actual: TpyType) -> TpyType:
    """`Self` replaced with `actual` at any depth (`Own[Self]`,
    `list[Self]`, `Self | None`), settled."""
    # Structural: `Self` is substituted while the class is registered,
    # before its records are solved, so a marker over it asks no trait.
    return settled_substitution(
        typ, _substitute(typ, {"Self": actual}, actual, TpyType.map_inner_types))


def _substitute(typ: TpyType, subst: dict[str, TpyType],
                self_type: 'TpyType | None',
                rebuild: 'Callable[[TpyType, Callable[[TpyType], TpyType]], TpyType] | None'
                = None) -> TpyType:
    """The one substitution traversal: the TypeParamRefs of `subst`, and
    `Self` where `self_type` is given, replaced at any depth. `rebuild`
    rebuilds a type from its substituted inner types
    (`substitute_inner_types` when not given)."""
    # Keeps every inner readonly: a handle's referent (`Ptr[readonly[T]]`)
    # is const storage whatever `T` is; only the caller's settled result
    # drops a value-level one.
    if self_type is not None and isinstance(typ, SelfType):
        return self_type
    if isinstance(typ, TypeParamRef):
        return typ.substituted(subst[typ.name]) if typ.name in subst else typ
    collapsed = _collapse_readonly_arg(
        typ, lambda t: _substitute(t, subst, self_type, rebuild))
    if collapsed is not None:
        return collapsed
    step = rebuild if rebuild is not None else substitute_inner_types
    return step(typ, lambda t: _substitute(t, subst, self_type, rebuild))


def _collapse_readonly_arg(typ: TpyType,
                           sub: 'Callable[[TpyType], TpyType]'
                           ) -> 'TpyType | None':
    """`readonly[T]` / `Own[T]` where `T := readonly[X]` is substituted:
    `readonly[X]`, and `Own[X]` -- a value owned is its owner's to write.
    None for any other type. Only an open `T` collapses: a spelled
    `Own[readonly[X]]` keeps its readonly."""
    if not (isinstance(typ, (ReadonlyType, OwnType))
            and isinstance(typ.wrapped, TypeParamRef)):
        return None
    inner = sub(typ.wrapped)
    if not isinstance(inner, ReadonlyType):
        return None
    return (inner if isinstance(typ, ReadonlyType)
            else OwnType(inner.wrapped, collapsed_readonly=True))


def _function_arg_const_qualified(typ: TpyType, pos: ArgPos) -> bool:
    """Whether `type_arg_cpp` spells `typ` at `pos` as a const-qualified
    type (`const C`): a `readonly` reference type at FUNCTION position. An
    open `readonly[T]` spells `readonly_arg_t<T>`, already one type-id."""
    return (pos is ArgPos.FUNCTION and isinstance(typ, ReadonlyType)
            and typ.stored_form_differs()
            and not isinstance(unwrap_readonly(typ.wrapped), TypeParamRef))


def expand_type_placeholders(template: str,
                             subst: 'Mapping[str, object]',
                             pos: ArgPos) -> str:
    """A `cpp_template`'s `{T}` placeholders replaced, each by its type's
    form at `pos` (`type_arg_cpp`): a function's own type parameter takes
    the FUNCTION form its TPy twin receives (`const C` at
    `T := readonly[C]`, `own_arg<X>` kept), a class's the CLASS form
    (`list[readonly[C]]` holds `C`). The spelling is one type-id
    (`std::type_identity_t<const C>`), so a binding that constructs it
    (`{T}({0})`, `{T}{}`) stays well-formed."""
    for name, typ in subst.items():
        placeholder = f"{{{name}}}"
        if placeholder in template and isinstance(typ, TpyType):
            cpp = type_arg_cpp(typ, pos, lambda t: t.to_cpp_stored())
            if _function_arg_const_qualified(typ, pos):
                cpp = f"std::type_identity_t<{cpp}>"
            template = template.replace(placeholder, cpp)
    return template


def expand_fi_template(fi: 'FunctionInfo',
                       type_args: 'tuple[TpyType, ...] | None') -> str:
    """A `cpp_template`'s named-placeholder substitution -- the `{T}` slots
    (`expand_type_placeholders`) and the `{cpp}` return-type spelling
    (substituted, `to_cpp()`) -- WITHOUT the positional expansion: the
    caller expands `{0}, {1}, ...` over the args (`expand_cpp_template` /
    THIR's cpp_template emit arm). The ONE substitution rule shared by
    `gen_call_from_fi` and the THIR lowering mirror, so the two emit paths
    cannot drift."""
    template = fi.cpp_template
    effective_subst = None
    if type_args and fi.type_params:
        effective_subst = dict(zip(fi.type_params, type_args))
        template = expand_type_placeholders(
            template, effective_subst, ArgPos.FUNCTION)
    if fi.return_type is not None:
        ret_type = fi.return_type
        if effective_subst and "{cpp}" in template:
            ret_type = substitute_type_params_simple(ret_type, effective_subst)
        template = substitute_cpp_ret(template, ret_type)
    return template


def substitute_cpp_ret(template: str, ret_type: 'TpyType') -> str:
    """A template's `{cpp}` placeholder: its operation's return type,
    spelled `to_cpp()` (`expand_fi_template`'s rule, also the one the THIR
    emitter applies to an operator or method template it holds alone)."""
    if "{cpp}" not in template:
        return template
    return template.replace("{cpp}", ret_type.to_cpp())


# Re-entrancy guards for NominalType.is_send / is_sync. Generic records
# can recurse into themselves through container fields (e.g.
# `class Tree[T]: children: list[Tree[T]]`). Re-entry returns True --
# the greatest-fixed-point answer for a recursive type's Send/Sync
# property: assume the recursive position is Send/Sync, then validate
# the rest of the walk. Cleared per compilation via
# `clear_all_compilation_state`.
_evaluating_send: set['NominalType'] = set()
_evaluating_sync: set['NominalType'] = set()
_evaluating_movable: set['NominalType'] = set()
_evaluating_drop: set['NominalType'] = set()


def _fields_and_parents_under_args(
    record: 'RecordInfo', type_args: tuple,
) -> Iterator[TpyType]:
    """Yield each field type and each parent type from `record` with
    `record.type_params -> type_args` substituted.

    Callers apply a Send/Sync predicate per yielded type. The
    `contains_type_kind_param` allowance at the call site defers a type
    holding an open `T` -- needed both when the query happens during
    another generic's registration (so `type_args` is itself
    `(TypeParamRef(...),)`) and when use-site `type_args` leaves some
    parameters unbound. An open extent `N` defers nothing: the element
    it holds answers.
    """
    for _fld, t in labeled_fields_and_parents_under_args(record, type_args):
        yield t


def record_type_arg_subst(record: 'RecordInfo', type_args: tuple) -> dict:
    """`record.type_params -> type_args`, integer arguments included, so
    `N` in a field `Array[T, N]` takes its extent rather than staying an
    open type parameter."""
    subst: dict = {}
    if record.type_params and type_args:
        for name, arg in zip(record.type_params, type_args):
            if isinstance(arg, (TpyType, int)):
                subst[name] = arg
    return subst


def labeled_fields_and_parents_under_args(
    record: 'RecordInfo', type_args: tuple, *,
    skip_initialized: bool = False,
) -> Iterator[tuple[Optional['FieldInfo'], TpyType]]:
    """`_fields_and_parents_under_args`, each type paired with its field
    (None for a parent). `skip_initialized` leaves out the fields with an
    in-class initializer (`n: int32 = 0`)."""
    subst = record_type_arg_subst(record, type_args)
    for f in record.fields:
        if skip_initialized and f.default_expr is not None:
            continue
        yield f, substitute_type_params_structural(f.type, subst) if subst else f.type
    for p in record.parents:
        yield None, substitute_type_params_structural(p, subst) if subst else p


def _conditional_override_holds(required_traits: tuple[str, ...], type_args: tuple) -> bool:
    """Back `@unsafe_send`/`@unsafe_sync` with if_params_* kwargs: True iff every (resolved)
    type arg satisfies every listed marker trait (`tpy.Send` / `tpy.Sync`).

    An arg that still contains a type-kind parameter is treated as
    satisfying, so a generic use (`Arc[T]` inside another generic) defers
    to the concrete instantiation -- mirroring `_fields_and_parents_under_args`'s allowance.
    An empty `type_args` (the bare, uninstantiated record) does not grant the
    override; the caller falls through to the structural answer.
    """
    from tpyc import qnames
    if not type_args:
        return False
    for ta in type_args:
        # An extent (`N`, or a bound int) is not a trait bearer; a type
        # holding an open extent is answered now, only an open `T` defers.
        if (not isinstance(ta, TpyType)
                or (isinstance(ta, TypeParamRef)
                    and ta.kind == TypeParamKind.INT)
                or contains_type_kind_param(ta)):
            continue
        for trait in required_traits:
            if trait == qnames.SEND and not ta.is_send():
                return False
            if trait == qnames.SYNC and not ta.is_sync():
                return False
    return True


class C3LinearizationError(Exception):
    """Raised when C3 merge fails (no valid linearization)."""


def c3_linearize(bases_with_mros: list[tuple['TpyType', list['TpyType']]]) -> list['TpyType']:
    """Compute C3 linearization of a class's ancestors (self excluded).

    Per C3: merge of [L(B1), ..., L(Bn), [B1, ..., Bn]] where L(Bi) = Bi followed
    by Bi's own linearized ancestors. Raises C3LinearizationError if no valid
    linearization exists.
    """
    if not bases_with_mros:
        return []
    # Per C3: merge of [L(B1), ..., L(Bn), [B1, ..., Bn]], where L(Bi) includes Bi.
    lists: list[list[TpyType]] = []
    for base, base_mro in bases_with_mros:
        lists.append([base] + list(base_mro))
    lists.append([b for b, _ in bases_with_mros])

    result: list[TpyType] = []
    # Filter out any empty lists that may have been passed in.
    lists = [lst for lst in lists if lst]
    while lists:
        head = None
        for lst in lists:
            candidate = lst[0]
            # A valid head appears only at positions[0] across all lists -- not in any tail.
            in_tail = any(
                any(same_base_type(x, candidate) for x in other[1:])
                for other in lists
            )
            if not in_tail:
                head = candidate
                break
        if head is None:
            raise C3LinearizationError(
                "C3 linearization failed: inconsistent base-class ordering across parents"
            )
        result.append(head)
        new_lists: list[list[TpyType]] = []
        for lst in lists:
            if lst and same_base_type(lst[0], head):
                rest = lst[1:]
                if rest:
                    new_lists.append(rest)
            else:
                new_lists.append(lst)
        lists = new_lists
    return result


def c3_over_parents(parents: 'list[TpyType]',
                    ancestors_of: Callable[['TpyType'], list['TpyType']],
                    ) -> list['TpyType']:
    """The C3 linearization of a class's or a protocol's ancestors (self
    excluded) from its direct `parents` and `ancestors_of(parent)`, that
    parent's own linearization restated through the edge. Raises
    C3LinearizationError when none exists."""
    return c3_linearize([(p, list(ancestors_of(p))) for p in parents])


@dataclass(frozen=True)
class SelfType(TpyType):
    """Self type for method signatures.

    In protocol method signatures, Self represents the implementing type.
    When checking if int32 conforms to a protocol with Self, Self is
    substituted with int32.

    In record method signatures, Self represents the record's own type
    (e.g. Self in class Foo -> NominalType("Foo")). Substituted at
    registration time so it never reaches codegen for record methods.
    """

    def to_cpp(self) -> str:
        # The implementing type a concept checks: a forwarding parameter
        # deduces `T` as a reference for an lvalue argument, and a bound is
        # asked of the storage form (`X` at `T = Own[X]`).
        return "::tpy::storage_t<std::remove_cvref_t<T>>"

    def __str__(self) -> str:
        return "Self"


SELF = SelfType()


def contains_self_type(typ: TpyType) -> bool:
    """Check if a type contains SelfType anywhere in its structure."""
    if isinstance(typ, SelfType):
        return True
    return any(contains_self_type(inner) for inner in typ.inner_types())


@dataclass(frozen=True)
class SuperType(TpyType):
    """Super proxy type returned by super() call.

    When super() is called in a method, it returns a SuperType that wraps
    the parent class type. Method calls on SuperType resolve to parent methods.

    For example, in:
        class Dog(Animal):
            def __init__(self, name: str):
                super().__init__(name)  # Returns SuperType(parent_type=Animal)

    The super().__init__(name) call resolves to calling Animal.__init__.

    The parent_type can be either a RecordType (user-defined class) or a
    builtin type.
    """
    parent_type: 'TpyType'  # Can be RecordType or builtin type
    child_record_name: str

    def to_cpp(self) -> str:
        return self.parent_type.to_cpp()

    def __str__(self) -> str:
        return f"super[{self.parent_type}]"


@dataclass(frozen=True, init=False)
class PtrType(TpyType):
    """Pointer type: Ptr[T] -> T*, Ptr[readonly[T]] -> const T*

    Const-ness is encoded in the pointee: Ptr[readonly[T]] stores
    ReadonlyType(T) as the pointee, giving const T* in C++.
    Ptr[readonly[T]] stores ReadonlyType(T) as the pointee.
    """
    pointee: TpyType

    def __init__(self, pointee: TpyType, is_readonly: bool = False):
        # Normalize: is_readonly=True wraps pointee in ReadonlyType.
        # Also accepts ReadonlyType(T) directly as pointee.
        if is_readonly and not isinstance(pointee, ReadonlyType):
            pointee = ReadonlyType(pointee)
        object.__setattr__(self, 'pointee', pointee)

    @property
    def is_readonly(self) -> bool:
        return isinstance(self.pointee, ReadonlyType)

    @property
    def inner_pointee(self) -> TpyType:
        """Unwrapped pointee type (strips ReadonlyType if present)."""
        return unwrap_readonly(self.pointee)

    def drop_runs_user_code(self) -> bool:
        return False

    def value_ops_run_user_code(self) -> bool:
        # Copying or comparing a pointer runs nothing; what a dereference
        # yields is a value of the pointee's type, judged on its own.
        return False

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        return ParamPassing.POINTER

    def held_by_value(self) -> tuple['TpyType', ...]:
        return ()

    def return_passing(self) -> ReturnPassing:
        return ReturnPassing.POINTER

    def to_cpp(self) -> str:
        # Ptr[None] -> void* (and Ptr[readonly[None]] -> const void*).
        # `void*` is the canonical opaque-pointer idiom in C/C++ and is
        # what user @native bindings to C structs expect; std::monostate*
        # would force per-cast bridges at every interop boundary.
        if is_void_like_type(self.inner_pointee):
            return "const void*" if self.is_readonly else "void*"
        if self.is_readonly:
            return f"const {self.inner_pointee.to_cpp()}*"
        return f"{self.pointee.to_cpp()}*"

    def qualified_name(self) -> Optional[str]:
        return "tpy.Ptr"

    def is_pointer(self) -> bool:
        return True

    def __str__(self) -> str:
        if self.is_readonly:
            return f"Ptr[readonly[{self.inner_pointee}]]"
        return f"Ptr[{self.pointee}]"

    def is_value_type(self) -> bool:
        return True

    def is_send(self) -> bool:
        return False

    def is_sync(self) -> bool:
        if self.is_readonly:
            return self.inner_pointee.is_sync()
        return False

    def to_cpp_return(self) -> str:
        return self.to_cpp()

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.pointee,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return PtrType(types[0])

    def as_mutable(self) -> 'PtrType':
        """Return a mutable version of this pointer."""
        if not self.is_readonly:
            return self
        return PtrType(self.inner_pointee)


def indirection_referent_readonly(t: 'TpyType | None') -> bool | None:
    """Where a place step -- a field, an element, a dereference -- taken off a
    value of type `t` lands: None when it stays in `t`'s own storage (an
    ordinary step, const exactly when what holds that storage is), else `t` is
    a value-typed handle (a `Ptr`, a borrowing view such as `Span`) and the
    step reaches its referent, whose access is the handle's type argument
    alone: True when that is readonly. Readonly never attaches to a handle,
    and a write through one does not mutate whatever holds it."""
    if t is None:
        return None
    bare = unwrap_ref_type(unwrap_qualifiers(t))
    if isinstance(bare, PtrType):
        return bare.is_readonly
    if _is_borrowing_view_type(bare):
        return view_is_inherently_const(bare)
    return None


def is_indirection_type(t: 'TpyType | None') -> bool:
    """A value-typed handle whose referent is not its holder's storage (see
    `indirection_referent_readonly`)."""
    return indirection_referent_readonly(t) is not None


def is_readonly_ptr(typ: 'TpyType') -> bool:
    """Check if a type is a read-only pointer (Ptr[readonly[T]])."""
    return isinstance(typ, PtrType) and typ.is_readonly


def is_dyn_protocol(typ: 'TpyType') -> bool:
    """Check if a type is a @dynamic protocol -- an abstract base in C++.

    Such types have no value-by-value storage (size unknown, abstract methods);
    Own[T] for these lowers to std::unique_ptr<T>, Ptr[T] stays T*.
    """
    return isinstance(typ, NominalType) and typ.is_dynamic_protocol


@dataclass(frozen=True)
class OwnType(TpyType):
    """Owned type - passed/returned by value (ownership transfer).

    Own[T] wraps a type to indicate ownership transfer - the value is
    moved/copied, not referenced. Used for function parameters and returns.
    `collapsed_readonly`: a generic `Own[T]` substituted at `T =
    readonly[X]`, whose readonly the substitution dropped
    (`_collapse_readonly_arg`); a diagnostic says so, the type is `Own[X]`.
    """
    wrapped: TpyType
    collapsed_readonly: bool = field(default=False, compare=False,
                                     repr=False)

    def _open_param(self) -> 'TypeParamRef | None':
        # `Own[Send[T]]` hands over the `T` as `Own[T]` does.
        return open_type_param(self.wrapped, through_readonly=False,
                               int_kind=True)

    def is_plain(self) -> bool:
        """`Own[X]` is plain `X`: a by-value scalar, which a parameter, a
        result and a container hold alike."""
        return (self.wrapped.is_value_type()
                and self.wrapped.param_passing() is ParamPassing.VALUE)

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        # Own[P] for abstract @dynamic P -- heap-owned via std::unique_ptr<P>
        # since the abstract base has no sizeof.
        if is_dyn_protocol(self.wrapped):
            return spell_std(f"std::unique_ptr<{self.wrapped.to_cpp()}>")
        return self.wrapped.to_cpp()

    def is_value_type(self) -> bool:
        # Own[T] uses T&& at param boundaries; treat as value type for other purposes
        return True

    def value_form(self) -> 'ValueForm':
        return ValueForm.OWN

    def is_send(self) -> bool:
        return self.wrapped.is_send()

    def is_sync(self) -> bool:
        # Single-owner move slot; sharing readonly aliases of an Own[T]
        # slot is a category error -- except where the owned value is a
        # value type, which is shared by copy (`Own[str]` is a `str`).
        return self.wrapped.is_value_type() and self.wrapped.is_sync()

    def is_movable(self) -> bool:
        return self.wrapped.is_movable()

    def to_cpp_param_type(self) -> str:
        if is_dyn_protocol(self.wrapped):
            return spell_std(f"std::unique_ptr<{self.wrapped.to_cpp()}>")
        if self.wrapped.is_value_type():
            return self.wrapped.to_cpp()
        cpp_type = self.wrapped.to_cpp()
        if (tp := self._open_param()) is not None:
            # own_param_t resolves to unique_ptr<T> for abstract @dynamic T,
            # T&& otherwise -- lazy per-T dispatch in a template context.
            # Also prevents forwarding-ref deduction (non-deduced context).
            return f"::tpy::own_param_t<{tp.to_cpp_tag()}>"
        return f"{cpp_type}&&"

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        # Not the wrapped type's convention: a value type moves in as its
        # storage form (`Own[str]` is `std::string`, never the view).
        if is_dyn_protocol(self.wrapped) or self.wrapped.is_value_type():
            return ParamPassing.VALUE
        if self._open_param() is not None:
            return ParamPassing.TRAIT
        return ParamPassing.OWN

    def held_by_value(self) -> tuple['TpyType', ...]:
        # `unique_ptr<P>` for a @dynamic P.
        if is_dyn_protocol(self.wrapped):
            return ()
        return (self.wrapped,)

    def param_decl_cpp(self, const: bool = False) -> str:
        # An owned parameter is the callee's own: no const form.
        if is_dyn_protocol(self.wrapped):
            return f"{spell_std('std::unique_ptr')}<{self.wrapped.to_cpp()}>"
        if self.wrapped.is_value_type():
            return self.wrapped.to_cpp()
        cpp_type = self.wrapped.to_cpp()
        if (tp := self._open_param()) is not None:
            return f"::tpy::own_param_t<{tp.to_cpp_tag()}>"
        return f"{cpp_type}&&"

    def to_cpp_return(self) -> str:
        # Lazy dispatch via own_return_t<T>: T for concrete, unique_ptr<T>
        # for abstract @dynamic. Direct `T` would be ill-formed when T
        # monomorphizes to an abstract base.
        if (tp := self._open_param()) is not None:
            return f"::tpy::own_return_t<{tp.to_cpp_tag()}>"
        return self.to_cpp()

    def return_passing(self) -> ReturnPassing:
        if self._open_param() is not None:
            return ReturnPassing.TRAIT
        return ReturnPassing.VALUE

    def get_element_type(self) -> Optional['TpyType']:
        # Forward to wrapped type for Own[list[T]] etc.
        return self.wrapped.get_element_type()

    def __str__(self) -> str:
        return f"Own[{self.wrapped}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        # `Own[Own[X]]` is `Own[X]`: a substituted `Own[T]` at `T = Own[X]`.
        if isinstance(types[0], OwnType):
            return types[0]
        return OwnType(types[0])


@dataclass(frozen=True)
class ReadonlyType(TpyType):
    """Readonly reference -- immutable view of T. Maps to const T& in C++."""
    wrapped: TpyType

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        return self.wrapped.to_cpp()

    def to_cpp_tag(self) -> str:
        return self.wrapped.to_cpp_tag()

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def needs_wrapper(self) -> bool:
        # readonly is a const qualifier, not a shape change -- the C++
        # form is the wrapped type. Consumers asking "does this type
        # have a wrapper struct?" must see through the qualifier.
        return self.wrapped.needs_wrapper()

    def is_send(self) -> bool:
        return self.wrapped.is_send()

    def is_sync(self) -> bool:
        # readonly restricts this handle only -- the object may be mutated
        # through other non-readonly aliases, so no Send->Sync lift.
        return self.wrapped.is_sync()

    def is_movable(self) -> bool:
        return self.wrapped.is_movable()

    def to_cpp_param_type(self) -> str:
        return self.wrapped.param_decl_cpp(True)

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        return self.wrapped.param_passing(True)

    def held_by_value(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def param_decl_cpp(self, const: bool = False) -> str:
        return self.wrapped.param_decl_cpp(True)

    def to_cpp_return(self) -> str:
        return self.wrapped.to_cpp_return_const()

    def to_cpp_return_const(self) -> str:
        return self.wrapped.to_cpp_return_const()

    def return_passing(self) -> ReturnPassing:
        return self.wrapped.return_passing()

    def to_cpp_stored(self) -> str:
        """Readonly non-value types need val_or_ref<const T> for storage
        in containers that cannot hold references."""
        if self.stored_form_differs():
            return f"::tpy::val_or_ref<const {self.wrapped.to_cpp_tag()}>"
        return self.to_cpp()

    def stored_form_differs(self) -> bool:
        return not self.wrapped.is_value_type()

    def is_ref_param(self) -> bool:
        return False

    def param_needs_copy_for_reassign(self) -> bool:
        return self.wrapped.param_needs_copy_for_reassign()

    def get_element_type(self) -> Optional['TpyType']:
        return self.wrapped.get_element_type()

    def __str__(self) -> str:
        return f"readonly[{self.wrapped}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return ReadonlyType(types[0])


def unwrap_readonly(typ: 'TpyType') -> 'TpyType':
    """Strip ReadonlyType wrapper if present, returning the inner type."""
    if isinstance(typ, ReadonlyType):
        return typ.wrapped
    return typ


def without_readonly(t: 'TpyType') -> 'TpyType':
    """`t` with `readonly` dropped at every depth: identity does not
    depend on access."""
    return unwrap_readonly(t).map_inner_types(without_readonly)


def is_readonly_ref_param(typ: 'TpyType | None') -> bool:
    """An explicit readonly[T] param whose underlying T passes by C++
    reference (const T&). The wrapper defeats is_ref_param() by design (a
    const ref binds an rvalue inline in a sync call, no temp needed), so
    the frame-capture-aware call sites -- which must materialize a named
    scope-local for a borrowing generator/coro factory -- test this
    composite separately. One definition, shared by the AST arg arms and
    the THIR temp rows, so the mirror pair cannot drift."""
    return (isinstance(typ, ReadonlyType)
            and unwrap_readonly(typ).is_ref_param())


def unwrap_own(typ: 'TpyType') -> 'TpyType':
    """Strip OwnType wrapper if present, returning the inner type."""
    if isinstance(typ, OwnType):
        return typ.wrapped
    return typ


def unwrap_value_own(typ: 'TpyType') -> 'TpyType':
    """`typ` without an `Own[...]` around a value type, on which it
    transfers nothing; around a reference type (or a type parameter not
    known to be a value type) `Own` selects the owned form, so it stays.
    Peeled to a fixpoint: an alias of `Own[int32]` under `Own` nests one
    value `Own` in another."""
    while isinstance(typ, OwnType) and typ.wrapped.is_value_type():
        typ = typ.wrapped
    return typ


def without_own(t: 'TpyType') -> 'TpyType':
    """`t` with every `Own` marker dropped at every depth."""
    return unwrap_own(t).map_inner_types(without_own)


def without_value_own(t: 'TpyType') -> 'TpyType':
    """`t` with every `Own` around a value type dropped at every depth: it
    transfers nothing, so `Iterable[Own[int32]]` reads `Iterable[int32]`
    and `Own[int32] | None` reads `int32 | None`."""
    return unwrap_value_own(t).map_inner_types(without_value_own)


def type_contains_own(typ: 'TpyType', _under_optional: bool = False,
                      allow_optional_own: bool = True) -> bool:
    """True if a *redundant* `OwnType` appears anywhere in the type tree.

    `Own[T]` only ever selects an owned C++ shape. A storage position (local
    variable or field) owns its value inline regardless, so an `Own` there is
    redundant -- EXCEPT, for a LOCAL, `Optional[Own[T]]`: a local `Optional[T]`
    defaults to a BORROW (`T*`), so the `Own` directly under the `Optional` is
    the load-bearing selector for an OWNED nullable (`std::optional<T>`). A
    FIELD `Optional[T]` is `std::optional<T>` regardless, so the exemption does
    not apply there -- callers validating a field pass `allow_optional_own=False`
    to reject `Optional[Own[T]]` too. The exemption is for the direct
    `Optional`->`Own` shape only -- `Own` nested under a tuple/union/nominal
    (`tuple[..., Own[T]] | None`) collapses anyway, so `_under_optional` does
    not propagate into those branches. `allow_optional_own`, by contrast, IS
    threaded into them so a nested `Optional`->`Own` (e.g. `tuple[Optional[
    Own[T]]]`) still consults it -- the threading is load-bearing, not dead.
    """
    if isinstance(typ, OwnType):
        return not (_under_optional and allow_optional_own)
    if isinstance(typ, OptionalType):
        return type_contains_own(typ.inner, _under_optional=True,
                                 allow_optional_own=allow_optional_own)
    if isinstance(typ, (ReadonlyType, AutoReadonlyType, RefType)):
        return type_contains_own(typ.wrapped, _under_optional, allow_optional_own)
    if isinstance(typ, UnionType):
        return any(type_contains_own(m, allow_optional_own=allow_optional_own)
                   for m in typ.members)
    if isinstance(typ, TupleType):
        return any(type_contains_own(e, allow_optional_own=allow_optional_own)
                   for e in typ.element_types)
    if isinstance(typ, NominalType):
        # A class TPy emits is instantiated at what its arguments say:
        # `Box[Own[P]]` is not `Box[P]`.
        if typ.is_emitted_generic_class():
            return False
        return any(type_contains_own(a, allow_optional_own=allow_optional_own)
                   for a in typ.type_args)
    return False


_Receiver = TypeVar("_Receiver", bound='TpyType')


def coro_struct_owner(owning_type_qname: 'str | None',
                      receiver: '_Receiver',
                      registry: 'TypeRegistry') -> '_Receiver | NominalType':
    """Owner type for naming a method's coro / resumable-frame struct.

    The struct is emitted once, for the method's DEFINING record. When the
    method is inherited (its `owning_type_qname` differs from the receiver's
    qname), re-base onto the defining record so call/await sites name
    `__coro_<Base>_<method>` (which exists) rather than
    `__coro_<Subclass>_<method>` (which is never emitted). For an own method
    the receiver is returned unchanged, preserving class-level type_args.

    A generic base needs its concrete type args too (`__coro_Box_fetch<int32_t>`,
    not a bare `__coro_Box_fetch`): the receiver's instantiation of the
    defining record (`ancestor_instance`) -- `IntBox(Box[int32])` answers
    `Box[int32]`. Falls back to the bare base name when the receiver has
    no such ancestor.
    """
    if owning_type_qname is None or owning_type_qname == receiver.qualified_name():
        return receiver
    base_name = owning_type_qname.rsplit(".", 1)[-1]
    bare = NominalType(base_name, _module_qname=owning_type_qname)
    return registry.ancestor_instance(receiver, bare) or bare


def strip_own_type_args(typ: 'NominalType') -> 'NominalType':
    """Strip a top-level Own[...] from each of a nominal type's args
    (`Iterable[Own[X]]` -> `Iterable[X]`). An Own-wrapped type arg signals
    copy/ownership semantics for the copy-semantics conformance check, not a
    distinct element type, so both sides are stripped before structural match.
    A class TPy emits keeps them: its `Own[X]` argument is part of what it is
    (`own_arg_is_identity`), so `Box[P]` never fits a `Box[Own[P]]`."""
    if own_arg_is_identity(type_def_of(typ)):
        return typ
    return typ.with_inner_types(
        tuple(unwrap_own(a) for a in typ.inner_types()))


_A = TypeVar("_A")


def ask_owning_slot(slot: 'TpyType', ask: Callable[['TpyType'], _A],
                    rank: Callable[[_A], int] = lambda a: int(bool(a)),
                    ) -> 'tuple[_A, TpyType]':
    """What an owning element slot takes, asked once: `ask` at `slot` as
    declared (a source handing its steps over meets the slot's `Own`) and at
    its `Own`-stripped twin (a lent source, whose steps the copy check then
    copies); the stronger answer by `rank` -- the declared one on a tie --
    with the slot that gave it."""
    declared = ask(slot)
    if not (isinstance(slot, NominalType)
            and any(isinstance(a, OwnType) for a in slot.inner_types())):
        return declared, slot
    stripped_slot = strip_own_type_args(slot)
    stripped = ask(stripped_slot)
    if rank(stripped) > rank(declared):
        return stripped, stripped_slot
    return declared, slot


def concrete_owning_slot_fits(arg: 'TpyType', slot: 'NominalType') -> bool:
    """A concrete container argument meets a concrete owning slot
    (`dict[K, Own[V]]`): equal once both sides' `Own` type arguments are
    stripped."""
    bare = strip_own_type_args(arg) if isinstance(arg, NominalType) else arg
    return bare == strip_own_type_args(slot)


def call_result_form(typ: 'TpyType') -> 'TpyType':
    """A callee's declared return as a call produces it: a result never
    holds an owned borrow, so every `Own[Ref[X]]` under it (an `Own[T]`
    at a T bound to a borrow) is `Own[X]`."""
    if isinstance(typ, OwnType):
        inner = call_result_form(unwrap_ref_type(typ.wrapped))
        return typ if inner is typ.wrapped else OwnType(inner)
    return typ.map_inner_types(call_result_form)


def borrow_form_differs(t: 'TpyType') -> bool:
    """Whether a value of this shape is handed out in a borrow form of its
    own rather than as a reference to its storage form: a tuple (per-member
    references, lent element by element), an Optional (`T*`), a union (a
    pointer variant). Holding such a value as an owned one takes a
    materialization into its storage type, not a reference binding."""
    return isinstance(unwrap_ref_type(unwrap_readonly(t)),
                      (TupleType, OptionalType, UnionType))


def yield_uses_borrow_slot(elem_type: 'TpyType') -> bool:
    """Whether a generator / genexpr yield of this element uses the plain
    `val_or_ref<T>` borrow slot -- i.e. a bare reference type (record / class)
    handed out by reference, zero-copy, instead of a copy (`Iterator[T]` for a
    non-value `T`).

    A `readonly` element is INCLUDED, spelling `val_or_ref<const T>` -- the
    const rides inside the borrow slot exactly as it does at the sibling
    `error_return_uses_borrow_slot`'s `std::expected` payload
    (`codegen_cpp/functions.py`). Excluding it made `Iterator[readonly[T]]`
    a VALUE slot, which copies the element out of the source on every pull
    (a whole `std::vector` for a container element) where the mutable twin
    hands out a pointer -- a silent copy, and a divergence from CPython,
    which aliases.

    An unsubstituted `TypeParamRef` is INCLUDED, spelling `val_or_ref<T>`:
    `val_or_ref` stores a value `T` by value and a reference `T` by pointer,
    so the element's value-vs-reference shape is settled at INSTANTIATION --
    the generic frame then renders exactly what its monomorphic twin does.
    A bare `T` slot assumed VALUE and copied the element out of the source,
    losing a consumer's mutation where `Iterator[Point]` lends it. The
    value-bounded (`T: ValueType`) and INT type params never reach here:
    `is_value_type()` answers True for them above. The slot is the
    signature's alone: a generic body is admitted only where every yield
    could be lent at a reference instantiation, as its concrete twin's is.

    Excluded (each keeps its existing slot): value-type elements (copied);
    `Own` (owned value slot, moved out); tuples (own borrow form via
    `to_cpp_return`); `Optional` / `Union` (pointer / storage-form machinery
    -- `optional_to_ptr`, pointer variants).
    """
    if elem_type.is_value_type():
        return False
    if isinstance(unwrap_readonly(unwrap_ref_type(elem_type)), OwnType):
        return False
    return not borrow_form_differs(elem_type)


def yield_borrow_slot_cpp(elem_type: 'TpyType', cpp_elem: str) -> str:
    """The `val_or_ref<...>` spelling of a slot `yield_uses_borrow_slot`
    admits. ONE site, so the const half of the answer cannot drift from the
    predicate that decides the slot is a borrow at all: a `readonly` element
    stores a `const T*` -- the spelling `ReadonlyType.to_cpp_stored` already
    uses for the same "a slot that cannot hold a reference" question.

    An OPEN type param takes the idempotent `yield_slot_t<T>` instead: a
    generic callee's type argument is substituted with the slot form already
    when sema infers it as a borrow (`Ref[X]` renders `val_or_ref<X>`), so a
    bare wrap would nest at exactly those instantiations."""
    is_const = isinstance(unwrap_ref_type(elem_type), ReadonlyType)
    tparam = unwrap_ref_type(unwrap_readonly(elem_type))
    if isinstance(tparam, TypeParamRef):
        tag = tparam.to_cpp_tag()
        inner = f"const {tag}" if is_const else tag
        return f"::tpy::yield_slot_t<{inner}>"
    if is_const:
        return f"::tpy::val_or_ref<const {cpp_elem}>"
    return f"::tpy::val_or_ref<{cpp_elem}>"


def error_return_uses_borrow_slot(return_type: 'TpyType') -> bool:
    """Whether an @error_return function's compiled return stores its success
    value through `val_or_ref<T>` -- std::expected cannot hold a reference, so
    a borrow-form (non-value, non-void) return is wrapped. Own[T] is exempt
    (is_value_type True: the success value is moved out by value). ONE answer
    for both the signature render (codegen functions) and any consumer of the
    compiled return (the CPython tp_iternext glue), so a wrap without the
    matching unwrap can't reappear. Deliberately bare, unlike the sibling
    yield_uses_borrow_slot above: its Optional/Union/tuple exclusions serve
    the yield slot's distinct storage forms, while this mirrors the expected
    wrap exactly (those shapes DO wrap here; the boundary consumer never
    sees them -- is_function_boundary_marshallable rejects them upstream)."""
    return (not return_type.is_value_type()
            and not isinstance(return_type, VoidType))


def unwrap_qualifiers(typ: 'TpyType') -> 'TpyType':
    """Strip Send/Sync markers, ReadonlyType, OwnType, and RefType wrappers."""
    typ = unwrap_send_sync(typ)
    if isinstance(typ, RefType):
        typ = typ.wrapped
    if isinstance(typ, ReadonlyType):
        typ = typ.wrapped
    if isinstance(typ, OwnType):
        typ = typ.wrapped
    return typ


def answers_as_call(receiver: 'TpyType') -> bool:
    """Whether the dunder set at `receiver` answers an operator as the
    explicit call to it does, any conversion of the operand included: a
    record's does (the operator is that call: a user, library or
    `@native` record); a builtin type's answers by its own rule."""
    bare = unwrap_qualifiers(receiver)
    return isinstance(bare, NominalType) and bare.is_user_record


def element_access(sub: Any, kind: Any) -> 'FunctionInfo | None':
    """The winner sema stamped for form `kind` (`SubscriptDunder`) of
    subscript `sub` when that variant declares the element-access contract
    (`FunctionInfo.element_access`, docs/NATIVE_INTEROP.md): the operation
    is the container's own on the slot the key names, a place rather than a
    call running class code. None for a winner without it -- a call, as a
    record's dunder is -- and for a form `sub` does not call."""
    fi = sub.dunder(kind)
    return fi if fi is not None and fi.root.element_access is not None else None


def access_free(t: TpyType) -> TpyType:
    """`t` with its readonly qualifiers (plain and `auto_readonly`) removed:
    what an element-access twin's signature is compared at, since the twin
    and its variant differ in access, not in type."""
    return without_readonly(strip_auto_readonly(t))


def twin_takes_variant_args(variant: 'FunctionInfo',
                            twin: 'FunctionInfo') -> bool:
    """Whether `twin`, a method an element-access variant names, takes the
    variant's arguments, readonly aside: the twin replaces the variant's
    call over the same received arguments."""
    return ([access_free(p.type) for p in twin.params]
            == [access_free(p.type) for p in variant.params])


def element_access_getitem(record: 'RecordInfo | None') -> 'FunctionInfo | None':
    """The `__getitem__` variant of `record` declaring the element-access
    contract, for a question about the type with no subscript at hand (the
    index or key it takes, whether its elements read as places); None when
    no variant declares it."""
    if record is None:
        return None
    return next((fi for fi in record.get_method_overloads("__getitem__")
                 if fi.element_access is not None and len(fi.params) == 1),
                None)


def store_slot_type(setter: 'FunctionInfo',
                    subst: 'dict[str, TpyType] | None' = None) -> 'TpyType':
    """The type a record subscript store `t[k] = v` coerces its value to:
    the `__setitem__` variant's value parameter (substituted by `subst`),
    its `Own` dropped -- an owned parameter takes what the element slot
    takes, the move or the warned copy being the store's."""
    value = setter.params[-1].type
    if subst:
        value = substitute_type_params_simple(value, subst)
    return unwrap_own(value)


def store_takes_ownership(setter: 'FunctionInfo') -> bool:
    """Whether a `__setitem__` variant keeps the value as its own object
    (`value: Own[T]`) rather than borrowing it for the call."""
    return isinstance(setter.params[-1].type, OwnType)


def store_takes_elements(setter: 'FunctionInfo') -> bool:
    """Whether a `__setitem__` variant's value slot takes the value's
    elements rather than the value: a protocol slot (a slice store's
    `Iterable[Own[T]]`), whose own coercion checks each element."""
    return is_protocol_type(unwrap_qualifiers(store_slot_type(setter)))


def types_held_by_value(typ: 'TpyType', *,
                        stop_at_indirecting: bool = False) -> Iterator['TpyType']:
    """Every class whose complete definition the storage form of `typ`
    needs: the parts `held_by_value` names, followed down to the classes
    held themselves.

    `stop_at_indirecting` keeps to what a class LAYOUT needs complete: a
    type whose binding stores its arguments on the heap (TypeDef
    `is_indirecting`) is held, its arguments are not; a recursive alias's
    wrapper (its union, an instance, or an `AliasRef` to it) is yielded as
    the class it is, and a wrapper's own members are walked too."""
    seen = IdentitySet()
    # A generic record's (or alias's) parts are built anew under its
    # arguments, so a self-referential one (`children: list[Tree[T]]`)
    # recurs by value.
    seen_classes: set['TpyType'] = set()

    def walk(t: 'TpyType') -> Iterator['TpyType']:
        if isinstance(t, (NominalType, RecursiveAliasInstanceType)):
            if t in seen_classes:
                return
            seen_classes.add(t)
        elif t in seen:
            return
        else:
            seen.add(t)
        if stop_at_indirecting:
            if isinstance(t, AliasRef):
                yield t
                return
            if isinstance(t, RecursiveAliasInstanceType) or (
                    isinstance(t, UnionType) and t.wrapper_info() is not None):
                yield t
            td = t._nominal_td()
            if td is not None and td.is_indirecting:
                yield t
                return
        for part in t.held_by_value():
            # A generic class's field under its arguments is the field's
            # declared slot (`Ref[T]`), but the layout stores the type itself.
            if stop_at_indirecting:
                part = unwrap_ref_type(part)
            if part is t:
                yield t
            else:
                yield from walk(part)

    return walk(typ)


def param_types_held_by_value(typ: 'TpyType') -> Iterator['TpyType']:
    """Every class whose complete definition a parameter of `typ` needs: its
    storage parts when it is passed by value in its storage form; a view, a
    reference, a pointer or a trait holds none."""
    if typ.param_passing() is ParamPassing.VALUE:
        yield from types_held_by_value(typ)


def borrow_slot_types_held_by_value(typ: 'TpyType') -> Iterator['TpyType']:
    """Every class whose complete definition a borrow slot over `typ` needs
    (`val_or_ref<S>`, S the storage form; `error_return_uses_borrow_slot`):
    over a type returned by reference it points at that class; over one
    returned otherwise (a `| None` or a union of classes, a pointer form) S
    is not that form, and the slot's constructor from S instantiates S."""
    if typ.return_passing() is not ReturnPassing.REFERENCE:
        yield from types_held_by_value(typ)


class CallableResultForm(Enum):
    """The form a callable's result takes, its def twin's return form for
    the type as written (`callable_result_form`).

    STORAGE: the storage form (`std::optional<int32_t>`, `Own[R]`, `Ptr[R]`,
    a value). BORROW: a borrow of the arguments -- a C++ reference (`R&`)
    or a pointer form (`R*` for `R | None`, `Union<A*, B*>`, a tuple of
    them). OPEN: a type parameter inside a non-storage form, decided per
    instantiation exactly as its closed twin (`opt_val_or_ptr_t<T>`).
    OPEN_BARE: a bare type parameter (`val_or_ref_t<U>`), which cannot
    hand back a pointer form. BY_VALUE: returned by value in a form other
    than its storage (a view, a `@dynamic` protocol), or a union with a
    value arm, whose def form does not build yet."""
    STORAGE = "storage"
    BORROW = "borrow"
    OPEN = "open"
    OPEN_BARE = "open_bare"
    BY_VALUE = "by_value"


def callable_result_form(ret: 'TpyType') -> CallableResultForm:
    """The one derivation of a callable's (or a closure's) result form from
    its declared return `ret`, read as a def's (`make_ref`)."""
    peeled = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(ret)))
    if is_void_like_type(peeled):
        return CallableResultForm.STORAGE
    if is_open_type_param_return(ret):
        return CallableResultForm.OPEN_BARE
    contract = make_ref(ret)
    if _sync_result_is_reference(contract, None):
        return CallableResultForm.BORROW
    t = unwrap_readonly(contract)
    if returns_storage_form(contract):
        return CallableResultForm.STORAGE
    if contains_type_param(t):
        return CallableResultForm.OPEN
    if isinstance(t, OwnType):
        return CallableResultForm.STORAGE
    passing = t.return_passing()
    if passing in (ReturnPassing.POINTER, ReturnPassing.ELEMENTS):
        if _holds_mixed_borrow_union(t):
            # A union with a value arm renders `Union<Rec*, int*>` as a
            # def's return, which no `return 7` builds
            # (BUGS.md#borrow-union-result-value-literal): its storage
            # meaning stays until that form exists.
            return CallableResultForm.BY_VALUE
        return CallableResultForm.BORROW
    return CallableResultForm.BY_VALUE


def _holds_mixed_borrow_union(t: 'TpyType') -> bool:
    """Whether `t`, or a tuple / Optional element of it, is a union of a
    reference type and a value (`None` aside)."""
    u = repr_shape(unwrap_readonly(t))
    if isinstance(u, UnionType):
        return any(m.is_value_type() and not isinstance(m, NoneType)
                   for m in u.inner_types())
    if isinstance(u, (TupleType, OptionalType)):
        return any(_holds_mixed_borrow_union(m) for m in u.inner_types())
    return False


def returns_pointer_form(ret: 'TpyType') -> bool:
    """Whether a def declaring `ret` hands back a borrow in a pointer form
    (`R*`, `Union<A*, B*>`, a tuple of them) rather than a C++ reference:
    `callable_result_form` BORROW where the result is no reference."""
    return (callable_result_form(ret) is CallableResultForm.BORROW
            and not _sync_result_is_reference(make_ref(ret), None))


def bare_open_carries(ret: 'TpyType') -> bool:
    """Whether a def's or a lambda's result of type `ret` is handed back
    through a bare open result (`val_or_ref_t<U>`) as it is: anything but
    a pointer form (`returns_pointer_form`) is, and so is a borrow tuple,
    whose elements bind the element proxies (`val_or_ref<R>`,
    `TupleType.has_pointer_or_proxy_element`); an Optional or union
    pointer form (`R*`, `Union<A*, B*>`) is not."""
    if not returns_pointer_form(ret):
        return True
    t = repr_shape(unwrap_readonly(make_ref(ret)))
    return isinstance(t, TupleType) and t.has_pointer_or_proxy_element()


def result_lends(ret: 'TpyType') -> bool:
    """Whether a callable or closure declaring result `ret` hands back a
    borrow, now or at a reference instantiation (`callable_result_form`
    BORROW or OPEN)."""
    return callable_result_form(ret) in (CallableResultForm.BORROW,
                                         CallableResultForm.OPEN)


def returns_storage_form(typ: 'TpyType') -> bool:
    """Whether `to_cpp_return`'s form of `typ` is its storage form
    (`to_cpp`), read from the `return_passing` it spells and walked as
    `return_types_held_by_value` walks it: by value; a tuple (or an
    Optional one) whose every part is returned so; a pointer whose return
    render is its storage render (`Ptr[T]` is `T*` in both); an `Own`
    whatever its payload (`own_return_t<T>` is `Own[T]`'s storage form at
    every instantiation). A reference, a borrow pointer into storage of
    another form, a view or another trait is not."""
    passing = typ.return_passing()
    if passing is ReturnPassing.VALUE:
        return True
    if passing is ReturnPassing.TRAIT:
        return isinstance(unwrap_readonly(typ), OwnType)
    if passing is ReturnPassing.ELEMENTS:
        return all(returns_storage_form(part) for part in typ.inner_types())
    return (passing is ReturnPassing.POINTER
            and typ.to_cpp_return() == typ.to_cpp())


def return_types_held_by_value(typ: 'TpyType') -> Iterator['TpyType']:
    """Every class whose complete definition `to_cpp_return`'s form of `typ`
    needs, read from the `return_passing` it spells."""
    passing = typ.return_passing()
    if passing is ReturnPassing.VALUE:
        yield from types_held_by_value(typ)
    elif passing is ReturnPassing.ELEMENTS:
        for part in typ.inner_types():
            yield from return_types_held_by_value(part)


def repr_shape(typ: 'TpyType') -> 'TpyType':
    """The representation shape under every access and ownership wrapper
    (`Ref`, `readonly`, `Own`, `Send` / `Sync`), peeled in whatever order
    they were applied: whichever site wrapped first decides the order (an
    owned local's read is `Own[readonly[T | None]]`, a declared slot
    `readonly[Own[...]]`), and the shape is the same either way. Readonly
    is access, never shape: const-ness keeps reading the wrapper
    (`readonly_access`)."""
    while isinstance(typ, (RefType, ReadonlyType, OwnType, _MarkerType)):
        typ = typ.wrapped
    return typ


def _wrapped_by(typ: 'TpyType', wrapper: type) -> bool:
    """Whether a `wrapper` is among the wrappers `repr_shape` peels."""
    while isinstance(typ, (RefType, ReadonlyType, OwnType, _MarkerType)):
        if isinstance(typ, wrapper):
            return True
        typ = typ.wrapped
    return False


def is_owned_shape(typ: 'TpyType') -> bool:
    """Whether `Own` is among the wrappers `repr_shape` peels: an owned
    value, moved in or out, which no one borrows."""
    return _wrapped_by(typ, OwnType)


def readonly_access(typ: 'TpyType') -> bool:
    """Whether `readonly` is among the wrappers `repr_shape` peels, in
    whatever order they were applied: the access half beside the shape."""
    return _wrapped_by(typ, ReadonlyType)


def holds_readonly(t: 'TpyType | None') -> bool:
    """Whether a local's type says it may hold a readonly reference, in
    either spelling of a readonly Optional (`readonly[A | None]`,
    `readonly[A] | None`)."""
    return (isinstance(t, ReadonlyType)
            or (isinstance(t, OptionalType) and isinstance(t.inner, ReadonlyType)))


def readonly_object(t: 'TpyType | None') -> bool:
    """Whether a value of type `t` holds the object it refers to readonly,
    as a whole (`readonly_at` at the root): its holder never gives that
    object away, whether it owns it or not."""
    return readonly_at(t, ())


def readonly_at(t: 'TpyType | None', path: tuple = ()) -> bool:
    """Whether the part at element path `path` of a value of type `t` is
    held readonly: a `readonly` on the way down -- on the part itself or on
    an enclosing one (a readonly tuple holds every element readonly) --
    and readonly protects the part (`readonly_protects`). The holding
    wrappers (`Own`, `Ref`, Send-Sync) and an Optional are looked
    through, in either nesting (`Own[readonly[X]] | None`,
    `Own[readonly[X] | None]`); a union's part is readonly where any
    member's is. An `Own` boundary starts afresh: an outer readonly does
    not reach an `Own[X]` part, as the scalar `readonly[Own[X]]` is not
    readonly (BUGS.md#outer-readonly-over-own-not-readonly). An open type
    parameter's part is not readonly here: each instantiation of a
    generic decides its transfer as its `T` is, so `readonly[T]` moves
    where the concrete twin copies (TODO.md "Keep readonly through
    generic substitution")."""
    return t is not None and _readonly_walk(t, tuple(path), False)


def _readonly_walk(t: 'TpyType', path: tuple, held: bool) -> bool:
    while True:
        if isinstance(t, (ReadonlyType, AutoReadonlyType)):
            held = True
        elif isinstance(t, OwnType):
            held = False
        elif isinstance(t, OptionalType):
            pass
        elif not isinstance(t, (RefType, _MarkerType)):
            break
        t = t.inner if isinstance(t, OptionalType) else t.wrapped
    if isinstance(t, UnionType):
        return any(_readonly_walk(m, path, held) for m in t.inner_types())
    if path:
        part = type_component(t, path[:1]) if isinstance(t, TupleType) else None
        return part is not None and _readonly_walk(part, path[1:], held)
    return (held and not isinstance(t, TypeParamRef)
            and readonly_protects(t))


def owned_leaf_parts(t: 'TpyType | None') -> 'list[tuple]':
    """The element paths of the leaves a value of type `t` owns by its
    type: every leaf under an `Own` marker (the root's included), through
    nested tuples; `[()]` for an owned scalar, none for a borrowed one."""
    out: list[tuple] = []

    def walk(u: 'TpyType', path: tuple, owned: bool) -> None:
        while isinstance(u, (ReadonlyType, AutoReadonlyType, OwnType,
                             RefType, _MarkerType, OptionalType)):
            owned = owned or isinstance(u, OwnType)
            u = u.inner if isinstance(u, OptionalType) else u.wrapped
        if isinstance(u, TupleType):
            for i, e in enumerate(u.element_types):
                walk(e, path + (i,), owned)
        elif owned:
            out.append(path)

    if t is not None:
        walk(t, (), False)
    return out


def copied_value_type(t: 'TpyType') -> 'TpyType':
    """The type a diagnostic names for a copy of a value of type `t`: what
    the copy holds -- `A` for `Own[readonly[A]]`, `A | None` for
    `Own[readonly[A]] | None` -- not how the source holds it."""
    t = unwrap_readonly(unwrap_own(unwrap_send_sync(t)))
    if isinstance(t, OptionalType):
        return t.with_inner(unwrap_readonly(unwrap_own(t.inner)))
    return t


def readonly_transfer(t: 'TpyType | None') -> bool:
    """Whether handing on a value of type `t` whole would give away a
    readonly object: a tuple's leaves its type owns (`owned_leaf_parts`)
    are what it hands on, each readonly as `readonly_at` says -- its
    other leaves are pointers to objects it does not own; any other value
    is held readonly whole (`readonly_object`)."""
    if not isinstance(peel_slot(t) if t is not None else None, TupleType):
        return readonly_object(t)
    return any(readonly_at(t, p) for p in owned_leaf_parts(t))


def local_readonly_form(t: 'TpyType') -> 'TpyType':
    """A local's readonly Optional in the parameter's one form: a field's
    `Optional[readonly[T]]` (an assignable field over a readonly payload)
    and `readonly[T | None]` mean one thing for a local; a readonly that
    protects nothing (`Optional[readonly[int32]]`) is dropped, as at
    `readonly[int32] | None`."""
    if isinstance(t, OptionalType) and isinstance(t.inner, ReadonlyType):
        inner = canonical_readonly(t.inner)
        if not isinstance(inner, ReadonlyType):
            return OptionalType(inner)
        return ReadonlyType(OptionalType(inner.wrapped))
    return t


def owned_readonly_form(t: 'TpyType') -> 'TpyType':
    """`local_readonly_form` over the owned spellings too: an owned
    readonly Optional -- `Own[readonly[X]] | None`, `Own[readonly[X] |
    None]` -- in the one form `Own[readonly[X | None]]`, so an access check
    reads either spelling alike."""
    if isinstance(t, OptionalType) and isinstance(t.inner, OwnType):
        held = local_readonly_form(t.with_inner(t.inner.wrapped))
        return OwnType(held) if isinstance(held, ReadonlyType) else t
    if isinstance(t, OwnType) and isinstance(t.wrapped, OptionalType):
        held = local_readonly_form(t.wrapped)
        return OwnType(held) if held is not t.wrapped else t
    return local_readonly_form(t)


def readonly_spelling(t: 'TpyType') -> str:
    """`t` spelled readonly as a user writes it, in a spelling that binds:
    `readonly[A] | None` for a reference Optional, `Span[readonly[T]]` for a
    span (its readonly is its element's, which `readonly[...]` does not
    reach), a tuple holding a span readonly per element, `readonly[T]`
    otherwise (`t` readonly or not)."""
    t = unwrap_readonly(t)
    if isinstance(t, OptionalType) and not t.is_value_type():
        return f"readonly[{_readonly_parts_dropped(t.inner)}] | None"
    if _is_span_type(t):
        return str(make_span(unwrap_readonly(t.type_args[0]),
                             is_readonly=True))
    if isinstance(t, TupleType) and holds_span(t):
        return "tuple[" + ", ".join(
            readonly_spelling(e) if readonly_protects(e) or holds_span(e)
            else str(e) for e in t.element_types) + "]"
    return f"readonly[{_readonly_parts_dropped(t)}]"


def holds_span(t: 'TpyType') -> bool:
    """Whether `t` is a span or a tuple holding one at any depth: its
    readonly is its element's, which `readonly[...]` does not reach."""
    t = unwrap_readonly(t)
    return _is_span_type(t) or (isinstance(t, TupleType)
                                and any(holds_span(e)
                                        for e in t.element_types))


def nested_reference_tuple(t: 'TpyType') -> bool:
    """Whether `t` (or its Optional payload) is a tuple with a tuple
    element holding a reference: a local of it does not lower from a
    readonly value."""
    t = unwrap_readonly(t)
    if isinstance(t, OptionalType):
        t = unwrap_readonly(t.inner)
    return isinstance(t, TupleType) and any(
        isinstance(unwrap_readonly(e), TupleType) and readonly_protects(e)
        for e in t.element_types)


def _readonly_parts_dropped(t: 'TpyType') -> 'TpyType':
    """`t` with no readonly on a tuple element, which a readonly around the
    whole spells already."""
    t = unwrap_readonly(t)
    if isinstance(t, TupleType):
        return TupleType(tuple(_readonly_parts_dropped(e)
                               for e in t.element_types))
    if isinstance(t, OptionalType):
        return OptionalType(_readonly_parts_dropped(t.inner))
    return t


def pointer_repr_optional(typ: 'TpyType | None') -> 'OptionalType | None':
    """The pointer-repr Optional (`T*` at a borrow, `std::optional<T>` in
    storage) `typ` has the shape of (`repr_shape`), or None. An `Own` among
    the wrappers selects the storage form (`Own[T | None]` is
    `std::optional<T>` at a parameter and a return), so an owned Optional is
    not one."""
    if not isinstance(typ, TpyType) or _wrapped_by(typ, OwnType):
        return None
    shape = repr_shape(typ)
    return (shape if isinstance(shape, OptionalType) and shape.uses_pointer_repr()
            else None)


def is_lent_optional(declared: 'TpyType | None') -> bool:
    """Whether a parameter declared `declared` holds an Optional class by
    pointer wherever its payload is a class; a parameter `T` at `T = A |
    None` holds the stored form."""
    return pointer_repr_optional(declared) is not None


def by_value_optional_payload(typ: 'TpyType | None') -> 'TpyType | None':
    """The payload a by-value Optional (`std::optional<T>`) holds, or None
    for any other type."""
    if not isinstance(typ, TpyType):
        return None
    u = unwrap_readonly(typ)
    if isinstance(u, OptionalType) and not u.uses_pointer_repr():
        return unwrap_readonly(u.inner)
    return None


def optional_payloads(held: TpyType, wanted: TpyType
                      ) -> tuple[TpyType, TpyType]:
    """The types a conversion of a value held as `held` to `wanted` is
    ranked by: the payloads of two by-value Optionals, whose None converts
    free; any other pair as it is."""
    a, b = by_value_optional_payload(held), by_value_optional_payload(wanted)
    return (held, wanted) if a is None or b is None else (a, b)


def union_borrow_form(typ: 'TpyType | None') -> 'UnionType | None':
    """The union `typ` has the shape of (`repr_shape`) when a borrow holder
    renders it in a borrow form distinct from its storage form
    (`::tpy::Union<A*, B*>` beside `::tpy::Union<A, B>`), or None. Which of
    its members that form holds by pointer is `UnionType.member_is_pointer`.
    A recursive-union alias uses a wrapper struct, a value type, so it has
    none; an owned union (`Own[A | B]`) is the storage form."""
    if not isinstance(typ, TpyType) or _wrapped_by(typ, OwnType):
        return None
    shape = repr_shape(typ)
    return (shape if isinstance(shape, UnionType) and shape._uses_pointer_repr()
            and not shape.needs_wrapper() else None)


def pointer_param_form(typ: 'TpyType | None') -> bool:
    """Whether a parameter of `typ` takes another form of it than the
    storage form (`std::optional<F>`, `::tpy::Union<A, B>`) a container
    holds its elements in: the pointer of a pointer-repr Optional, the
    pointer variant of a union (`union_borrow_form`)."""
    return (pointer_repr_optional(typ) is not None
            or union_borrow_form(typ) is not None)


class MarkerAssertionError(Exception):
    """A Send[T] / Sync[T] static assertion failed at canonicalization time.

    Callers holding a source location convert it to ParseError/SemanticError.
    `trait_failed`: the trait does not hold for the type (else the marker is
    refused over this kind of type, `Fn`).
    """

    def __init__(self, message: str, trait_failed: bool = False) -> None:
        super().__init__(message)
        self.trait_failed = trait_failed


@dataclass(frozen=True)
class _MarkerType(TpyType):
    """Base for the Send[T] / Sync[T] marker wrappers.

    Sema-only: the C++ representation is identical to the wrapped type, so
    every emission method delegates. A marker persists after resolution only
    when the trait is a per-value property the type can't answer statically
    (erased Callable / @dynamic protocols, unsubstituted type params); for
    everything else make_send_marker / make_sync_marker check the assertion
    and erase the wrapper at resolve time.
    """
    wrapped: TpyType

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        return self.wrapped.to_cpp()

    def to_cpp_tag(self) -> str:
        return self.wrapped.to_cpp_tag()

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def needs_wrapper(self) -> bool:
        return self.wrapped.needs_wrapper()

    def to_cpp_param_type(self) -> str:
        return self.wrapped.to_cpp_param_type()

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        return self.wrapped.param_passing(signature_const)

    def held_by_value(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def param_decl_cpp(self, const: bool = False) -> str:
        return self.wrapped.param_decl_cpp(const)

    def to_cpp_return(self) -> str:
        return self.wrapped.to_cpp_return()

    def to_cpp_return_const(self) -> str:
        return self.wrapped.to_cpp_return_const()

    def return_passing(self) -> ReturnPassing:
        return self.wrapped.return_passing()

    def to_cpp_stored(self) -> str:
        return self.wrapped.to_cpp_stored()

    def stored_form_differs(self) -> bool:
        return self.wrapped.stored_form_differs()

    def is_ref_param(self) -> bool:
        return self.wrapped.is_ref_param()

    def param_needs_copy_for_reassign(self) -> bool:
        return self.wrapped.param_needs_copy_for_reassign()

    def get_element_type(self) -> Optional['TpyType']:
        return self.wrapped.get_element_type()

    def is_movable(self) -> bool:
        return self.wrapped.is_movable()

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)


@dataclass(frozen=True)
class SendType(_MarkerType):
    """Send[T]: asserts values entering this slot are Send."""

    def is_send(self) -> bool:
        return True

    def is_sync(self) -> bool:
        return self.wrapped.is_sync()

    def __str__(self) -> str:
        return f"Send[{self.wrapped}]"

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        # Structural: a rewrite that is no substitution (a bound attached, a
        # placeholder promoted) may run before the wrapped records are
        # solved, so it asks no trait; a substitution re-canonicalizes
        # (`substitute_inner_types`).
        return SendType(types[0])


@dataclass(frozen=True)
class SyncType(_MarkerType):
    """Sync[T]: asserts values entering this slot are Sync."""

    def is_send(self) -> bool:
        return self.wrapped.is_send()

    def is_sync(self) -> bool:
        return True

    def __str__(self) -> str:
        return f"Sync[{self.wrapped}]"

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return SyncType(types[0])


def substitute_inner_types(typ: 'TpyType',
                           fn: Callable[['TpyType'], 'TpyType']) -> 'TpyType':
    """`typ.map_inner_types(fn)` for a substitution step `fn` (a type
    parameter or `Self` replaced): a Send / Sync marker whose wrapped type
    changes is canonicalized again, as `Send[X]` is where it is written --
    erased when the substituted type has the trait. Lenient: with no
    diagnostic channel here, a failed assertion keeps the wrapper, and
    conversion-site checks reject every incoming value instead.

    While records are registered and not solved yet (`facts.records_unsolved`:
    a module's shape step, whose cycle detection substitutes record fields,
    or a builder expansion's group, whose constructor synthesis expands a
    recursive alias over its own records) the rebuild is structural, as every
    other marker rebuild there is: no trait is asked before the records are
    solved."""
    if isinstance(typ, _MarkerType):
        inner = fn(typ.wrapped)
        if inner is typ.wrapped:
            return typ
        if records_unsolved():
            return typ.with_inner_types((inner,))
        if isinstance(typ, SendType):
            return make_send_marker(inner, lenient=True)
        return make_sync_marker(inner, lenient=True)
    return typ.map_inner_types(fn)


def unwrap_send_sync(typ: 'TpyType') -> 'TpyType':
    """Strip Send[T] / Sync[T] marker wrappers (canonically outermost)."""
    while isinstance(typ, _MarkerType):
        typ = typ.wrapped
    return typ


def callable_part(typ: 'TpyType') -> 'TpyType':
    """The callable a slot of type `typ` takes a callable argument as:
    wrappers that leave its shape alone peeled -- a Send / Sync marker,
    which constrains only the conversion, an `Own` at a consuming slot,
    and one `Optional`, whose inner callable a lambda or a function
    reference meets before coercing into the optional slot. Not peeled:
    `Send[Callable] | None`, whose marker sits inside the Optional (TODO.md
    "Optional-`Callable` param: excluded shapes", item (c)). A top-level
    `readonly[...]` is peeled, under a marker too: it protects nothing over
    a callable."""
    typ = unwrap_own(unwrap_send_sync(_peel_marked_access(typ, False)[0]))
    if isinstance(typ, OptionalType):
        typ = typ.inner
    return unwrap_own(typ)


def _marker_persists(t: 'TpyType') -> bool:
    """Whether Send/Sync-ness of `t` is a per-value property (erased impl
    or unsubstituted type param) rather than a static type-level fact."""
    base = t
    while isinstance(base, (ReadonlyType, OwnType, RefType, _MarkerType)):
        base = base.wrapped
    if isinstance(base, CallableType) and not base.is_template:
        return True
    if is_dyn_protocol(base):
        return True
    if isinstance(base, TypeParamRef):
        return True
    # A `_` at any depth is asked once its declaration's value fills it
    # (`TypeOps.fill_type_holes`), as a type parameter is once substituted.
    return contains_hole(base)


def _make_marker(inner: 'TpyType', trait: str, *, lenient: bool,
                 assume_holds: bool = False) -> 'TpyType':
    """Shared canonicalization for Send[inner] / Sync[inner].

    - distributes over unions and optionals (None stays unwrapped)
    - idempotent; both markers stack with Send canonically outermost
    - persistent for erased/type-param inner (assertion fires per value at
      conversion sites)
    - otherwise a static assertion: returns inner when the trait holds,
      raises MarkerAssertionError when not (lenient callers keep the
      wrapper instead, so conversion sites reject every incoming value);
      `assume_holds` asks no trait and takes it as holding
    """
    is_send_marker = trait == "Send"
    if isinstance(inner, OptionalType):
        return inner.with_inner(_make_marker(
            inner.inner, trait, lenient=lenient, assume_holds=assume_holds))
    if isinstance(inner, UnionType):
        return make_union(*(
            m if isinstance(m, VoidType) else _make_marker(
                m, trait, lenient=lenient, assume_holds=assume_holds)
            for m in inner.members
        ))
    if isinstance(inner, CallableType) and inner.is_template and assume_holds:
        # Refused where the assertion is asked.
        return SendType(inner) if is_send_marker else SyncType(inner)
    if isinstance(inner, CallableType) and inner.is_template:
        raise MarkerAssertionError(
            f"{trait}[Fn[...]] is not supported -- Fn lowers to a template "
            f"parameter; constrain it with a generic bound instead "
            f"(e.g. `def f[F: {trait}](fn: F)`)"
        )
    if is_send_marker:
        if isinstance(inner, SendType):
            return inner
        if isinstance(inner, SyncType):
            return SendType(inner)
    else:
        if isinstance(inner, SyncType):
            return inner
        if isinstance(inner, SendType):
            # Canonical order: Send outermost (Sync[Send[T]] -> Send[Sync[T]])
            return SendType(_make_marker(inner.wrapped, "Sync", lenient=lenient,
                                         assume_holds=assume_holds))
    if _marker_persists(inner):
        return SendType(inner) if is_send_marker else SyncType(inner)
    holds = assume_holds or (inner.is_send() if is_send_marker
                             else inner.is_sync())
    if holds:
        return inner
    if lenient:
        return SendType(inner) if is_send_marker else SyncType(inner)
    raise MarkerAssertionError(
        f"`{trait}[{inner}]`: '{inner}' is not {trait}", trait_failed=True
    )


@dataclass(frozen=True)
class FrameSlot:
    """One captured-state slot of a FrameType.

    `send`/`sync` are the slot's storage-shape-aware traits -- a borrow-form
    slot (T&, raw pointer, view of caller storage) is non-Send regardless of
    T; an owned slot follows T's own traits. `type` is kept so diagnostics
    can name the offending slot; it may be None for synthesized slots.
    """
    name: str
    send: bool
    sync: bool
    type: Optional['TpyType'] = None


@dataclass(frozen=True)
class FrameType(TpyType):
    """Captured-state structural form behind coroutines, generators,
    lambdas, and nested closures (docs/SEND_SYNC_DESIGN.md OQ3).

    Internal to sema -- never written by users and never emitted; the C++
    shape is the codegen frame struct / lambda capture. Slots reflect the
    storage form actually emitted, conservatively: any captured state that
    sema cannot classify sets `unclassified`, which forces non-Send and
    non-Sync (relaxations are individual, tested decisions).

    Sub-frames (awaited coroutines, delegated generators) are not slots
    here; they live as FunctionInfo.frame_subframes and are ANDed in by
    sema/frame_traits.py's recursive walk.
    """
    slots: tuple[FrameSlot, ...]
    kind: str  # "coroutine" | "generator" | "closure"
    unclassified: bool = False

    def drop_runs_user_code(self) -> bool:
        return True

    def is_send(self) -> bool:
        return not self.unclassified and all(s.send for s in self.slots)

    def is_sync(self) -> bool:
        return not self.unclassified and all(s.sync for s in self.slots)

    def is_value_type(self) -> bool:
        return False

    def to_cpp(self) -> str:
        raise RuntimeError("FrameType has no C++ spelling; it mirrors the "
                           "codegen-emitted frame struct")

    def __str__(self) -> str:
        return f"<{self.kind} frame: {len(self.slots)} slots>"


def make_send_marker(inner: 'TpyType', *, lenient: bool = False,
                     assume_holds: bool = False) -> 'TpyType':
    """Canonicalize Send[inner]; see _make_marker."""
    return _make_marker(inner, "Send", lenient=lenient,
                        assume_holds=assume_holds)


def make_sync_marker(inner: 'TpyType', *, lenient: bool = False,
                     assume_holds: bool = False) -> 'TpyType':
    """Canonicalize Sync[inner]; see _make_marker."""
    return _make_marker(inner, "Sync", lenient=lenient,
                        assume_holds=assume_holds)


@dataclass(frozen=True)
class RefType(TpyType):
    """Borrowed reference to T.

    Auto-inserted by sema for non-value types at function param/return
    boundaries and iterator element positions. The user never writes this.

    Ref[T] is the internal semantic fact that a value is borrowed, not owned.
    Codegen lowers it differently depending on context:
    - Function param/return: T& (or trait-based for generics)
    - Storage in std::expected / iterators: val_or_ref<T>
    """
    wrapped: TpyType

    def _open_param(self) -> 'TypeParamRef | None':
        # A `Send[T]` / `Sync[T]` marker is no further form: the borrow of
        # its `T` is the trait's, as of a bare `T`.
        return open_type_param(self.wrapped, through_readonly=False,
                               int_kind=True)

    def drop_runs_user_code(self) -> bool:
        return False

    def to_cpp(self) -> str:
        if (tp := self._open_param()) is not None:
            return tp.to_cpp_return()
        return f"{self.wrapped.to_cpp()}&"

    def to_cpp_return(self) -> str:
        if self.return_passing() is not ReturnPassing.REFERENCE:
            return (self._open_param() or self.wrapped).to_cpp_return()
        return f"{self.wrapped.to_cpp()}&"

    def to_cpp_return_const(self) -> str:
        if self.return_passing() is not ReturnPassing.REFERENCE:
            return (self._open_param() or self.wrapped).to_cpp_return_const()
        return f"const {self.wrapped.to_cpp()}&"

    def return_passing(self) -> ReturnPassing:
        # `to_cpp`'s form: a generic `T` keeps its own return trait.
        if (tp := self._open_param()) is not None:
            return tp.return_passing()
        return ReturnPassing.REFERENCE

    def to_cpp_param_type(self) -> str:
        if (tp := self._open_param()) is not None:
            return f"::tpy::param_val_or_ref_t<{tp.cpp_name}>"
        return f"{self.wrapped.to_cpp()}&"

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        if self._open_param() is not None:
            return ParamPassing.TRAIT
        return ParamPassing.CONST_REF if signature_const else ParamPassing.MUT_REF

    def held_by_value(self) -> tuple['TpyType', ...]:
        # `val_or_ref<T>` in storage.
        return ()

    def param_decl_cpp(self, const: bool = False) -> str:
        if not const:
            return self.to_cpp_param_type()
        if (tp := self._open_param()) is not None:
            # Not `const T&` -- see TypeParamRef.param_decl_cpp.
            return tp.param_decl_cpp(True)
        return f"const {self.wrapped.to_cpp()}&"

    def to_cpp_stored(self) -> str:
        """C++ type for storage in containers that cannot hold references
        (std::expected, std::optional)."""
        return f"::tpy::val_or_ref<{self.wrapped.to_cpp_tag()}>"

    def stored_form_differs(self) -> bool:
        return True

    def is_value_type(self) -> bool:
        return False

    def is_send(self) -> bool:
        return self.wrapped.is_send()

    def is_sync(self) -> bool:
        return self.wrapped.is_sync()

    def is_movable(self) -> bool:
        return self.wrapped.is_movable()

    def is_ref_param(self) -> bool:
        return True

    def param_needs_copy_for_reassign(self) -> bool:
        return False

    def get_element_type(self) -> Optional['TpyType']:
        return self.wrapped.get_element_type()

    def __str__(self) -> str:
        return f"Ref[{self.wrapped}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return make_ref(types[0])


def make_ref(t: 'TpyType') -> 'TpyType':
    """Wrap non-value types in Ref[T] to make reference semantics explicit.

    No-op for value types and types that already carry their own
    ownership/reference semantics (Own, Readonly, Optional, Union).
    TypeParamRef is always wrapped -- the C++ trait aliases handle
    value-vs-ref dispatch at template instantiation time.
    """
    t = canonical_readonly(t)
    if isinstance(t, (OwnType, RefType, ReadonlyType,
                      VoidType, NoneType, OptionalType, UnionType)):
        return t
    # AutoReadonlyType / AutoOwnType are stripped before sema normalization
    # runs, so they should never reach here. Guard defensively.
    if isinstance(t, (AutoReadonlyType, AutoOwnType)):
        return t
    # Tuples are value types but may contain non-value elements that need
    # Ref wrapping (e.g. tuple[str, Point] -> tuple[str, Ref[Point]]).
    if isinstance(t, TupleType):
        new_elems = tuple(make_ref(e) for e in t.element_types)
        if all(n is o for n, o in zip(new_elems, t.element_types)):
            return t
        return TupleType(new_elems)
    # Value types don't need Ref. TypeParamRef.is_value_type() returns
    # the right answer: False for TYPE kind (needs wrapping -- the C++ trait
    # aliases handle value-vs-ref at instantiation), True for INT kind and
    # ValueType-bounded (genuinely value types, no wrapping).
    if t.is_value_type():
        return t
    # Protocol types are abstract (Iterator[T], Iterable[T], etc.) -- they
    # don't represent concrete C++ storage, so Ref doesn't apply.  The Ref
    # belongs on the element type inside the protocol, not on the protocol.
    if is_protocol_type(t):
        return t
    return RefType(t)


def generic_opt_trait_type(t: 'TpyType | None') -> 'OptionalType | None':
    """The generic `T | None` slot type (`::tpy::opt_val_or_ptr_t<T>` in C++), or
    None. Its form is decided per instantiation, so neither the pointer
    compare nor `has_value()` is spellable in the template -- reads of such a
    binding go through the runtime's form-neutral helpers.

    The SPELLING question of a parameter or a result: it is spelled through
    the trait, a `ValueType`-bounded `T` included. A local or frame field
    is a trait-form local only where the form varies (`trait_form_local`);
    a `ValueType`-bounded `T`'s is `std::optional<T>` at every
    instantiation, so its local is the plain value Optional, bound by the
    concrete twin's rows."""
    if not isinstance(t, TpyType):
        return None
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if isinstance(t, OptionalType) and t.uses_generic_param_trait():
        return t
    return None


def trait_form_local(t: 'TpyType | None') -> 'OptionalType | None':
    """The generic `T | None` a local or frame field of type `t` holds in
    its trait form (`opt_val_or_ptr_t<T>`), or None: only where the form
    varies (`OptionalType.trait_form_varies`). The one question every
    binding row, slot and frame layout of a local asks."""
    opt = generic_opt_trait_type(t)
    return opt if opt is not None and opt.trait_form_varies() else None


def opt_trait_form_differs(arg: 'TpyType') -> bool:
    """Whether, at type argument `arg`, a generic `T | None` slot's trait form
    (`generic_opt_trait_type`) differs from its concrete twin's `arg | None`.

    A temporary, safe-not-precise guard (BUGS.md#runtime-value-type-disagrees).
    The trait is `std::optional<X>` where the runtime's `is_value_type<X>`
    holds and `X*` elsewhere; the twin is the compiler's Optional of `arg`.
    They part where the two value-nesses disagree -- a callable, `Any`,
    `Ptr`, a union of values and a recursive alias of values (`type PTree[T]
    = T | Ptr[PTree[T]]`) are values here and reference types there (the
    runtime's `::tpy::Union` and alias wrapper are never values) -- and where
    the twin is neither form: `None | None` is None (the trait's an engaged
    optional), an Optional flattens (`(X | None) | None`, a union holding
    None as `A | B | None`), and a tuple
    holding a reference (an Optional or union of one included) returns its
    borrow tuple (`std::tuple<C*, int32_t>`) where the trait copies the
    storage tuple. A union or recursive alias holding a reference (`C | D`,
    `type Tree = int32 | list[Tree]`), a class, a container, a `@dynamic`
    protocol and a tuple of values agree: both sides take the pointer. It
    mirrors those rows until the two value-nesses are one."""
    while True:
        bare = unwrap_qualifiers(arg)
        if bare is arg:
            break
        arg = bare
    if isinstance(arg, (CallableType, AnyType, NoneType, PtrType,
                        OptionalType)):
        return True
    if isinstance(arg, ConcreteFrameType):
        # A generator or coroutine object has no spelling a template
        # argument takes (BUGS.md#generator-at-protocol-bounded-type-param-ice).
        return True
    if opt_payload_collapses(arg):
        return True
    if isinstance(arg, (UnionType, RecursiveAliasInstanceType)):
        return arg.is_value_type()
    return isinstance(arg, TupleType) and contains_reference_type(arg)


class TwinSlot(Enum):
    """A position of a generic signature where `T` takes a form
    (`twin_form_cpp`)."""
    PARAM = "param"                  # `x: T`
    READ_PARAM = "read_param"        # `x: readonly[T]` (and `@pure`)
    RESULT = "result"                # `-> T`
    TUPLE_ELEMENT = "tuple_element"  # `T` as an element of a tuple param / result


def twin_form_cpp(arg: 'TpyType', slot: TwinSlot) -> str:
    """THE C++ form the concrete twin spells for type argument `arg` at
    `slot`: what `def c(x: X) -> X` (or its `readonly[X]` / `tuple[X, ...]`
    sibling) prints for `X = arg`. It normalizes `arg` as sema normalizes a
    declared parameter or return (`canonical_readonly`, `make_ref`, `-> None`
    as `void`) and asks the same renderers the signature does, so it adds no
    spelling of its own. The runtime mirror is `tpy::detail::lent<T>`
    (type_traits.hpp); tests/test_runtime_form_parity.py holds the two
    together. Which families the slot traits already take this form for is
    `SWITCHED_FAMILIES`."""
    if slot is TwinSlot.RESULT:
        if isinstance(unwrap_qualifiers(arg), (NoneType, VoidType)):
            return VOID.to_cpp_return()
        return make_ref(canonical_readonly(arg)).to_cpp_return()
    if slot is TwinSlot.TUPLE_ELEMENT:
        tup = make_ref(canonical_readonly(TupleType((arg,))))
        assert isinstance(tup, TupleType)
        return tup._element_to_cpp_param(tup.element_types[0], const=False)
    if slot is TwinSlot.READ_PARAM:
        arg = make_readonly(arg)
    return make_ref(canonical_readonly(arg)).to_cpp_param_type()


class LentFamily(Enum):
    """A family of type arguments whose concrete twin lends a form of its
    own (`twin_form_cpp`) where the runtime's slot traits held the storage
    form. Each family switches the traits to the twin's form as a whole."""
    # `X | None` over a reference `X`: the twin lends `X*`.
    OPTIONAL_REFERENCE = "optional_reference"
    # A union holding a reference: the twin lends the union of member pointers.
    REFERENCE_UNION = "reference_union"
    # A tuple holding a reference whose other elements the twin's borrow
    # tuple holds without a copy (a bufferless scalar, an owned element).
    REFERENCE_TUPLE = "reference_tuple"
    # Everything else -- a value, a reference leaf (a recursive alias's
    # wrapper among them), a view (`str`, `str | None`), a tuple with an
    # element the twin copies (`tuple[Rec, str]`), a Callable (its values
    # keep their lending forms) -- is not switched as a family.
    OTHER = "other"


# The families whose slot traits (`param_val_or_ref_t`, `val_or_ref_t`,
# `val_or_ptr_t`, `param_val_or_cref_t`) read `detail::lent`, the twin's
# form; every other family's traits hold the storage form.
# tests/test_runtime_form_parity.py pins the runtime rows to this table.
SWITCHED_FAMILIES: frozenset[LentFamily] = frozenset()


def _holds_callable(t: 'TpyType') -> bool:
    bare = unwrap_qualifiers(t)
    if isinstance(bare, CallableType):
        return True
    return any(_holds_callable(inner) for inner in bare.inner_types())


def _tuple_element_lent(e: 'TpyType') -> bool:
    """Whether the twin's borrow tuple holds element `e` without a copy of
    its own: a borrow (`TupleType.element_borrows`), an owned element, or a
    fixed-width scalar -- not an `int`, whose limbs the borrow tuple copies,
    nor a `str` (`BUGS.md#tuple-param-copies-str-element`)."""
    if isinstance(e, OwnType):
        return True
    bare = unwrap_qualifiers(e)
    if isinstance(bare, TupleType):
        return all(_tuple_element_lent(x) for x in bare.element_types)
    if TupleType.element_borrows(bare):
        return True
    return is_bufferless_scalar(bare) and not _is_big_int_type(bare)


def lent_family(arg: 'TpyType') -> LentFamily:
    """The lent-form family of type argument `arg` (`LentFamily`), read off
    the renderers' own facts: an `Own[X]` argument is owned, never lent."""
    if isinstance(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(arg))),
                  OwnType):
        return LentFamily.OTHER
    bare = unwrap_qualifiers(arg)
    if _holds_callable(bare):
        return LentFamily.OTHER
    if isinstance(bare, OptionalType):
        return (LentFamily.OPTIONAL_REFERENCE
                if bare.value_form() is ValueForm.PTR_OPTIONAL
                else LentFamily.OTHER)
    if isinstance(bare, UnionType):
        # A recursive alias is a class of its own (its wrapper struct).
        return (LentFamily.OTHER if bare.is_value_type() or bare.needs_wrapper()
                else LentFamily.REFERENCE_UNION)
    if (isinstance(bare, TupleType) and contains_reference_type(bare)
            and all(_tuple_element_lent(e) for e in bare.element_types)):
        return LentFamily.REFERENCE_TUPLE
    return LentFamily.OTHER


def slot_optional(t: 'TpyType | None') -> 'OptionalType | None':
    """The Optional a slot of type `t` holds, through its qualifiers and
    borrow marker, or None."""
    if not isinstance(t, TpyType):
        return None
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    return t if isinstance(t, OptionalType) else None


def unit_opt_instantiation(t: 'TpyType | None') -> 'OptionalType | None':
    """`None | None` -- a generic `T | None` slot instantiated at `T = None`,
    or None. It cannot be written by hand (`None | None` IS `None`), so it
    reaches a slot only through that substitution. `std::optional<
    std::monostate>`: a value-repr Optional over the unit type, so its
    capture and its reads are the value form's, exactly like the fixed-int
    instantiation beside it."""
    opt = slot_optional(t)
    return opt if opt is not None and isinstance(opt.inner, NoneType) else None


def opt_payload_collapses(arg: 'TpyType') -> bool:
    """Whether `arg | None` is not an Optional of `arg`: `None | None` is
    None and an Optional flattens (`(X | None) | None`, `A | B | None`), so
    a storage `T | None` at `T = arg` cannot tell its None from the
    payload's."""
    arg = unwrap_qualifiers(arg)
    if isinstance(arg, (NoneType, OptionalType)):
        return True
    return isinstance(arg, UnionType) and any(
        isinstance(unwrap_qualifiers(m), NoneType) for m in arg.members)


def generic_opt_trait_cpp(t: 'TpyType | None', const: bool,
                          targ_cpp: 'str | None' = None) -> 'str | None':
    """The C++ spelling of a slot holding generic `T | None` `t` in its
    trait form, const where the slot is (`opt_val_or_cptr_t<T>`); None for
    any other type. The one spelling every declaration, field and
    conversion of a trait-form slot takes."""
    opt = generic_opt_trait_type(t)
    if opt is None:
        return None
    if targ_cpp is not None:
        # At a call's emitted template argument for the payload's `T`.
        return opt._generic_param_trait_cpp(const, targ_cpp)
    return opt.to_cpp_return_const() if const else opt.to_cpp_return()


def open_none_type(t: 'TpyType | None') -> 'OptionalType | None':
    """The Optional a slot of type `t` holds where its C++ type depends on
    an open type parameter -- a generic `T | None` (`generic_opt_trait_type`)
    or an owned one (`Own[T | None]`, `Own[T] | None`) -- or None. Its None
    is `none_of<Slot>()` and its None test `opt_has_value`, which answer
    for whichever C++ type the instantiation gives the slot."""
    opt = generic_opt_trait_type(t)
    if opt is not None:
        return opt
    if not isinstance(t, TpyType):
        return None
    bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if isinstance(bare, OwnType):
        bare = unwrap_readonly(unwrap_send_sync(bare.wrapped))
        return bare if generic_opt_trait_type(bare) is not None else None
    if (isinstance(bare, OptionalType)
            and (own := unwrap_optional_own(bare)) is not None
            and open_type_param(own.wrapped) is not None):
        return bare
    return None


def none_of_cpp(slot_cpp: str) -> str:
    """None in a slot declared `slot_cpp` whose C++ type depends on a type
    parameter: the runtime's `none_of`, which answers for every form the
    slot takes (the empty Optional, the null pointer, a union's None
    member). The one spelling of an open slot's None."""
    return f"::tpy::none_of<{slot_cpp}>()"


def open_none_test_pieces(negate: bool) -> tuple[str, str]:
    """The None test of an open value (`open_none_type`), as the text
    around its operand: `opt_has_value`, the runtime's form-neutral
    reader; `negate` tests `is None`. The one spelling of that test."""
    return ("!" if negate else "") + "::tpy::opt_has_value(", ")"


def opt_has_value_cpp(operand: str, *, negate: bool = False) -> str:
    """`operand is not None` (`is None` with `negate`) on a value whose C++
    type depends on a type parameter (`open_none_test_pieces`)."""
    pre, suf = open_none_test_pieces(negate)
    return f"{pre}{operand}{suf}"


def generic_opt_fresh_slot_cpp(t: 'TpyType | None', *,
                               constructed: bool) -> 'str | None':
    """The payload spelling of the storage a fresh value written to a slot
    of generic `T | None` `t` lands in (`std::optional<payload>`), None for
    any other type: the payload's own storage where the slot is
    constructed from the value, else the form that holds it only at a
    reference instantiation (`opt_fresh_slot_t`). A readonly payload's
    storage holds a mutable object, as `storage_t` does."""
    opt = generic_opt_trait_type(t)
    if opt is None:
        return None
    tag = unwrap_readonly(unwrap_ref_type(opt.inner)).to_cpp_tag()
    return (f"::tpy::storage_t<{tag}>" if constructed
            else f"::tpy::opt_fresh_slot_t<{tag}>")


def open_type_param(t: 'TpyType | None', *, through_readonly: bool = True,
                    int_kind: bool = False) -> 'TypeParamRef | None':
    """The open type parameter `t` names bare, through the Send / Sync,
    Ref and readonly qualifiers a parameter's declared type carries; None
    for anything else, `Own[T]` and `T | None` included.
    `through_readonly`: False for a reader whose form keeps the const (a
    `readonly[T]` there is not the bare `T`); `int_kind`: an `[N: int]`
    parameter counts too."""
    peeled = ((RefType, ReadonlyType, _MarkerType) if through_readonly
              else (RefType, _MarkerType))
    bare = t
    while isinstance(bare, peeled):
        bare = bare.wrapped
    if isinstance(bare, TypeParamRef) and (
            int_kind or bare.kind is TypeParamKind.TYPE):
        return bare
    return None


def unwrap_ref_type(t: 'TpyType') -> 'TpyType':
    """Strip Ref wrapper if present, recursing into tuples."""
    if isinstance(t, RefType):
        return t.wrapped
    if isinstance(t, TupleType):
        new_elems = tuple(unwrap_ref_type(e) for e in t.element_types)
        if all(n is o for n, o in zip(new_elems, t.element_types)):
            return t
        return TupleType(new_elems)
    return t


def peel_param_wrappers(t: 'TpyType') -> 'TpyType':
    """A parameter type without its readonly, Send / Sync and reference
    wrappers. A `Send[P]` slot arrives as `Ref[Send[P]]` -- the marker is
    not canonically outermost -- so the readonly and Send / Sync wrappers
    are peeled on both sides of the Ref. An `Own` or Optional is kept."""
    return unwrap_readonly(unwrap_send_sync(unwrap_ref_type(
        unwrap_readonly(unwrap_send_sync(t)))))


def peel_slot(t: 'TpyType') -> 'TpyType':
    """The payload a slot or a leaf of type `t` holds: every `Own`,
    `readonly`, reference and Send/Sync wrapper peeled, in whatever order
    they nest (`readonly[Own[X]]` and `Own[readonly[X]]` both hold `X`)."""
    while True:
        u = unwrap_readonly(unwrap_ref_type(unwrap_own(unwrap_send_sync(t))))
        if u is t:
            return u
        t = u


def holds_result_member(local: 'TpyType | None', result: 'TpyType') -> bool:
    """Whether a local's storage is the result's own type or, at a by-value
    Optional / union result, one member's (`peel_slot` on each side): a
    finally-deferred return moves the local out after the chain and the
    final return converts it into the result. Sema stamps the deferral
    with it (`DeferredCapture`); the lowering builds what the stamp names."""
    if local is None:
        return False
    held = peel_slot(local)
    res = peel_slot(result)
    if held == res:
        return True
    if isinstance(res, OptionalType) and not res.uses_pointer_repr():
        members: 'tuple[TpyType, ...]' = (res.inner,)
    elif isinstance(res, UnionType) and res.is_value_type():
        # A union holding a reference (a recursive-alias wrapper included)
        # returns by pointer or reference, not by value.
        members = res.members
    else:
        return False
    return any(peel_slot(m) == held for m in members)


def peel_binding(t: 'TpyType') -> 'TpyType':
    """The type a BINDING of `t` holds: the transparent wrappers stripped
    (readonly, Ref, Send / Sync), then `Own` -- an `Own[T]` binding is
    by-value storage whose members read exactly like any other binding's.
    ONE definition: a receiver gate, a field-type lookup and a declaration's
    type that peel the same binding differently disagree about it."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    return t.wrapped if isinstance(t, OwnType) else t


class ResultPosition(Enum):
    SYNC_CALL = "sync_call"
    ASYNC_PAYLOAD = "async_payload"
    ERASED_CALLABLE = "erased_callable"


class ResultRepresentation(Enum):
    """Existing reader decisions, not ownership or contained-borrow facts.

    STORAGE only selects the async storage path or a negative sync-reference
    answer. It does not prove that the result is fresh or contains no borrows.
    """
    STORAGE = "storage"
    CPP_REFERENCE = "cpp_reference"
    ASYNC_POINTER = "async_pointer"
    ASYNC_TRAIT = "async_trait"
    ERASED_VOID = "erased_void"
    ERASED_DECLARED_TYPE = "erased_declared_type"
    # A yielded reference in its value wrapper (`val_or_ref<T>`): the slot
    # hands out a borrow of the live object.
    YIELD_BORROW = "yield_borrow"
    # An open `T` yielded through `yield_slot_t<T>`: a borrow or a value per
    # instantiation.
    YIELD_TRAIT = "yield_trait"
    # A tuple yielded, or an async payload held, in its result form
    # (`to_cpp_return`): each element as its own result would be, a reference
    # element as a pointer.
    RESULT_TUPLE = "result_tuple"


def dyn_protocol_borrow_result(t: 'TpyType | None') -> 'NominalType | None':
    """The @dynamic protocol of a result slot that hands it back as a
    borrow of its base (`-> P` is `P&`, `-> readonly[P]` is `const P&`),
    or None. A structural protocol result is a value (`auto`), which
    `returns_cpp_reference_shape` answers for every protocol."""
    if t is None:
        return None
    u = unwrap_readonly(unwrap_send_sync(t))
    return u if (isinstance(u, NominalType) and is_dyn_protocol(u)) else None


def returns_cpp_reference_shape(ret_type: TpyType | None) -> bool:
    """The SHAPE half of the sync call convention, callee facts aside.

    Separate from the classifier because a caller can hold only a composed
    return type -- a generic record's re-resolved signature carries the raw
    `T`, which answers False here for a substitution that is in fact a
    reference -- or asks of a type no call returns (`ReferenceType`
    conformance, an `__enter__` result). Every question about a CALL's
    result reads the classifier, which adds what only the callee answers
    (`_sync_result_is_reference`).
    """
    rt = unwrap_ref_type(ret_type)
    return (rt is not None and not rt.is_value_type()
            and not isinstance(rt, (TypeParamRef, OwnType))
            and not isinstance(repr_shape(rt), (OptionalType, UnionType))
            and not is_protocol_type(rt))


def _type_arg_own_peeled(ret_type: TpyType | None,
                         fi: FunctionInfo) -> TpyType | None:
    """A declared `Ref[T]` result instantiated at `T = Own[X]` (a container
    type argument's insertion marker, `list[Own[A]]`) is still the C++
    reference to the stored `X` (`val_or_ref_t<X>`): `make_ref` keeps an
    `Own` whole, so the substituted type would otherwise read as an owned
    result. A declared `Own[T]` (`pop`) is not a `Ref` and keeps it."""
    root_rt = unwrap_readonly(fi.root.return_type)
    if not (isinstance(root_rt, RefType)
            and isinstance(unwrap_readonly(root_rt.wrapped), TypeParamRef)):
        return ret_type
    # Only a CLASS's type parameter: a function's own (a generic method's
    # `U` included) substitutes literally, `-> T` at `T = Own[P]` handing
    # the value over.
    if (not class_type_param(fi.root, unwrap_readonly(root_rt.wrapped).name)
            or class_own_arg_is_identity(fi.root)):
        return ret_type
    rt = unwrap_readonly(ret_type)
    return rt.wrapped if isinstance(rt, OwnType) else ret_type


def class_type_param(fi: FunctionInfo, name: str) -> bool:
    """`name` is a type parameter of the class declaring method `fi`."""
    if not fi.is_method:
        return False
    if fi.owning_type_qname is None:
        # A method whose record the info does not name: the class reading.
        return True
    from tpyc.type_def_registry import get_type_def
    td = get_type_def(fi.owning_type_qname)
    rec = td.record if td is not None else None
    if rec is None:
        # A record the registry cannot name: keep the class reading.
        return True
    return name in (rec.type_params or ())


def class_own_arg_is_identity(fi: FunctionInfo) -> bool:
    """Whether the class declaring method `fi` takes an `Own[X]` type
    argument as part of its identity (`own_arg_is_identity`): its type
    parameters are open in the method's body as the method's own are."""
    if not fi.is_method or fi.owning_type_qname is None:
        return False
    return own_arg_is_identity(get_type_def(fi.owning_type_qname))


def body_open_type_params(own: 'Iterable[str]',
                          class_qname: 'str | None') -> frozenset[str]:
    """The type parameters open in a body that an instantiation may bind
    to `Own[X]`: the function's `own`, and those of the class declaring it
    (`class_qname`) where the class takes an `Own[X]` argument as its
    identity (`own_arg_is_identity`). A method re-declaring its class's
    parameter names the class's."""
    found = frozenset(own)
    if class_qname is None:
        return found
    td = get_type_def(class_qname)
    if own_arg_is_identity(td):
        found |= frozenset(td.record.type_params or ())
    return found


def _sync_result_is_reference(ret_type: TpyType | None,
                              fi: FunctionInfo | None) -> bool:
    """The sync call convention past the callee-kind exits: the type shape,
    corrected where a declared result renders otherwise. A void result is no
    reference; an open `T` under any access or marker wrapper is
    `val_or_ref_t<T>`, a reference only at some instantiations, so the
    generic body reads it as none; a `@dynamic` protocol is its base by
    reference (`P&`) except from a frame factory, whose `Cancellable[T]` /
    iterator is a fresh frame by value; a recursive wrapper union is
    `Tree&`."""
    if ret_type is None:
        return False
    peeled = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(ret_type)))
    if is_void_like_type(peeled) or isinstance(repr_shape(ret_type),
                                               TypeParamRef):
        return False
    if fi is not None and fi.callable_type is not None:
        # A std::function of an open return hands its instantiation's
        # value back as declared (`std::function<U(...)>`): by value.
        return fi.callable_type.returns_reference()
    if returns_cpp_reference_shape(ret_type):
        return True
    if dyn_protocol_borrow_result(peeled) is not None:
        return fi is None or not (fi.is_async or fi.is_generator)
    return isinstance(peeled, UnionType) and peeled.needs_wrapper()


def async_payload_cpp(ret_type: 'TpyType',
                      render: 'Callable[[TpyType], str]') -> str:
    """A coroutine declared `-> ret_type`'s Poll payload C++ type, per its ASYNC_PAYLOAD result
    classification (the slot the body's returns convert into):
    borrow-contract returns (bare reference types and pointer-repr
    Optionals) use pointer form, matching the sync `to_cpp_return`
    convention -- so the await binding aliases the source rather than
    copying. The sync dangling-return check (plus the async Own-param
    root rule) gates what may be returned as a borrow: sources root
    in caller-durable storage that outlives the frame. Generic `-> T`
    defers the split to instantiation via `val_or_ptr_t<T>` (value ->
    T, object -> T*), mirroring sync's `val_or_ref_t`; a tuple holding
    such an element is the sync tuple return's form. Pointer-variant
    Union returns share the root cause but their await-result consumer
    (frame-slot binding + isinstance narrowing) is not yet borrow-form
    aware, and recursive-union wrappers have no pointer spelling --
    both keep storage form (see BUGS.md)."""
    rt = unwrap_ref_type(ret_type)
    form = classify_result_representation(
        ret_type, position=ResultPosition.ASYNC_PAYLOAD)
    if form is ResultRepresentation.ASYNC_POINTER:
        bare = unwrap_readonly(unwrap_send_sync(rt))
        if isinstance(bare, OptionalType):
            return rt.to_cpp_return()
        const_pfx = "const " if isinstance(rt, ReadonlyType) else ""
        return f"{const_pfx}{render(bare)}*"
    if form is ResultRepresentation.RESULT_TUPLE:
        return rt.to_cpp_return()
    if form is ResultRepresentation.ASYNC_TRAIT:
        bare = unwrap_readonly(unwrap_send_sync(rt))
        if isinstance(bare, OptionalType):
            # A generic `T | None`: the sync result's trait form.
            return (bare.to_cpp_return_const()
                    if isinstance(rt, ReadonlyType) else bare.to_cpp_return())
        trait = ("val_or_cptr_t" if isinstance(rt, ReadonlyType)
                 else "val_or_ptr_t")
        return f"::tpy::{trait}<{type_arg_cpp(bare, ArgPos.FUNCTION, render)}>"
    return render(rt)


def yield_result_representation(yt: TpyType) -> 'ResultRepresentation':
    """How a generator's `__next__` hands out its element, from the declared
    yield type alone -- the frame's signature, never its body: a tuple in
    its result form (`std::tuple<T&, ...>` / `std::tuple<P*, ...>`; readonly
    peeled first, or a readonly tuple would collapse to a copying storage
    slot); a bare reference element, or an open `T`, through the borrow
    slot (`val_or_ref<T>` / `yield_slot_t<T>`, `std::optional<T&>` being
    ill-formed pre-C++26); anything else -- a value, an `Own` move, an
    Optional / union with a representation of its own -- as storage. The
    printer spells the frame's slot from this same answer."""
    bare = unwrap_ref_type(unwrap_readonly(yt))
    if isinstance(bare, TupleType):
        return ResultRepresentation.RESULT_TUPLE
    if yield_uses_borrow_slot(yt):
        return (ResultRepresentation.YIELD_TRAIT
                if isinstance(bare, TypeParamRef)
                else ResultRepresentation.YIELD_BORROW)
    return ResultRepresentation.STORAGE


def generator_slot_cpp(yt: TpyType, render: 'Callable[[TpyType], str]') -> str:
    """A generator yielding `yt`'s `__next__` element slot: both the
    `std::expected` payload and the iterator mixin's element, held as
    `yield_result_representation` says."""
    rep = yield_result_representation(yt)
    if rep is ResultRepresentation.RESULT_TUPLE:
        return yt.to_cpp_return()
    cpp = render(yt)
    if rep in (ResultRepresentation.YIELD_BORROW,
               ResultRepresentation.YIELD_TRAIT):
        return yield_borrow_slot_cpp(yt, cpp)
    return cpp


def frame_result_cpp(typ: TpyType, render: 'Callable[[TpyType], str]', *,
                     generator: bool) -> str:
    """The spelling of a resumable body's result slot of type `typ`: a
    generator's element slot, else an async payload."""
    if generator:
        return generator_slot_cpp(typ, render)
    return async_payload_cpp(typ, render)


def classify_result_representation(
        ret_type: TpyType | None, *, position: ResultPosition,
        fi: FunctionInfo | None = None) -> ResultRepresentation:
    """Read the current return convention at one specific consuming position.

    Normalization is position-specific: erasure renders the declared type
    verbatim, sync strips Ref only, and async also strips outer markers and
    readonly. Keep render-time type/permission handling at the consumer.
    A generator's yield slot is THIR's own decision
    (`thir.lower.context.yield_result_representation`).
    """
    if position is ResultPosition.ERASED_CALLABLE:
        return (ResultRepresentation.ERASED_VOID if isinstance(ret_type, VoidType)
                else ResultRepresentation.ERASED_DECLARED_TYPE)
    if position is ResultPosition.SYNC_CALL:
        if fi is None or fi.is_constructor:
            return ResultRepresentation.STORAGE
        return (ResultRepresentation.CPP_REFERENCE
                if _sync_result_is_reference(_type_arg_own_peeled(ret_type,
                                                                  fi), fi)
                else ResultRepresentation.STORAGE)
    if position is ResultPosition.ASYNC_PAYLOAD:
        rt = (unwrap_readonly(unwrap_ref_type(unwrap_send_sync(ret_type)))
              if ret_type is not None else None)
        if rt is None or isinstance(rt, (VoidType, OwnType)):
            return ResultRepresentation.STORAGE
        if isinstance(rt, TypeParamRef) and not rt.is_value_type():
            return ResultRepresentation.ASYNC_TRAIT
        # A tuple holding a borrow is the sync tuple return's form.
        if isinstance(rt, TupleType) and rt.holds_result_form_payload():
            return ResultRepresentation.RESULT_TUPLE
        if isinstance(rt, OptionalType):
            if rt.trait_form_varies():
                return ResultRepresentation.ASYNC_TRAIT
            return (ResultRepresentation.ASYNC_POINTER if rt.uses_pointer_repr()
                    else ResultRepresentation.STORAGE)
        if (isinstance(rt, UnionType) or rt.is_value_type()
                or is_protocol_type(rt) or rt.needs_wrapper()):
            return ResultRepresentation.STORAGE
        return ResultRepresentation.ASYNC_POINTER
    raise AssertionError(f"Unknown result position: {position}")


def is_open_type_param_return(ret: 'TpyType') -> bool:
    """A declared return that is a bare, still-unresolved type parameter.

    Such a return hands back whatever the substituted type's own convention
    gives -- a reference at every reference-type instantiation, a value at the
    rest -- so every reader asking "could this return borrow" must answer yes
    for it. One home for the question so the borrow-capability readers cannot
    drift apart; the RENDER reader (`call_returns_cpp_ref`) deliberately
    answers the opposite and is not one of them.
    """
    return open_type_param(ret, int_kind=True) is not None


def is_ref_type(t: 'TpyType') -> bool:
    """Return True if t is a RefType."""
    return isinstance(t, RefType)


def param_has_mutable_borrow_surface(t: 'TpyType') -> bool:
    """True when the param's C++ shape contains a non-const borrowed surface
    that mutation can flow through.

    Used by Phase-2 mutation propagation (`sema/calls.py`) to decide whether
    a callee param participates in call-edge recording, and by const-inference
    gating to decide whether a param is a candidate for the const spelling.

    Includes: ordinary non-value borrowed params (`T&`), pointer-repr
    `Optional[T]` (`T*`), and `tuple[...]` whose elements recursively expose
    a mutable borrow surface.

    Excludes: `ReadonlyType`, `Own[T]`, value-only tuples, and tuple slots
    containing `TypeParamRef` -- the last because mutation through a generic
    slot can't be statically determined and must default to mutable. Explicit
    `readonly[]` annotation remains the opt-in path for those.
    """
    if isinstance(t, ReadonlyType):
        return False
    if isinstance(t, OwnType):
        return False
    if isinstance(t, RefType):
        return param_has_mutable_borrow_surface(t.wrapped)
    if isinstance(t, OptionalType):
        return t.uses_pointer_repr()
    if isinstance(t, TupleType):
        for et in t.element_types:
            # Look through Ref/Readonly wrapping to see the slot's effective
            # shape -- tuple element types are often Ref[T] in non-value
            # contexts, and we need to detect generic-slot TypeParamRefs
            # regardless of that wrapping.
            et_inner = unwrap_readonly(unwrap_ref_type(et))
            if isinstance(et_inner, TypeParamRef):
                # Generic slot: can't reason about mutation statically.
                return False
            if param_has_mutable_borrow_surface(et):
                return True
            if not et.is_value_type() and not isinstance(et, OwnType):
                # Plain non-value borrow slot (T&) is mutable by default.
                return True
        return False
    # Top-level TypeParamRef: defer to is_value_type. Unbounded T behaves
    # as a borrow surface (call-edge recording must still happen so
    # return_borrows_from propagates through generic forwarders). Every
    # reference type is a mutable-borrow surface (is_ref_param is now just
    # `not is_value_type()`).
    return not t.is_value_type()


@dataclass(frozen=True)
class AutoReadonlyType(TpyType):
    """Type annotation for auto_readonly methods.

    auto_readonly[T] in a return type or parameter means:
    - mutable overload: strip to T        (via strip_auto_readonly)
    - const overload:   replace with readonly[T] (via apply_auto_readonly)

    Valid in return types and parameter types of auto_readonly methods,
    and as self: auto_readonly[Self] to trigger per-param cloning.
    Stripped by _clone_auto_readonly before reaching sema body analysis or codegen.
    """
    wrapped: TpyType

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        raise RuntimeError("AutoReadonlyType must be stripped before codegen")

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def __str__(self) -> str:
        return f"auto_readonly[{self.wrapped}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return AutoReadonlyType(types[0])


def strip_auto_readonly(t: 'TpyType') -> 'TpyType':
    """Replace AutoReadonlyType(X) -> X recursively (mutable overload return type)."""
    if isinstance(t, AutoReadonlyType):
        return strip_auto_readonly(t.wrapped)
    inner = t.inner_types()
    if not inner:
        return t
    new_inner = tuple(strip_auto_readonly(i) for i in inner)
    if all(n is o for n, o in zip(new_inner, inner)):
        return t
    return t.with_inner_types(new_inner)


def apply_auto_readonly(t: 'TpyType') -> 'TpyType':
    """Replace AutoReadonlyType(X) -> readonly[X] recursively (const overload return type)."""
    if isinstance(t, AutoReadonlyType):
        return ReadonlyType(apply_auto_readonly(t.wrapped))
    inner = t.inner_types()
    if not inner:
        return t
    new_inner = tuple(apply_auto_readonly(i) for i in inner)
    if all(n is o for n, o in zip(new_inner, inner)):
        return t
    return t.with_inner_types(new_inner)


# A position inside a declared result: the steps from the whole result down
# to one component, each the index of a child in `inner_types()` -- except
# under a union, whose members normalization may reorder and merge: there the
# step is the member type itself, readonly peeled. `Ref` and `readonly`
# wrappers are not steps. RESULT_ROOT is the whole result.
ComponentPath = tuple
RESULT_ROOT: ComponentPath = ()


def component_node(t: 'TpyType') -> 'TpyType':
    """`t` with the wrappers a component path does not count as steps
    peeled (`Ref`, `readonly`, `auto_readonly`, Send/Sync markers)."""
    while isinstance(t, (RefType, ReadonlyType, AutoReadonlyType)):
        t = t.wrapped
    return unwrap_send_sync(t)


def auto_readonly_components(marked: 'TpyType') -> frozenset:
    """The components of a declared result its `auto_readonly[...]` markers
    sit at: the parts whose access follows the receiver."""
    found: set = set()

    def walk(t: 'TpyType', path: tuple) -> None:
        t = unwrap_send_sync(t)
        if isinstance(t, AutoReadonlyType):
            found.add(path)
        node = component_node(t)
        for i, child in enumerate(node.inner_types()):
            step = (unwrap_readonly(strip_auto_readonly(component_node(child)))
                    if isinstance(node, UnionType) else i)
            walk(child, path + (step,))

    walk(marked, RESULT_ROOT)
    return frozenset(found)


def type_component(t: 'TpyType | None', path: ComponentPath) -> 'TpyType | None':
    """The part of `t` at `path` (wrappers kept), or None when `t` has no
    such component (a type parameter, a differently shaped slot)."""
    for step in path:
        if t is None:
            return None
        node = component_node(t)
        children = node.inner_types()
        if isinstance(node, UnionType):
            t = next((m for m in children
                      if unwrap_readonly(component_node(m)) == step), None)
        elif isinstance(step, int) and step < len(children):
            t = children[step]
        else:
            return None
    return t


def readonly_protects(t: 'TpyType') -> bool:
    """Whether `readonly[t]` protects anything: `t` holds a reference -- it
    is a reference type, a pointer-repr Optional / union, or a tuple /
    Optional / union with a member that does (the tuple is a value, but its
    record element is the object the source refers to). On a copy holding
    none (a scalar, a value record, a value-repr union, a `Ptr` or `Span`:
    readonly does not reach through a handle) it does not. A type parameter
    may be either and keeps it."""
    if isinstance(t, (ReadonlyType, AutoReadonlyType, RefType)):
        return readonly_protects(t.wrapped)
    if isinstance(t, (OwnType, VoidType)):
        return False
    if isinstance(t, TupleType):
        return any(readonly_protects(e) for e in t.element_types)
    if isinstance(t, (OptionalType, UnionType)):
        ptr = (t.uses_pointer_repr() if isinstance(t, OptionalType)
               else not t.is_value_type())
        return ptr or any(readonly_protects(m) for m in t.inner_types())
    return not t.is_value_type()


def make_readonly(t: 'TpyType') -> 'TpyType':
    """`t` as a readonly value: `readonly[t]`, or `t` itself where readonly
    protects nothing (`readonly_protects`) -- readonly on a copy is the copy.
    A tuple holding a reference stays readonly as a whole, and reading an
    element off it projects readonly onto that element. The one constructor
    of a readonly value type; a handle's referent (`Ptr[readonly[T]]`,
    `Span[readonly[T]]`) and a field's slot marker are not values and keep
    theirs."""
    if isinstance(t, ReadonlyType):
        return canonical_readonly(t)
    if isinstance(unwrap_ref_type(t), ReadonlyType):
        return t
    return ReadonlyType(t) if readonly_protects(t) else t


def canonical_readonly(t: 'TpyType') -> 'TpyType':
    """`t` with no value-level `readonly[...]` (on the whole type, on a
    tuple element) that protects nothing: a settled type -- a declared
    signature, a substituted one -- carries none."""
    if isinstance(t, ReadonlyType):
        inner = canonical_readonly(t.wrapped)
        # An owned value is its own: `readonly[T]` at `T = Own[X]` is the
        # caller's `Own[X]`, as the hand-written twin's `-> Own[X]`.
        if not readonly_protects(inner) or isinstance(inner, OwnType):
            return inner
        return t if inner is t.wrapped else ReadonlyType(inner)
    if isinstance(t, _MarkerType):
        # `readonly[Send[X]]` is spelled `Send[readonly[X]]` once the
        # marker is built: the readonly is still the whole value's.
        inner = canonical_readonly(t.wrapped)
        return t if inner is t.wrapped else t.with_inner_types((inner,))
    if isinstance(t, TupleType):
        elems = tuple(canonical_readonly(e) for e in t.element_types)
        if all(n is o for n, o in zip(elems, t.element_types)):
            return t
        return t.with_inner_types(elems)
    return t


class ReadonlyCause(Enum):
    """One reason a method is readonly, recorded at registration as the
    full set that applies (`FunctionInfo.readonly_causes`): a frozen class,
    an implicitly readonly dunder, `@pure`, a spelled `@readonly` /
    `@auto_readonly` (SPELLED), the readonly half of the mutable /
    readonly pair a property getter or a reference-returning dunder gets
    whatever is spelled (PAIR), or `self: readonly[Self]` (SELF), which
    makes the receiver alone readonly. None of them changes the declared
    return type."""
    PURE = "pure"
    FROZEN = "frozen"
    DUNDER = "dunder"
    SPELLED = "spelled"
    PAIR = "pair"
    SELF = "self"


# The order a diagnostic names why a method is readonly in: what the class
# or the decorators say before what the dunder rule implies.
READONLY_CAUSE_RANK = (ReadonlyCause.FROZEN, ReadonlyCause.PURE,
                       ReadonlyCause.SPELLED, ReadonlyCause.SELF,
                       ReadonlyCause.PAIR, ReadonlyCause.DUNDER)


def strongest_readonly_cause(causes: 'Iterable[ReadonlyCause]') -> 'ReadonlyCause | None':
    """The first of `causes` in `READONLY_CAUSE_RANK`."""
    present = set(causes)
    return next((c for c in READONLY_CAUSE_RANK if c in present), None)


def readonly_reason(name: str, causes: 'frozenset[ReadonlyCause]') -> str:
    """Why method `name` is readonly, from registration's causes
    (`strongest_readonly_cause`), for a diagnostic that names only a
    readonly-ness the user wrote."""
    why = strongest_readonly_cause(causes)
    if why in (ReadonlyCause.DUNDER, ReadonlyCause.PAIR):
        return f"{name} is implicitly readonly"
    if why is ReadonlyCause.PURE:
        return f"{name} is readonly as @pure"
    if why is ReadonlyCause.FROZEN:
        return f"{name} is readonly in a frozen class"
    return f"{name} takes a readonly receiver"


def settled_substitution(declared: 'TpyType', substituted: 'TpyType') -> 'TpyType':
    """A substitution's result with its value-level readonly settled
    (`canonical_readonly`) where the substitution changed the type
    (`readonly[T]` at `T = int32`); a type it left alone keeps its
    declared spelling."""
    return substituted if substituted == declared else canonical_readonly(substituted)


def has_auto_readonly(t: 'TpyType') -> bool:
    """Return True if t contains any AutoReadonlyType node."""
    if isinstance(t, AutoReadonlyType):
        return True
    return any(has_auto_readonly(i) for i in t.inner_types())


@dataclass(frozen=True)
class AutoOwnType(TpyType):
    """Return-type annotation for auto_own methods.

    auto_own[T] in a return type means:
    - borrowing overload: strip to T     (via strip_auto_own)
    - consuming overload: replace with Own[T] (via apply_auto_own)

    Only valid in return type annotations of methods with self: auto_own[Self].
    Stripped by registration before reaching sema body analysis or codegen.
    """
    wrapped: TpyType

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        raise RuntimeError("AutoOwnType must be stripped before codegen")

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def __str__(self) -> str:
        return f"auto_own[{self.wrapped}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return AutoOwnType(types[0])


def strip_auto_own(t: 'TpyType') -> 'TpyType':
    """Replace AutoOwnType(X) -> X recursively (borrowing overload return type)."""
    if isinstance(t, AutoOwnType):
        return strip_auto_own(t.wrapped)
    inner = t.inner_types()
    if not inner:
        return t
    new_inner = tuple(strip_auto_own(i) for i in inner)
    if all(n is o for n, o in zip(new_inner, inner)):
        return t
    return t.with_inner_types(new_inner)


def apply_auto_own(t: 'TpyType') -> 'TpyType':
    """Replace AutoOwnType(X) -> Own[X] recursively (consuming overload return type)."""
    if isinstance(t, AutoOwnType):
        return OwnType(apply_auto_own(t.wrapped))
    inner = t.inner_types()
    if not inner:
        return t
    new_inner = tuple(apply_auto_own(i) for i in inner)
    if all(n is o for n, o in zip(new_inner, inner)):
        return t
    return t.with_inner_types(new_inner)


def has_auto_own(t: 'TpyType') -> bool:
    """Return True if t contains any AutoOwnType node."""
    if isinstance(t, AutoOwnType):
        return True
    return any(has_auto_own(i) for i in t.inner_types())


@dataclass(frozen=True)
class InteriorMutableType(TpyType):
    """Parse-time marker for the reserved `unsafe_interior_mutable[T]`.

    Field registration rejects it (a `Ptr` field needs no marker: readonly
    does not reach through a pointer; the inline-field form is not
    implemented), so it never survives to codegen. A surviving node (used
    outside a field annotation) raises rather than emitting wrong C++.
    """
    wrapped: TpyType

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        raise RuntimeError(
            "unsafe_interior_mutable[...] is only valid on a class field declaration"
        )

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def __str__(self) -> str:
        return f"unsafe_interior_mutable[{self.wrapped}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return InteriorMutableType(types[0])


@dataclass(frozen=True)
class _TypeModifierWrapper(TpyType):
    """Shared boilerplate for thin annotation wrappers (Final[T], ClassVar[T]).

    These are stripped during sema; codegen never sees them. All trait
    queries pass through to the inner type. Subclasses override `__str__`
    and `with_inner_types` to round-trip the right wrapper class.
    """
    wrapped: TpyType

    def drop_runs_user_code(self) -> bool:
        return self.wrapped.drop_runs_user_code()

    def to_cpp(self) -> str:
        return self.wrapped.to_cpp()

    def is_value_type(self) -> bool:
        return self.wrapped.is_value_type()

    def is_send(self) -> bool:
        return self.wrapped.is_send()

    def is_sync(self) -> bool:
        return self.wrapped.is_sync()

    def is_movable(self) -> bool:
        return self.wrapped.is_movable()

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.wrapped,)


@dataclass(frozen=True)
class FinalType(_TypeModifierWrapper):
    """Final[T] -- immutable binding (PEP 591). Sema tracks finality via
    `is_final` on the VarDecl node and `final_globals` in SemanticContext;
    on class-body fields it routes to `RecordInfo.class_constants`.
    """
    def __str__(self) -> str:
        return f"Final[{self.wrapped}]"

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return FinalType(types[0])


def unwrap_final(typ: 'TpyType') -> 'TpyType':
    """Strip FinalType wrapper if present, returning the inner type."""
    if isinstance(typ, FinalType):
        return typ.wrapped
    return typ


class ClassConstantAnnotation(NamedTuple):
    """A class-body `Final` / `ClassVar` annotation taken apart: the type
    it declares, whether it is read-only, and whether the source wrapped
    it in `ClassVar` -- `ClassVar[Final[T]]` is a constant to a
    `@dataclass` too, a bare `Final[T]` is a field there under CPython."""
    inner: 'TpyType'
    is_final: bool
    in_class_var: bool


def try_unwrap_class_constant(typ: 'TpyType') -> 'ClassConstantAnnotation | None':
    """Recognize class-body Final/ClassVar annotations.

    Returns None when `typ` is neither a class-constant annotation. PEP 591
    treats `Final[T] = value` in a class body as implicit-ClassVar, and
    `ClassVar[Final[T]] = value` is the explicit alias.
    """
    if isinstance(typ, FinalType):
        return ClassConstantAnnotation(typ.wrapped, True, False)
    if isinstance(typ, ClassVarType):
        wrapped = typ.wrapped
        if isinstance(wrapped, FinalType):
            return ClassConstantAnnotation(wrapped.wrapped, True, True)
        return ClassConstantAnnotation(wrapped, False, True)
    return None


@dataclass(frozen=True)
class ClassVarType(_TypeModifierWrapper):
    """ClassVar[T] (PEP 526) -- class-scoped storage, not an instance field.
    Only valid in class-body annotations; v1 errors with a Phase-7 hint.
    """
    def __str__(self) -> str:
        return f"ClassVar[{self.wrapped}]"

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return ClassVarType(types[0])


# --- Type-kind predicate helpers (None-safe) ---
# Category + qname predicates go through the TypeDef registry so they keep
# working after primitive subclasses are replaced with NominalType instances.
# Structural types (None, Void, Callable, Union, Optional) use isinstance on
# the dedicated subclass.
#
# PERF TODO: the compound predicates below (is_integer_type, is_numeric_type,
# is_primitive_type, is_any_str_type, is_constexpr_eligible, ...) each chain
# 2-4 type_def_of dict lookups per call. The previous frozenset-tag form was
# one attribute read + one set lookup. Mitigation when profiling warrants:
# cache TypeDef.category on NominalType at construction (single attribute
# access), restoring the O(1) lookup cost. Orthogonal: route the coercions.py
# linear scan through a qname-indexed hash table (see resolve_coercion).


def is_any_str_type(typ: 'TpyType') -> bool:
    """Check if a type is any string type (str, String, StrView, PendingStr,
    a str `Literal`)."""
    from .type_def_registry import is_str_category
    return is_str_category(typ) or isinstance(typ, PendingStrType)


def is_integer_type(t: 'TpyType | None') -> bool:
    """True for concrete integer types (FixedInt, BigInt). Excludes literals and bool."""
    if t is None:
        return False
    from .type_def_registry import is_fixed_int_type, is_big_int_type
    return is_fixed_int_type(t) or is_big_int_type(t)


def is_any_int_type(t: 'TpyType | None') -> bool:
    """True for any integer-family type including the unresolved ones
    (IntLiteralType, an integer PendingNumType)."""
    return (is_integer_type(t) or isinstance(t, IntLiteralType)
            or (isinstance(t, PendingNumType) and not t.is_float))


def is_float_type(t: 'TpyType | None') -> bool:
    """True for concrete float types (float, float32). Excludes FloatLiteralType."""
    if t is None:
        return False
    from .type_def_registry import is_float_category
    return is_float_category(t)


def is_any_float_type(t: 'TpyType | None') -> bool:
    """True for any float-family type including the unresolved ones
    (FloatLiteralType, a float PendingNumType)."""
    return (is_float_type(t) or isinstance(t, FloatLiteralType)
            or (isinstance(t, PendingNumType) and t.is_float))


def is_numeric_type(t: 'TpyType | None') -> bool:
    """True for types that participate in arithmetic: integers + floats + bool.
    Follows Python/C++ convention where bool is an integral numeric. Excludes literals."""
    if t is None:
        return False
    from .type_def_registry import is_bool_type
    return is_integer_type(t) or is_float_type(t) or is_bool_type(t)


def is_primitive_type(t: 'TpyType | None') -> bool:
    """True for fundamental C++ scalar types: Bool, char, FixedInt, Float, float32.
    Register-sized, trivially copyable, no heap. Excludes BigInt (heap) and StrView (internal pointer)."""
    if t is None:
        return False
    from .type_def_registry import is_fixed_int_type, is_bool_type, is_char_type
    return is_fixed_int_type(t) or is_float_type(t) or is_bool_type(t) or is_char_type(t)


def is_bufferless_scalar(t: 'TpyType | None') -> bool:
    """A value no view or reference can point into: a number (literal or
    not), `bool`, `char`, enum or None, or an Optional / union of those."""
    if t is None:
        return False
    from .type_def_registry import is_char_type, is_enum_type
    t = unwrap_qualifiers(t)
    if isinstance(t, (OptionalType, UnionType)):
        return all(is_bufferless_scalar(m) for m in t.inner_types())
    if isinstance(t, LiteralType):
        t = t.base_type
    return (is_numeric_type(t) or is_char_type(t) or is_enum_type(t)
            or isinstance(t, (NoneType, IntLiteralType, FloatLiteralType)))


class Loan(Enum):
    """A tri-state loan fact; UNKNOWN is never read as NO."""
    NO = "no"
    YES = "yes"
    UNKNOWN = "unknown"

    def join(self, other: 'Loan') -> 'Loan':
        """The answer for a value made of two parts: UNKNOWN absorbs, then
        YES wins."""
        if Loan.UNKNOWN in (self, other):
            return Loan.UNKNOWN
        return Loan.YES if Loan.YES in (self, other) else Loan.NO


class Representation(Enum):
    """The shape a value has at one position, which decides what a loan
    fact is asked of: the type's own storage, or something pointing at
    storage held elsewhere."""
    # The type's own storage form, held in place: a local, a field, an
    # element, a global, a by-value parameter or return.
    STORAGE = "storage"
    # By value, a distinct view type over storage owned elsewhere.
    VIEW = "view"
    # A C++ reference or pointer to storage owned elsewhere.
    REFERENCE = "reference"
    # A template-dependent form whose shape only the instantiation knows.
    TRAIT = "trait"


def passing_representation(passing: ParamPassing) -> Representation:
    """The representation a parameter passed this way has in its body."""
    match passing:
        case ParamPassing.VALUE:
            return Representation.STORAGE
        case ParamPassing.VIEW:
            return Representation.VIEW
        case ParamPassing.TRAIT:
            return Representation.TRAIT
    return Representation.REFERENCE


def return_representation(t: TpyType) -> Representation:
    """The representation a function's result has at its return, following
    `to_cpp_return`: value types and `Own[T]` return by value, everything
    else as a reference or pointer into the callee's reach. A declared
    borrowing view (`StrView`) returns by value too, but what it returns is
    a view over storage the callee does not own."""
    t = unwrap_send_sync(unwrap_readonly(t))
    if open_type_param(t, through_readonly=False, int_kind=True) is not None or (
            isinstance(t, OwnType)
            and open_type_param(t.wrapped, through_readonly=False,
                                int_kind=True) is not None):
        return Representation.TRAIT
    if isinstance(t, OwnType):
        return Representation.STORAGE
    if isinstance(t, RefType):
        return Representation.REFERENCE
    if isinstance(t, OptionalType) and t.trait_form_varies():
        return Representation.TRAIT
    if ((isinstance(t, OptionalType) and t.uses_pointer_repr())
            or union_borrow_form(t) is not None):
        return Representation.REFERENCE
    if isinstance(t, NominalType) and (td := type_def_of(t)) is not None and td.is_borrowing_view:
        return Representation.VIEW
    if (isinstance(t, NominalType) and t.is_protocol
            and not t.is_dynamic_protocol):
        # A structural protocol result is deduced (`auto`): the callee hands
        # back the conforming value itself.
        return Representation.STORAGE
    return Representation.STORAGE if t.is_value_type() else Representation.REFERENCE


@dataclass(frozen=True)
class LoanClass:
    """What a value can do in the loan model at one representation.

    `holds`: the value holds a borrowed leaf (a view, pointer or reference).
    `lendable`: a borrow the compiler introduces (a reference parameter, an
    element or payload alias, a view) can point into its storage. An
    explicit `Ptr` taken by the program is not such a borrow; it is a value
    of its own that the loan model classifies separately."""
    holds: Loan
    lendable: Loan

    @property
    def inert(self) -> bool:
        """Proved to take no part in any loan: nothing borrowed in it,
        nothing it can lend."""
        return self.holds is Loan.NO and self.lendable is Loan.NO


_LOAN_INERT = LoanClass(Loan.NO, Loan.NO)
_LOAN_UNKNOWN = LoanClass(Loan.UNKNOWN, Loan.UNKNOWN)
_LOAN_BORROW = LoanClass(Loan.YES, Loan.UNKNOWN)
_LOAN_OWNED = LoanClass(Loan.NO, Loan.YES)

# Records whose loan class is being computed; re-entering one answers
# UNKNOWN, since a self-referential record's fields are not proved yet.
_evaluating_loan: set['NominalType'] = set()


def loan_class(t: TpyType, representation: Representation = Representation.STORAGE) -> LoanClass:
    """The loan class of a value of type `t` at `representation`.

    Sound, not complete: a family the loan model does not describe yet
    answers UNKNOWN. Aggregates are never inert even when every leaf is --
    a tuple / union / Optional parameter binds a reference to the whole,
    and a payload extraction aliases into it."""
    match representation:
        case Representation.TRAIT:
            return _LOAN_UNKNOWN
        case Representation.VIEW | Representation.REFERENCE:
            return _LOAN_BORROW
    return _storage_loan_class(t)


def is_inert_leaf(t: TpyType, representation: Representation = Representation.STORAGE) -> bool:
    """`loan_class(t, representation).inert`, answered without walking a
    record's fields: records and aggregates always lend, so only None and
    a nominal whose TypeDef is inert can be."""
    if representation is not Representation.STORAGE:
        return False
    t = _storage_subject(t)
    if isinstance(t, (NoneType, VoidType)):
        return True
    return isinstance(t, NominalType) and _inert_nominal(t)


def is_owned_leaf(t: TpyType, representation: Representation = Representation.STORAGE) -> bool:
    """`loan_class(t, representation) == LoanClass(NO, YES)` for a value that
    owns an opaque buffer (`TypeDef.owned_leaf`): only its own storage, which
    holds no borrow and which a borrow can point into."""
    if representation is not Representation.STORAGE:
        return False
    t = _storage_subject(t)
    return isinstance(t, NominalType) and not t.type_args and _owned_nominal(t)


def _storage_subject(t: TpyType) -> TpyType:
    """The type whose storage a value of `t` is: structural facts see
    through the ownership wrapper (`Own[T]` stores a T) and modifiers."""
    t = unwrap_send_sync(unwrap_readonly(t))
    while isinstance(t, (OwnType, _TypeModifierWrapper, LiteralType)):
        t = t.base_type if isinstance(t, LiteralType) else t.wrapped
        t = unwrap_send_sync(unwrap_readonly(t))
    return t


def _inert_nominal(t: 'NominalType') -> bool:
    td = type_def_of(t)
    return td is not None and (td.loan_inert or td.enum is not None)


def _owned_nominal(t: 'NominalType') -> bool:
    td = type_def_of(t)
    return td is not None and td.owned_leaf


def _storage_loan_class(t: TpyType) -> LoanClass:
    t = _storage_subject(t)
    match t:
        case NoneType() | VoidType():
            return _LOAN_INERT
        case RefType() | PtrType():
            return _LOAN_BORROW
        case TupleType():
            return _aggregate_loan_class(t.element_types)
        case OptionalType():
            return _aggregate_loan_class((t.inner,))
        case UnionType():
            return _aggregate_loan_class(tuple(m for m in t.members if not is_void_like_type(m)))
        case NominalType():
            pass
        case _:
            return _LOAN_UNKNOWN
    if _inert_nominal(t):
        return _LOAN_INERT
    td = type_def_of(t)
    if td is None:
        return _LOAN_UNKNOWN
    if td.owned_leaf and not t.type_args:
        return _LOAN_OWNED
    if td.is_borrowing_view:
        return _LOAN_BORROW
    if td.owns_elements:
        # Its elements are its own storage: it holds what they hold.
        elements = [a for a in t.type_args if isinstance(a, TpyType)]
        if not elements:
            return _LOAN_UNKNOWN
        return _aggregate_loan_class(elements)
    rec = td.record
    if rec is None or rec.is_native or t.is_protocol:
        return _LOAN_UNKNOWN
    if t in _evaluating_loan:
        # The frame that entered `t` joins every field of the cycle, so a
        # re-entry adds no loan of its own; no partial answer is kept.
        return LoanClass(Loan.NO, Loan.UNKNOWN)
    _evaluating_loan.add(t)
    try:
        holds = Loan.NO
        for sub in _fields_and_parents_under_args(rec, t.type_args):
            holds = holds.join(_storage_loan_class(sub).holds)
    finally:
        _evaluating_loan.discard(t)
    return LoanClass(holds, Loan.UNKNOWN if t.is_value_type() else Loan.YES)


def _aggregate_loan_class(parts: 'Sequence[TpyType]') -> LoanClass:
    holds = Loan.NO
    for part in parts:
        holds = holds.join(_storage_loan_class(part).holds)
    return LoanClass(holds, Loan.YES)


def certified_primitive_op(method: 'FunctionInfo | None', operands: 'Sequence[TpyType]',
                           result: TpyType, *, receiver: int = 0) -> bool:
    """Whether `method` applied to `operands` is a certified primitive
    operation: the type that declares it carries the primitive-operation
    contract (`TypeDef.primitive_ops`) and every operand and the result is
    a leaf -- inert, or owned (`is_owned_leaf`), which the operation reads
    through a borrow or builds fresh. A view of an owned leaf
    (`view_owned_leaf`) is an operand the operation reads through the borrow
    it holds; a view result, a reference operand or result, and a dunder a
    contract-less type declares -- a native generic extension included --
    are not certified. Conversions around the call are the
    caller's to refuse. `receiver` is the index of the operand bound to
    `self` (1 for a reverse operator); the others bind the declared
    parameters in order."""
    if method is None or method.owning_type_qname is None:
        return False
    td = get_type_def(method.owning_type_qname)
    if td is None or not td.primitive_ops or not _leaf_value(result):
        return False
    arguments = [i for i in range(len(operands)) if i != receiver]

    def operand_ok(index: int, t: TpyType) -> bool:
        if _leaf_value(through_view(t)):
            return True
        if not is_number_literal(t):
            return False
        # A literal converts at compile time into the type at its own
        # position: the receiver into the method's owner, an argument into
        # its declared parameter -- a leaf there, or no certificate.
        if index == receiver:
            return td.loan_inert or td.owned_leaf
        position = arguments.index(index)
        return position < len(method.params) and _leaf_value(method.params[position].type)

    return all(operand_ok(i, t) for i, t in enumerate(operands))


def certified_primitive_comparison(left: TpyType, right: TpyType) -> bool:
    """Whether a comparison sema resolves to no dunder (the derived
    `<= > >= !=`, rendered as the bare C++ operator) is a certified
    primitive operation. Either the typed operands are one leaf type whose
    TypeDef carries the primitive-operation contract, and any other operand
    is a number literal the operator converts to that type (an owned leaf
    takes only an int literal, and only when its runtime compares fixed-width
    ints); or one operand is an owned leaf whose runtime compares fixed-width
    ints (`TypeDef.compares_fixed_ints`) and the other a fixed-width int
    carrying the contract. A view operand compares as the owned leaf it
    reads (`view_owned_leaf`). Sema accepts any unresolved comparison, so its
    acceptance certifies nothing; these facts do."""
    left, right = through_view(left), through_view(right)
    typed = [t for t in (left, right) if not is_number_literal(t)]
    if not typed:
        return False
    if any(t != typed[0] for t in typed):
        return _compares_fixed_int(left, right) or _compares_fixed_int(right, left)
    td = type_def_of(typed[0])
    if td is None or not td.primitive_ops:
        return False
    if is_inert_leaf(typed[0]):
        return True
    literals = [t for t in (left, right) if is_number_literal(t)]
    return is_owned_leaf(typed[0]) and all(
        isinstance(t, IntLiteralType) and td.compares_fixed_ints for t in literals)


def _primitive_fixed_int(t: TpyType) -> bool:
    """An inert fixed-width int carrying the primitive contract."""
    return _primitive_inert(t) and int_traits_of(t) is not None


def _compares_fixed_int(owned: TpyType, fixed: TpyType) -> bool:
    return (is_primitive_owned_leaf(owned) and type_def_of(owned).compares_fixed_ints
            and _primitive_fixed_int(fixed))


def certified_primitive_conversion(source: TpyType, target: TpyType) -> bool:
    """Whether converting a `source` value to `target` is runtime code over
    leaves: both are inert or owned leaves whose TypeDefs carry the
    primitive-operation contract. The conversion reads its source; whether
    its result is a new value or aliases the source is the coercion node's
    question (`THIRCoerce.conversion_refusal`), as is which rule applies."""
    return all(_leaf_value(t) and (td := type_def_of(t)) is not None and td.primitive_ops
               for t in (source, target))


def certified_primitive_promotion(conversion: 'FunctionInfo | None', left: TpyType,
                                  right: TpyType) -> int | None:
    """Which operand (0 left, 1 right) a binary operator's promotion
    (`ResolvedBinop.promotion`) converts into the other operand's type, when
    that conversion is runtime code between leaves: an argument-less method
    of exactly one operand's type, whose TypeDef carries the
    primitive-operation contract, yielding the other operand's type, with
    both leaves primitive (`certified_primitive_conversion`). None for any
    other promotion, which stays uncertified."""
    if conversion is None or conversion.owning_type_qname is None or conversion.params:
        return None
    owner = get_type_def(conversion.owning_type_qname)
    if owner is None or not owner.primitive_ops:
        return None
    operands = (left, right)
    sides = [i for i, t in enumerate(operands) if type_def_of(t) is owner]
    if len(sides) != 1:
        return None
    side = sides[0]
    source, target = operands[side], operands[1 - side]
    if conversion.return_type != target or not certified_primitive_conversion(source, target):
        return None
    return side


def certified_primitive_subscript(receiver: TpyType, index: TpyType, result: TpyType) -> bool:
    """Whether an element read `receiver[index]` is a certified primitive
    operation: the receiver is an owned leaf whose stub's `__getitem__` is
    runtime code (`TypeDef.primitive_ops`), the index is a fixed-width int
    (or an int literal, which converts to one; the stub declares no other
    element index) and the element is an inert leaf carrying the contract
    -- a slice index or a view result is not. A view receiver is read as
    the owned leaf it views (`view_owned_leaf`)."""
    return (is_primitive_owned_leaf(through_view(receiver))
            and (isinstance(index, IntLiteralType) or _primitive_fixed_int(index))
            and _primitive_inert(result))


def is_primitive_owned_leaf(t: TpyType) -> bool:
    """An owned leaf (`is_owned_leaf`) whose TypeDef carries the
    primitive-operation contract (`TypeDef.primitive_ops`): its operators
    and element reads are the runtime's and it prints with no user method."""
    td = type_def_of(t)
    return td is not None and td.primitive_ops and is_owned_leaf(t)


def _primitive_inert(t: TpyType) -> bool:
    td = type_def_of(t)
    return td is not None and td.primitive_ops and is_inert_leaf(t)


def _leaf_value(t: TpyType) -> bool:
    return is_inert_leaf(t) or is_owned_leaf(t)


def is_number_literal(t: TpyType) -> bool:
    return isinstance(t, (IntLiteralType, FloatLiteralType))


def is_void_like_type(t: 'TpyType | None') -> bool:
    """True for NoneType or VoidType (Python None and C++ void return)."""
    return isinstance(t, (NoneType, VoidType))


def ptr_text_pointee(t: 'PtrType') -> 'TpyType | None':
    """The pointee a `Ptr` renders as text (its `None` when null), or None
    when it has none: an opaque pointer has no pointee."""
    pointee = t.inner_pointee
    if is_void_like_type(pointee):
        return None
    return pointee


def is_callable_type(t: 'TpyType | None') -> bool:
    """True for callable function-type aliases (CallableType)."""
    return isinstance(t, CallableType)


def is_union_or_optional_type(t: 'TpyType | None') -> bool:
    """True for UnionType or OptionalType (both carry a 'maybe-None' shape)."""
    return isinstance(t, (UnionType, OptionalType))


def none_identity_of(t: 'TpyType') -> bool | None:
    """Whether a value of type `t` is None: True for `None` and for the
    value of a call returning None, False for a type no None test admits,
    None for one whose values may be (an Optional, a Ptr, Any, a union with
    a None member)."""
    shape = repr_shape(t)
    if isinstance(shape, (NoneType, VoidType)):
        return True
    if (isinstance(shape, (OptionalType, PtrType, AnyType))
            or isinstance(shape, UnionType) and shape.has_none_member()):
        return None
    return False


def is_any_bytes_type(typ: 'TpyType') -> bool:
    """Check if a type is any bytes type (bytes, bytearray, BytesView, PendingBytes)."""
    from .type_def_registry import is_bytes_category
    return is_bytes_category(typ) or isinstance(typ, PendingBytesType)


def is_constexpr_eligible(typ: 'TpyType') -> bool:
    """Check if a type can use C++ constexpr (vs runtime const).

    Constexpr-eligible: fixed-width integers, float, bool, char, str, StrView,
    and a tuple of them (`std::tuple` of literal types is a literal type).
    Non-constexpr (needs const): BigInt (non-trivial constructor), String (std::string).
    Note: str uses std::string_view for Final[str] (overridden in codegen).
    """
    from .type_def_registry import is_str_type, is_str_view_type
    if isinstance(typ, TupleType):
        return all(is_constexpr_eligible(e) for e in typ.element_types)
    return is_primitive_type(typ) or is_str_type(typ) or is_str_view_type(typ)


def is_final_allowed_inner(typ: 'TpyType') -> bool:
    """Inner-type allow-list for Final[T] annotations -- shared between
    module-level Final globals and class-body class constants.

    Constexpr-eligible primitives + tuple. BigInt is not allowed (not
    constexpr-constructible).
    """
    from .type_def_registry import is_char_type, is_str_view_type
    return (is_numeric_type(typ) or is_char_type(typ)
            or is_str_view_type(typ) or isinstance(typ, TupleType))


def is_classvar_allowed_inner(typ: 'TpyType') -> bool:
    """Inner-type allow-list for mutable `ClassVar[T] = value`.

    Tighter than `is_final_allowed_inner` because mutation is permitted:
    StrView is excluded (a write `C.X = make_string()` would store a view
    into a temporary's storage and dangle). Tuples are admitted only when
    every element is itself ClassVar-allowed -- so `tuple[int32, StrView]`
    is rejected.
    """
    from .type_def_registry import is_char_type
    if is_numeric_type(typ) or is_char_type(typ):
        return True
    if isinstance(typ, TupleType):
        return all(is_classvar_allowed_inner(e) for e in typ.element_types)
    return False


FINAL_INNER_TYPE_ERROR = (
    "only primitive types (int, float, bool, str, StrView, char, IntN) "
    "and tuple are allowed"
)


CLASSVAR_INNER_TYPE_ERROR = (
    "only primitive types (int, float, bool, char, IntN) and tuple are "
    "allowed; StrView is rejected because mutation can store a view into "
    "a temporary -- use `Final[StrView]` for read-only string constants"
)


C_ABI_TYPE_ERROR = "is not representable in the C ABI"


def _c_abi_subject(typ: 'TpyType') -> 'TpyType':
    """The type a C-linkage gate judges: `typ` without the wrappers that do
    not change its C spelling."""
    # On a value type every admitted form has one C spelling; over a
    # reference type `Own` is `T&&`, so the unwrap stops there.
    return unwrap_readonly(unwrap_value_own(unwrap_readonly(typ)))


def is_c_abi_allowed(typ: 'TpyType', *, is_return: bool = False) -> bool:
    """Allow-list for types tpyc renders into an `extern "C"` signature.

    The gate exists because a C caller has to be able to spell the
    declaration: anything outside this set either emits a C++ type no C
    header can express (`std::vector&`, `::tpy::BigInt`, a `T&`
    reference) or is ABI-incompatible while still compiling, which is a
    silent break rather than a build error. `None` is admitted in return
    position only -- that is `void`.
    """
    from .type_def_registry import (is_fixed_int_type, is_bool_type,
                                    is_char_type, is_float_category,
                                    is_enum_type, enum_info_of)
    t = _c_abi_subject(typ)
    if isinstance(t, PtrType):
        # Deliberately unconditional in the pointee: a pointer is an opaque
        # handle at the ABI, whatever it addresses. The C++ spelling of the
        # pointee still appears in the declaration, so a C consumer writes
        # `void*` for anything it cannot name. The array form of
        # native_global checks the pointee instead, because there the
        # pointee IS the emitted element type rather than a handle.
        return True
    if pointer_repr_optional(t) is not None:
        # A pointer-repr Optional IS the pointer -- the nullable-handle idiom
        # (`-> Widget | None` emits the same type as `Ptr[Widget]`), admitted
        # for the same reason and at both positions. A value inner stays out
        # (`int32 | None` is `std::optional`), and a union stays out whatever
        # its repr: that one is a variant, not a pointer.
        return True
    if (is_fixed_int_type(t) or is_bool_type(t)
            or is_char_type(t) or is_float_category(t)):
        return True
    if is_enum_type(t):
        # A @native enum names a real C enum; a TPy-declared one lowers to
        # a namespaced C++ `enum class` with no C spelling, and a C caller
        # could hand it a non-member (BUGS.md#native-enum-non-member-unreachable
        # is the same hazard on the admitted side).
        info = enum_info_of(t)
        return info is not None and info.is_native
    # `-> None` resolves to VoidType; NoneType is the annotation spelling.
    return is_return and isinstance(t, (VoidType, NoneType))


def is_c_abi_element_allowed(typ: 'TpyType') -> bool:
    """Allow-list for the ELEMENT type of a C-linkage `native_global` array.

    That form emits `extern "C" <element> <name>[];`, so the element type is
    NAMED rather than passed. A `@native(binding="C")` struct is admitted
    here for the reason a `@native` enum is admitted anywhere -- the author's
    own C header owns the spelling -- while the by-value gate keeps rejecting
    it, because a record in a signature emits a C++ reference.
    """
    from .type_def_registry import record_info_of
    t = unwrap_readonly(typ)
    info = record_info_of(t)
    if info is not None and info.is_native_c:
        return True
    return is_c_abi_allowed(t)


def c_abi_type_hint(typ: 'TpyType', *, is_element: bool = False) -> str:
    """Remedy clause naming the manual spelling for a rejected type.

    Generic advice ("use Ptr[T]") is useless for the two families users
    actually hit, so int and the str/buffer families get their own.
    `is_element` is the array-global element position, where the remedy for
    a record is to bind it to the C declaration rather than to add a
    pointer the annotation already has.
    """
    from .type_def_registry import is_big_int_type, is_enum_type
    t = _c_abi_subject(typ)
    if is_big_int_type(t):
        return "use a fixed-width integer type (int32, int64, ...)"
    if is_any_str_type(t):
        return ("use Ptr[readonly[uint8]] and convert with "
                "tpy.unsafe.unsafe_str_from_cstr() / unsafe_cstr()")
    if is_byte_buffer_c_abi(t):
        return "use Ptr[readonly[uint8]] plus an explicit length parameter"
    if is_sequence_c_abi(t):
        return "use Ptr[T] plus an explicit length parameter"
    if is_enum_type(t):
        info = _enum_info_of(t)
        width = info.underlying_type if info is not None else "its integer type"
        # No `Mode(v)` spelling: the declaration name need not be bound where
        # the signature names the enum (an import alias, a module qualifier).
        return (f"pass its value as {width}: send '.value', receive by "
                f"calling the enum on the integer (checked against the members)")
    if isinstance(t, NominalType) and t.is_user_record:
        if is_element:
            return ('declare the class @native(binding="C") so it names a '
                    'struct the C side already declares')
        # Steering a by-value C struct at Ptr[S] would be actively wrong:
        # extern "C" does not mangle, so the call links and the callee reads
        # a struct where a pointer was passed.
        return ("pass it as Ptr[T] -- a struct crosses a C boundary by "
                "pointer, and a by-value struct parameter cannot be "
                "expressed there")
    return "pass it as Ptr[T]"


def is_byte_buffer_c_abi(t: 'TpyType') -> bool:
    """Byte buffers -- their C spelling is `const uint8_t*` plus a length."""
    from .type_def_registry import is_bytes_type, is_bytearray_type
    return is_bytes_type(t) or is_bytearray_type(t)


def is_sequence_c_abi(t: 'TpyType') -> bool:
    """Element sequences -- `T*` plus a length on the C side."""
    from .type_def_registry import is_list, is_span, is_array
    return is_list(t) or is_span(t) or is_array(t)


def final_type_str_to_strview(t: 'TpyType') -> 'TpyType':
    """Optimize str to StrView in Final type annotations.

    String literals have static lifetime, so Final globals can use
    string_view instead of std::string. Applies to scalar str and
    recurses into tuple element types.
    """
    from .type_def_registry import is_str_type
    if is_str_type(t):
        return STRVIEW
    if isinstance(t, TupleType):
        new_elems = tuple(final_type_str_to_strview(et) for et in t.element_types)
        if new_elems == t.element_types:
            return t
        return TupleType(new_elems)
    return t


def storage_type(t: 'TpyType | None') -> 'TpyType | None':
    """A type as a storage slot sees it: the transparent wrappers and `Own`
    peeled, also under an Optional (`Own[T] | None` stores the same
    `std::optional<T>` a `T | None` field holds) and on tuple elements."""
    if t is None:
        return None
    t = _own_peeled(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t))))
    if isinstance(t, TupleType):
        elems = tuple(_own_peeled(unwrap_readonly(e)) for e in t.element_types)
        if any(n is not unwrap_readonly(e)
               for n, e in zip(elems, t.element_types)):
            t = dc_replace(t, element_types=elems)
    return t


def _own_peeled(t: 'TpyType') -> 'TpyType':
    """`t` with its `Own` peeled, under an Optional too."""
    if isinstance(t, OwnType):
        return unwrap_readonly(t.wrapped)
    if isinstance(t, OptionalType):
        own = unwrap_optional_own(t)
        if own is not None:
            return dc_replace(t, inner=unwrap_readonly(own.wrapped))
    return t


def unwrap_optional_own(t: 'TpyType') -> 'OwnType | None':
    """Extract OwnType from Own[T] or Own[T] | None. Inside the Optional a
    `readonly` or Send/Sync wrapper over the `Own` is looked through. The
    bare `readonly[Own[T]]` / `Send[Own[T]]` tuple element is not looked
    through (its value form is not OWN), so there the nullable spelling owns
    where the bare one does not -- the bare side's defect,
    BUGS.md#send-own-tuple-element-not-owned."""
    if isinstance(t, OwnType):
        return t
    if isinstance(t, OptionalType):
        inner = t.inner
        while isinstance(inner, (ReadonlyType, _MarkerType)):
            inner = inner.wrapped
        if isinstance(inner, OwnType):
            return inner
    return None


def owned_payload(t: 'TpyType') -> 'TpyType | None':
    """What an `Own[P]` or `Own[P] | None` slot owns (`P`, its readonly
    peeled); None for a slot that owns nothing."""
    own = unwrap_optional_own(t)
    return unwrap_readonly(own.wrapped) if own is not None else None


def drop_own_marker(t: 'TpyType') -> 'TpyType':
    """`t` with its ownership marker removed and its nullability kept:
    `Own[P]` -> `P`, `Own[P] | None` -> `P | None` (a `readonly` or
    Send/Sync wrapper inside the Optional stays). Anything else is `t`."""
    if isinstance(t, OwnType):
        return t.wrapped
    if not isinstance(t, OptionalType) or unwrap_optional_own(t) is None:
        return t

    def peel(x: 'TpyType') -> 'TpyType':
        if isinstance(x, OwnType):
            return x.wrapped
        return x.with_inner_types((peel(x.wrapped),))

    return t.with_inner(peel(t.inner))


def param_takes_ownership(ptype: 'TpyType') -> bool:
    """Whether a parameter declared `ptype` takes its argument by ownership
    transfer: `Own[T]` (`T&&`, or by value for a value payload) and a tuple
    with an owned element (`std::tuple<A, B*>&&`, whatever borrowed elements
    sit beside the owned ones -- the transfer moves their pointers, never the
    caller's objects). The caller moves in, a forwarding shim moves on, and
    the body owns what arrives. `readonly` does not change it: it constifies
    what the body reads through, not the transfer."""
    return bool(param_owned_parts(ptype))


def param_owned_parts(ptype: 'TpyType') -> 'list[OwnType]':
    """The `Own[...]` a parameter declared `ptype` takes ownership through
    (`param_takes_ownership`): its own, or each OWN element's of a tuple."""
    bare = unwrap_readonly(unwrap_send_sync(unwrap_ref_type(ptype)))
    if isinstance(bare, TupleType):
        return [owned for e in bare.element_types
                if e.value_form() is ValueForm.OWN
                and (owned := unwrap_optional_own(e)) is not None]
    owned = unwrap_optional_own(bare)
    return [] if owned is None else [owned]


def param_holds_callee_copy(ptype: 'TpyType') -> bool:
    """Whether the callee holds its OWN copy of what a parameter declared
    `ptype` carries, so the parameter is the function's storage, like a
    local, and a view or reference of it dies when the function returns:
    an `Own[...]` parameter, or one passed by a value form that owns
    storage -- the passing `param_decl_cpp` spells (`signature_const` False:
    only a `CallableType` flips under const, and it holds no viewable
    buffer) is `VALUE` and the copy owns its storage (`copy_owns_storage`).
    A tuple with `Own` elements is not one: only its owned elements are the
    callee's (BUGS.md#own-tuple-param-element-escape). MIR decides the same fact
    (`mir.call_contract.parameter_storage`)."""
    bare = unwrap_readonly(unwrap_send_sync(ptype))
    if unwrap_optional_own(bare) is not None:
        return True
    return (bare.param_passing() is ParamPassing.VALUE
            and copy_owns_storage(bare))


def copy_owns_storage(t: 'TpyType') -> bool:
    """Whether a by-value copy of `t` owns what a view of it would point
    into: the type, its Optional peeled, is no handle (`is_indirection_type`
    -- a view or a `Ptr` copied by value still points at the caller's
    storage). The tail of both parameter-copy facts, the signature's
    (`param_holds_callee_copy`) and a coroutine frame's
    (`frame_capture.frame_owns_param_copy`)."""
    bare = unwrap_readonly(t)
    inner = bare.inner if isinstance(bare, OptionalType) else bare
    return not is_indirection_type(unwrap_readonly(inner))


def is_own_pointer_repr_optional(t: 'TpyType') -> bool:
    """True for `Own[OptionalType[T_ref]]` where the inner Optional uses
    pointer representation (`T*` at borrow boundaries, `optional<T>` at
    storage). Used by codegen sites that need to bridge between the
    storage-form ABI of an Own-Optional param and the pointer-form local
    consumers expect. Peels `ReadonlyType` first.
    """
    inner = unwrap_readonly(t)
    return (isinstance(inner, OwnType)
            and isinstance(inner.wrapped, OptionalType)
            and inner.wrapped.uses_pointer_repr())


def own_tuple_target(expected: 'TpyType') -> 'TupleType | None':
    """Return the elem-capture-shaped TupleType for a tuple-target type.

    Both `tuple[Own[T], ...]` and `Own[tuple[T, ...]]` imply per-element
    move semantics: the value tuple owns its elements, so non-value
    elements need ownership transfer at construction. For `Own[Tuple]`
    we synthesize an Own-wrapped inner tuple so the per-element `Own[T]`
    handling (sema's `check_tuple_literal_members` and
    `_annotate_tuple_elem_capture`) covers both shapes uniformly.
    """
    if isinstance(expected, TupleType):
        return expected
    if isinstance(expected, OwnType) and isinstance(expected.wrapped, TupleType):
        inner = expected.wrapped
        if all(et.is_value_type() or isinstance(et, OwnType)
               for et in inner.element_types):
            return inner
        return TupleType(tuple(
            et if (et.is_value_type() or isinstance(et, OwnType)) else OwnType(et)
            for et in inner.element_types
        ))
    return None


class TupleGlobalLayout(Enum):
    """How a module global of a tuple type is held: the form the scalar at
    the same position takes, so a one-element tuple global is held exactly
    as its element would be. The tuple as a whole answers `is_value_type()`,
    which is why a global's classification cannot ask that."""
    # No reference anywhere: a namespace-scope value like a value global
    # (`std::tuple<int32_t, std::string> g;`).
    VALUE = "value"
    # A reference anywhere: each reference element is the pointer slot a
    # scalar reference global is (`std::tuple<int32_t, Box*> g{};`).
    PTR_SLOTS = "ptr_slots"


def global_tuple_layout(t: 'TpyType | None') -> 'TupleGlobalLayout | None':
    """The layout of a module global of type `t`, or None when `t` is no
    tuple. The one classifier the declaration, the extern, module init,
    every read and sema's ownership and rebind rules dispatch on."""
    if t is None:
        return None
    t = unwrap_readonly(t)
    if not isinstance(t, TupleType):
        return None
    if not t.needs_wrapper() and t.has_nested_pointer_repr_element():
        return TupleGlobalLayout.PTR_SLOTS
    return TupleGlobalLayout.VALUE


def global_tuple_binding_type(t: 'TpyType') -> 'TpyType':
    """The type a module-level tuple binding records: every per-element
    `Own` stripped, at any depth. The static the write parks the value in
    owns the objects and the global borrows them, as `Box* V` borrows its
    `__global_slot_N`; a fresh element's `Own` would spell it inline."""
    bare = unwrap_readonly(t)
    if not isinstance(bare, TupleType):
        return t

    def strip(e: 'TpyType') -> 'TpyType':
        if isinstance(e, TupleType):
            return TupleType(tuple(strip(x) for x in e.element_types))
        d = drop_own_marker(e)
        if d is e:
            return e
        if isinstance(d, OptionalType):
            return d.with_inner(strip(d.inner))
        return strip(d)

    stripped = strip(bare)
    if stripped == bare:
        return t
    return make_readonly(stripped) if isinstance(t, ReadonlyType) else stripped


def global_binds_by_reference(t: 'TpyType | None') -> bool:
    """A module global whose binding is a POINTER SLOT, or a tuple of them:
    bound at module init only, so rebinding it from a function body is
    refused -- a slot aimed at a function's storage would dangle."""
    if t is None:
        return False
    t = unwrap_readonly(t)
    layout = global_tuple_layout(t)
    if layout is not None:
        return layout is TupleGlobalLayout.PTR_SLOTS
    return not t.is_value_type()


def collapse_tuple_own_elements(var_type: 'TpyType') -> 'TpyType':
    """Collapse per-element `Own[T]` -> `T` in a tuple type.

    A reassigned tuple local takes one borrow-form C++ shape
    (`std::tuple<..., T*>`) across all bindings so an alias rebind aliases
    the source like CPython; a per-element `Own[T]` slot would otherwise
    keep it on owning storage form and copy the alias. Collapsing to the
    unified borrow type lets sema and codegen agree on the borrow-slot path.

    A MIXED tuple (`tuple[Own[A], B]`) is left alone: it HAS no unified form
    to collapse onto. Its owned element must stay by value (a pointer would
    have nothing to point at but a materialized slot, which then copies the
    borrowed element), so its one shape is the mixed render
    `std::tuple<A, B*>` -- which is what the retained `Own` markers spell.
    """
    inner = unwrap_readonly(var_type)
    if isinstance(inner, OptionalType):
        collapsed_inner = collapse_tuple_own_elements(inner.inner)
        if collapsed_inner is inner.inner:
            return var_type
        rewrapped = inner.with_inner(collapsed_inner)
        return ReadonlyType(rewrapped) if isinstance(var_type, ReadonlyType) else rewrapped
    if not isinstance(inner, TupleType):
        return var_type
    if not inner.has_own_element():
        return var_type
    if inner.is_mixed_own():
        return var_type
    collapsed = TupleType(tuple(
        drop_own_marker(et) for et in inner.element_types))
    return ReadonlyType(collapsed) if isinstance(var_type, ReadonlyType) else collapsed


def owned_tuple_storage_type(typ: 'TpyType') -> 'TpyType':
    """The fully-owned storage form of a tuple type: every element held by
    value, with both the ownership marker (`Own[T]`) and the borrow marker
    (`Ref[T]`) removed.

    Stronger than `collapse_tuple_own_elements`, which only drops `Own` and so
    can leave a `Ref` element behind -- a type that still describes a borrow and
    will not match an owning slot. This is the form `copy()` produces, and the
    only tuple form an owning slot can hold without a further lift.
    """
    inner = unwrap_readonly(typ)
    if not isinstance(inner, TupleType):
        return typ
    owned = TupleType(tuple(
        unwrap_ref_type(unwrap_own(et)) for et in inner.element_types))
    if owned == inner:
        return typ
    return ReadonlyType(owned) if isinstance(typ, ReadonlyType) else owned


def owned_element_type(typ: 'TpyType') -> 'TpyType':
    """The type an inferred container element, key or value is held as: a
    container owns its elements, so neither the ownership marker nor the
    borrow marker of the source survives (a borrow-returning call's
    `Ref[P]` would spell a container of references). Its access does: what
    the element is held at -- a copy, mutable, of what a holder lends, a new
    readonly object as it is -- is decided where the element is stored
    (`TypeCompatibility.stored_elem_type`). The borrow facts stay on the
    source expression; only the slot is owned. A not-yet-decided `str` /
    `bytes` local is held as its family's owned type for the same reason."""
    t = unwrap_own(typ)
    ro = (isinstance(t, ReadonlyType)
          or isinstance(unwrap_ref_type(unwrap_readonly(t)), ReadonlyType))
    inner = unwrap_readonly(unwrap_ref_type(unwrap_readonly(t)))
    if isinstance(inner, PendingViewType):
        return inner.family.owned_type
    if isinstance(inner, TupleType):
        held = TupleType(tuple(owned_element_type(et)
                               for et in inner.element_types))
        inner = held if held != inner else inner
    return make_readonly(inner) if ro else inner


@dataclass(frozen=True)
class NoneType(TpyType):
    """Type of the `None` literal at value-bearing positions (generic
    type args, parameter slots). Distinct from `VoidType` which lowers
    to C++ `void` at function-return shape. The parser routes `None`
    annotations to one or the other based on syntactic position (see
    `parse/type_resolver.py`'s `is_type_arg` plumbing).
    """

    def to_cpp(self) -> str:
        # std::monostate is the canonical "unit type" in C++ -- already
        # used by the runtime for variant None-members and printing. A
        # `Foo[None]` lowering to `Foo<std::monostate>` is uniform with
        # how nullable-union None members are spelled.
        return spell_std("std::monostate")

    def __str__(self) -> str:
        return "None"

    def is_value_type(self) -> bool:
        return True


@dataclass(frozen=True)
class AnyType(TpyType):
    """`typing.Any`: type-erased value cell holding any copyable concrete type.

    Backed at runtime by `tpy::Any` (std::any + per-type ops table). See
    `docs/ANY_TYPE_DESIGN.md` for the full design and composition rules.
    """

    def drop_runs_user_code(self) -> bool:
        # The cell may hold any class, one with `__del__` included.
        return True

    def value_ops_run_user_code(self) -> bool:
        # The held value may be a class: its dunders and `__del__` run.
        return True

    def to_cpp(self) -> str:
        return "::tpy::Any"

    def __str__(self) -> str:
        return "Any"

    def is_value_type(self) -> bool:
        # Owns its contents and copies them on assignment (via std::any's
        # internal manager). Move semantics auto-std::move at last use.
        return True

    def is_expensive_copy(self) -> bool:
        return True


def contains_type_kind_param(t: TpyType) -> bool:
    """Like contains_type_param but counts only TYPE-kind params, not INT
    (const) params: whether a type's answer is still the instantiation's.
    Movability never depends on a const N -- only on element types -- so a
    field like `UninitArrayStorage[Item, N]` (element resolved, N still a
    param) is movability-determinable and must NOT be skipped. The same
    question decides that a value holding an open `T` may lend (`T` may be
    a view), that building its storage copies as the instantiation
    decides, and that a getter returning one by value can still be const."""
    if isinstance(t, TypeParamRef):
        return t.kind != TypeParamKind.INT
    if isinstance(t, NominalType) and t.type_args:
        return any(contains_type_kind_param(a) for a in t.type_args
                   if isinstance(a, TpyType))
    return any(contains_type_kind_param(inner) for inner in t.inner_types())


def contains_type_param(
    t: TpyType, names: Optional[set[str]] = None,
) -> bool:
    """Return True if the type contains any TypeParamRef (recursively).

    If `names` is given, only TypeParamRefs whose name is in `names` count.
    NominalType is walked via `type_args` directly (not `inner_types()`)
    so INT-kind TypeParamRefs in `Array[T, N: int]` count.
    """
    if isinstance(t, TypeParamRef):
        return names is None or t.name in names
    if isinstance(t, NominalType) and t.type_args:
        return any(
            contains_type_param(a, names)
            for a in t.type_args if isinstance(a, TpyType)
        )
    return any(contains_type_param(inner, names) for inner in t.inner_types())


def type_param_names(t: TpyType) -> frozenset[str]:
    """The names of every TypeParamRef in the type (recursively), walked the
    way `contains_type_param` walks."""
    if isinstance(t, TypeParamRef):
        return frozenset({t.name})
    if isinstance(t, NominalType) and t.type_args:
        inner = [a for a in t.type_args if isinstance(a, TpyType)]
    else:
        inner = list(t.inner_types())
    return frozenset().union(*(type_param_names(i) for i in inner))


def inner_type_param_names(typ: TpyType | None) -> set[str]:
    """Every type parameter `typ` names, at any depth, walked by
    `inner_types()`: an integer parameter of a nominal type (`N` in
    `Array[T, N]`) is not one, as `substitute_type_params_simple` does not
    reach it either.

    The copy verdict keys on *contains* rather than *is* a `TypeParamRef`: a
    `T | None` or `tuple[T, int32]` payload is just as unknowable as a bare
    `T`, and answering it confidently is a false positive at a value `T`.
    """
    return set(inner_type_param_refs(typ))


def inner_type_param_refs(typ: TpyType | None, *,
                          int_kind: bool = False) -> dict[str, TypeParamRef]:
    """`inner_type_param_names`, each with the reference that names it;
    `int_kind`: an integer parameter in a nominal type's arguments (`N` of
    `Array[T, N]`) too."""
    refs: dict[str, TypeParamRef] = {}
    if typ is None:
        return refs
    stack = [typ]
    while stack:
        current = stack.pop()
        if isinstance(current, TypeParamRef):
            refs.setdefault(current.name, current)
            continue
        if int_kind and isinstance(current, NominalType) and current.type_args:
            stack.extend(a for a in current.type_args if isinstance(a, TpyType))
        else:
            stack.extend(current.inner_types())
    return refs


def total_subst(typ: TpyType, subst: Mapping[str, 'TpyType | int']
                ) -> dict[str, 'TpyType | int']:
    """`subst` made total over `typ`: every other type parameter `typ`
    names, integer ones included, maps to itself -- so a sema
    substitution of `typ` (which refuses an unknown parameter) applies
    `subst` alone."""
    return {**inner_type_param_refs(typ, int_kind=True), **subst}


def named_class_types(typ: TpyType) -> Iterator['NominalType']:
    """Every class type at type arguments `typ` names, at any depth
    (`nested_types`)."""
    for current in nested_types(typ):
        if isinstance(current, NominalType) and current.type_args:
            yield current


def nested_types(typ: TpyType) -> Iterator[TpyType]:
    """`typ` and every type it holds, at any depth, outermost first -- a
    pointee, a class's type arguments, a callable's parameters and result,
    a recursive alias's substituted body (walked once per alias instance)
    included."""
    aliases: set = set()
    stack = [typ]
    while stack:
        current = stack.pop()
        yield current
        if isinstance(current, RecursiveAliasInstanceType):
            if current in aliases:
                continue
            aliases.add(current)
            body = current.substituted_body()
            if body is not current:
                stack.append(body)
        stack.extend(reversed(current.inner_types()))


def is_value_type_bound(bound: 'TpyType | None') -> bool:
    """Whether a type parameter's bound is `ValueType`: every
    instantiation is a value type."""
    return (isinstance(bound, NominalType)
            and bound.qualified_name() == "tpy.ValueType")


def without_type_param_bounds(t: TpyType) -> TpyType:
    """`t` with every type parameter's bound dropped: the type as an
    unbounded body reads it, whatever bound a signature attached."""
    if isinstance(t, TypeParamRef):
        return t if t.bound is None else TypeParamRef(t.name, kind=t.kind)
    inners = t.inner_types()
    new = tuple(without_type_param_bounds(i) for i in inners)
    if any(n is not o for n, o in zip(new, inners)):
        return t.with_inner_types(new)
    return t


def attach_type_param_bounds(t: TpyType, bounds: dict[str, 'NominalType']) -> TpyType:
    """Attach bounds to TypeParamRef instances in a type tree.

    Returns a new type with bounds set on matching TypeParamRef nodes.
    Used during registration to propagate class/function-level bounds
    into the types stored in method signatures.
    """
    if isinstance(t, TypeParamRef):
        if t.name in bounds:
            resolved_bound = bounds[t.name]
            # Replace bound if missing or if the resolved version has better info
            # (e.g. is_protocol=True from sema vs is_protocol=False from parser
            # for protocols defined in implicit stdlib .py modules)
            if t.bound is None or (isinstance(t.bound, NominalType) and not t.bound.is_protocol
                                   and isinstance(resolved_bound, NominalType)
                                   and resolved_bound.is_protocol):
                return TypeParamRef(t.name, bound=resolved_bound, kind=t.kind)
        return t
    new_inners = tuple(attach_type_param_bounds(inner, bounds) for inner in t.inner_types())
    if any(new is not old for new, old in zip(new_inners, t.inner_types())):
        return t.with_inner_types(new_inners)
    return t


# The const-pointee twin of each trait an open `T` lifts through where its
# instantiation decides between the value and a pointer.
_POINTER_TRAITS = {"opt_val_or_ptr_t": "opt_val_or_cptr_t", "val_or_ptr_t": "val_or_cptr_t"}


def pointer_trait_cpp(trait: str, const: bool) -> Optional[str]:
    """`::tpy::<trait>`, or its const-pointee twin, for a trait an open `T`
    lifts through (`opt_val_or_ptr_t`, `val_or_ptr_t`); None for any other."""
    twin = _POINTER_TRAITS.get(trait)
    if twin is None:
        return None
    return f"::tpy::{twin if const else trait}"


@dataclass(frozen=True)
class OptionalType(TpyType):
    """Nullable wrapper: T | None.

    For non-value inner types, maps to T* (nullable pointer) in locals/params/returns.
    The canonical storage form (std::optional<T>) is reserved for future class members.

    Pointer-inner collapse
    ----------------------
    `OptionalType(PtrType(T))` collapses to `PtrType(T)` at construction time
    (and `OptionalType(ReadonlyType(PtrType(T)))` to `ReadonlyType(PtrType(T))`).
    Both spellings already lower to `T*` / `const T*` in C++, both are nullable,
    and `is None` narrowing handles `Ptr[T]` directly (`sema/narrowing.py`'s
    `leaf_facts`). Representing them as two distinct TPy types
    forced every boundary (assignment, call, generic substitution, container
    element) to bridge the duplication with its own coercion rule. The
    collapse makes `Ptr[T] | None` unrepresentable: there is one type for one
    C++ shape.

    Consequence: `OptionalType(...)` may return a `PtrType` instead of an
    `OptionalType`. Any post-construction code that dot-accesses `.inner`
    or calls `.uses_pointer_repr()` on the result
    without an `isinstance(t, OptionalType)` guard will crash or misbehave
    when the collapse fires. This includes callers in sema substitution,
    codegen helpers, and tests.

    Over an open type parameter the form is the runtime trait
    (`opt_val_or_ptr_t<T>`) at every position a value is created or held --
    parameter, result, local: `std::optional<X>` at a value instantiation and
    `X*` at a reference one, the hand-written twin's form at each. Storage
    (fields, container elements) keeps `std::optional<T>`.
    """
    inner: TpyType

    def __new__(cls, inner: 'TpyType | None' = None):
        # Collapse: Ptr[T] is already T* and nullable, so an extra Optional
        # wrapper would yield std::optional<T*> (redundant) and split one C++
        # shape into two distinct TPy types. See class docstring for context.
        # `inner=None` default supports copy.deepcopy / pickle reconstruction
        # via __newobj__(cls) -- the state is populated separately afterward.
        if inner is not None:
            if isinstance(inner, PtrType):
                return inner
            if isinstance(inner, ReadonlyType) and isinstance(inner.wrapped, PtrType):
                return inner
        return super().__new__(cls)

    def drop_runs_user_code(self) -> bool:
        return self.inner.drop_runs_user_code()

    def to_cpp(self) -> str:
        return spell_std(f"std::optional<{self.inner.to_cpp()}>")

    def is_value_type(self) -> bool:
        return self.inner.is_value_type()

    def is_send(self) -> bool:
        return self.inner.is_send()

    def is_sync(self) -> bool:
        return self.inner.is_sync()

    def is_movable(self) -> bool:
        # T* (pointer repr) always moves; std::optional<T> moves iff T does.
        return True if self.uses_pointer_repr() else self.inner.is_movable()

    def uses_pointer_repr(self) -> bool:
        """Whether this Optional uses T* (pointer) repr instead of std::optional<T>.

        True when inner is not a value type: records, unbounded TypeParamRef.
        False for value types (int32, bool) and ValueType-bounded TypeParamRef.
        Over an open TypeParamRef the C++ spelling is the runtime trait
        (`uses_generic_param_trait`), which this answer does not change.
        """
        return not self.inner.is_value_type()

    def uses_generic_param_trait(self) -> bool:
        """Whether the form of this Optional -- at a parameter, a result and
        a local -- is left to the runtime trait (`opt_val_or_ptr_t<T>`)
        instead of being spelled here.

        True only over an OPEN type param: the template is emitted once, so the
        form has to be decided at instantiation -- `std::optional<T>` for a
        value T (what the monomorphic twin takes) and `T*` for a reference one.
        A `ValueType` bound does not settle it: a `str` / `bytes` value still
        takes its view form, which only the trait knows.

        The payload is read through `open_type_param`, so a Send / Sync or
        readonly qualifier on `T` does not hide it.
        """
        return open_type_param(self.inner) is not None

    def trait_form_varies(self) -> bool:
        """Whether the trait form (`uses_generic_param_trait`) is a value at
        some instantiations and a pointer at others: an unbounded or
        protocol-bounded `T`. A `ValueType`-bounded `T`'s is `std::optional<T>`
        at every instantiation -- a value, spelled through the same trait.

        The PASSING question, beside `generic_opt_trait_type`'s spelling: a
        result that is a value at every instantiation is passed and
        represented as one (`ReturnPassing.VALUE`, `Representation.STORAGE`),
        so a method returning its field stays const and an owned parameter
        moves into it; its local is the plain value Optional, as the
        concrete twin's is."""
        return self.uses_generic_param_trait() and not self.is_value_type()

    def wraps_pointer_repr_tuple(self) -> bool:
        """True when this Optional wraps a tuple that has a pointer-repr element.

        `tuple[..., Box] | None` is a value type (tuples always are), so
        `uses_pointer_repr()` is False and it stays `std::optional<...>`. But the
        inner tuple has a borrow form (`std::tuple<..., T*>`) distinct from its
        storage form, so a nullable local of this type takes the borrow-form
        inner shape (`std::optional<std::tuple<..., T*>>`) and aliases reference
        elements on rebind rather than copying them.
        """
        return isinstance(self.inner, TupleType) and self.inner.has_pointer_repr_element()

    def value_form(self) -> 'ValueForm':
        # Keyed on the C++ shape (uses_pointer_repr): a non-pointer
        # (value-inner) Optional is a plain value. `Own[T] | None` owns its
        # payload exactly as `Own[T]` does, so it shares that form.
        if unwrap_optional_own(self) is not None:
            return ValueForm.OWN
        return ValueForm.PTR_OPTIONAL if self.uses_pointer_repr() else ValueForm.VALUE

    def to_cpp_return(self) -> str:
        if self.uses_generic_param_trait():
            return self._generic_param_trait_cpp()
        passing = self.return_passing()
        if passing is ReturnPassing.POINTER:
            if isinstance(self.inner, ReadonlyType):
                return self.to_cpp_return_const()
            return f"{self.inner.to_cpp()}*"
        if passing is ReturnPassing.ELEMENTS:
            tup = self._returned_tuple()
            return (f"std::optional<{tup.to_cpp_return_const()}>"
                    if isinstance(self.inner, ReadonlyType)
                    else f"std::optional<{tup.to_cpp_return()}>")
        return self.to_cpp()

    def to_cpp_return_const(self) -> str:
        if self.uses_generic_param_trait():
            return self._generic_param_trait_cpp(const=True)
        passing = self.return_passing()
        if passing is ReturnPassing.POINTER:
            return f"const {self.inner.to_cpp()}*"
        if passing is ReturnPassing.ELEMENTS:
            return f"std::optional<{self._returned_tuple().to_cpp_return_const()}>"
        return self.to_cpp()

    def return_passing(self) -> ReturnPassing:
        if self.trait_form_varies():
            return ReturnPassing.TRAIT
        if self.uses_pointer_repr():
            return ReturnPassing.POINTER
        if self._returned_tuple() is not None:
            return ReturnPassing.ELEMENTS
        return ReturnPassing.VALUE

    def _returned_tuple(self) -> 'TupleType | None':
        """The borrowing tuple a nullable tuple return holds: the Optional is
        transparent to the tuple's return layout, so a reference element is
        returned in its borrow form inside the optional exactly as in the
        bare tuple return (`std::optional<std::tuple<Box*, int32_t>>`).
        An `Own[tuple]` inner is storage and keeps `to_cpp`."""
        inner = unwrap_readonly(self.inner)
        # An open element's proxy (`val_or_ptr_t<T>`) is the borrow form at
        # a reference instantiation, as the bare tuple return holds it.
        if isinstance(inner, TupleType) and inner.has_pointer_or_proxy_element():
            return inner
        return None

    def _generic_param_trait_cpp(self, const: bool = False,
                                 targ_cpp: 'str | None' = None) -> str:
        """This Optional through the `opt_val_or_ptr_t` trait, at its
        payload's tag or at `targ_cpp`, the template argument a call emits
        for the payload's `T`. A readonly payload (`Optional[readonly[T]]`)
        is the const trait wherever the slot is spelled, a frame field
        included."""
        const = const or readonly_access(self.inner)
        # A borrow marker on the payload is no part of the trait's argument
        # (a pointer to `T&` is ill-formed).
        targ = (targ_cpp if targ_cpp is not None
                else unwrap_ref_type(self.inner).to_cpp_tag())
        return f"{pointer_trait_cpp('opt_val_or_ptr_t', const)}<{targ}>"

    def to_cpp_param_type(self) -> str:
        if self.uses_generic_param_trait():
            return f"{self._generic_param_trait_cpp()}"
        if self.uses_pointer_repr():
            return f"{self.inner.to_cpp()}*"
        fam = view_family_for_type(self.inner)
        if fam is not None:
            return f"std::optional<{fam.view_type.to_cpp()}>"
        return self.to_cpp()

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        if self.uses_generic_param_trait():
            return ParamPassing.TRAIT
        if self.uses_pointer_repr():
            return ParamPassing.POINTER
        if view_family_for_type(self.inner) is not None:
            return ParamPassing.VIEW
        return ParamPassing.VALUE

    def held_by_value(self) -> tuple['TpyType', ...]:
        return (self.inner,)

    def param_decl_cpp(self, const: bool = False) -> str:
        if self.uses_generic_param_trait():
            return self._generic_param_trait_cpp(const=const)
        if self.uses_pointer_repr():
            return f"{'const ' if const else ''}{self.inner.to_cpp()}*"
        fam = view_family_for_type(self.inner)
        if fam is not None:
            return f"std::optional<{fam.view_type.to_cpp()}>"
        return self.to_cpp()

    def param_needs_copy_for_reassign(self) -> bool:
        # A borrow-form view param (str -> string_view, bytes -> span) aliases
        # caller storage; reassigning it in the body needs an owned copy.
        return view_family_for_type(self.inner) is not None

    def is_ref_param(self) -> bool:
        # Optional params are T* (pointer), not T& (reference)
        return False

    def get_element_type(self) -> Optional['TpyType']:
        return self.inner.get_element_type()

    def __str__(self) -> str:
        return f"{self.inner} | None"

    def inner_types(self) -> tuple['TpyType', ...]:
        return (self.inner,)

    def with_inner(self, new_inner: 'TpyType') -> 'TpyType':
        """Return a new OptionalType over a different inner.

        Returns `TpyType` (not `OptionalType`) because the pointer-inner collapse
        in `OptionalType.__new__` may return a `PtrType` when `new_inner` is
        pointer-shaped. Callers that need to act on `OptionalType` specifically
        must isinstance-check.
        """
        return OptionalType(new_inner)

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return self.with_inner(types[0])


@dataclass(frozen=True)
class RecursiveUnionInfo:
    """Identity of a recursive union alias.

    Recursive aliases (`type Tree = int | list[Tree]`) cannot be plain
    `using` aliases in C++ because the alias name must already be a
    complete type when its own body is parsed. Codegen emits a wrapper
    struct instead, and this record carries the wrapper identity:
    the alias short name, the canonical member tuple, and the defining
    module's name.
    """
    name: str  # alias short name (e.g. "JsonValue")
    full_members: tuple[TpyType, ...]  # canonical wrapper-struct variant ordering
    origin: str  # defining module name

    @fact(Seal.TYPES, Kind.DERIVED)
    def anchor_key(self) -> tuple[str, str]:  # type: ignore[empty-body]
        """The declaration identity of the anchor this wrapper is, (defining
        module as sema names it, alias name): `Compiler.wrapper_of_key`'s
        key. Published for an anchor's wrapper when its alias group
        settles; a wrapper indexed only by its member tuple has none."""


@dataclass(frozen=True)
class AliasRef(TpyType):
    """Explicit forward reference to a type alias.

    Used by the parser for self-references inside a recursive alias body
    (`type Tree = int | list[Tree]` -- the inner `Tree` becomes an
    `AliasRef("Tree", module=...)` because the alias isn't yet in the
    registry when its own body is parsed). Replacing the prior
    "bare NominalType" placeholder makes downstream placeholder
    detection a type-level `isinstance` check instead of a
    name-set membership check against `recursive_union_names`.

    Resolution: callers that need the underlying type use
    `registry.resolve_alias_ref(ref)` -- the single module-aware entry
    point (a module's own name table misses a cross-module alias used
    without importing it). The C++ rendering is
    the alias name -- recursive aliases emit a wrapper struct named
    identically.

    `args` carries the type arguments of a *generic* recursive alias
    self-reference (`type Tree[T] = T | list[Tree[T]]` -- the inner
    `Tree[T]`). It is unresolved forward material only: after alias
    registration the finalize step rewrites resolvable `AliasRef(name,
    args)` nodes into `RecursiveAliasInstanceType`, so the semantic
    carrier for a value is never a half-resolved `AliasRef`. Empty for
    non-generic self-references.
    """
    name: str  # alias short name (e.g. "Tree")
    module: Optional[str] = None  # defining module; None for current-module local
    args: tuple['TpyType', ...] = ()  # generic self-ref type args; () for non-generic
    # The declaration this reference names: identity, never a lookup key.
    decl: Optional['TypeAliasInfo'] = field(default=None, compare=False, hash=False, repr=False)
    # The use site's spelling (`T2` for `from lib import Tree as T2`):
    # display only, never identity.
    spelled: Optional[str] = field(default=None, compare=False, hash=False, repr=False)

    def to_cpp(self) -> str:
        # Recursive-alias wrapper struct shares the alias's short name.
        # Another module's alias renders by its qname (registered per
        # module codegen); the module's own renders bare.
        base = None
        if self.module is not None:
            base = _wrapper_cpp_by_key_view().get((self.module, self.name))
        if base is None:
            base = _native_cpp_names_view().get(self.name, self.name)
        if self.args:
            rendered = ", ".join(a.to_cpp_tag() for a in self.args)
            return f"{base}<{rendered}>"
        return base

    def inner_types(self) -> tuple['TpyType', ...]:
        return self.args

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return AliasRef(self.name, self.module, types, self.decl, self.spelled)

    # Conservative defaults matching the prior bare-NominalType
    # placeholder behavior. The wrapper struct itself is value-type,
    # but reporting False here keeps `UnionType.is_value_type()` /
    # `uses_pointer_repr()` aggregating exactly as before, so codegen
    # branching (and the `needs_wrapper()` override that already
    # special-cases recursive unions) is unchanged.
    def is_value_type(self) -> bool:
        return False

    def is_send(self) -> bool:
        return False

    def is_sync(self) -> bool:
        return False

    def __str__(self) -> str:
        if self.args:
            return f"{self.name}[{', '.join(str(a) for a in self.args)}]"
        return self.name


# Re-entrancy guard for RecursiveAliasInstanceType.is_value_type. A generic
# recursive alias's body contains a self-reference instance, so naive
# delegation to the substituted union's is_value_type would recurse forever.
# Returning False at the re-entry point mirrors AliasRef.is_value_type (the
# non-generic placeholder's conservative answer) and matches how the
# non-generic UnionType wrapper aggregates -- codegen treats the wrapper as a
# value via needs_wrapper() regardless. Cleared per compilation via
# clear_all_compilation_state.
_evaluating_alias_value: set[tuple] = set()


@dataclass(frozen=True)
class RecursiveAliasInstanceType(TpyType):
    """A use of a generic recursive type alias at a concrete instantiation
    (`Tree[int32]`, or `Tree[T]` inside a generic function/alias body).

    The semantic carrier for a generic recursive alias value. Unlike a
    non-generic recursive alias -- whose use site is an eagerly-expanded
    `UnionType` recognized via `union_wrapper_index` -- a generic alias has
    one C++ template per name and unboundedly many instantiations, so the
    use site is this dedicated nominal-but-union-like type that renders
    `Tree<int32_t>`.

    Identity is `(qname, type_args)`: `qname` is the alias's fully-qualified
    name (defining module + short name), collision-proof across modules that
    define same-short-named aliases. It is also the C++ render key:
    `to_cpp()` qualifies it from `qname` when another user module declares
    it (`recursive_alias_cpp_name`); the module's own renders bare. `name` (the local render short, used by
    `_short()` / `__str__`) and `alias_info` (the semantic payload -- body +
    type_params, used to expand alternatives / value-ness) are carried but
    excluded from eq/hash.

    Minted only by sema's finalize pass from the parser's `AliasRef`
    placeholders -- parse-resolve runs against a separate registry and lacks
    the sema `alias_info`. See docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md.
    """
    qname: str
    type_args: tuple['TpyType', ...] = ()
    name: str = field(default="", compare=False, hash=False)
    alias_info: 'TypeAliasInfo' = field(
        default=None, compare=False, hash=False, repr=False)

    def _short(self) -> str:
        return self.name or self.qname.rsplit('.', 1)[-1]

    def _origin(self) -> str:
        return self.qname.rsplit('.', 1)[0] if '.' in self.qname else self.qname

    def substituted_body(self) -> 'TpyType':
        """The alias body with this instance's type args substituted for the
        alias's declared type params. The self-reference inside stays a
        RecursiveAliasInstanceType (substitution only touches TypeParamRefs)."""
        info = self.alias_info
        if info is None:
            return self
        subst = {
            p: a for p, a in zip(info.type_params, self.type_args)
            if isinstance(a, TpyType)
        }
        return substitute_type_params_structural(info.body, subst)

    def held_by_value(self) -> tuple['TpyType', ...]:
        # The wrapper template stores exactly its body under the arguments,
        # so an argument behind a pointer or a list inside it is not held.
        body = self.substituted_body()
        return () if body is self else (body,)

    def alternatives(self) -> tuple['TpyType', ...]:
        """The variant alternatives behind the wrapper, in the wrapper
        struct's std::variant ordering.

        Substitutes each *original* body member positionally rather than
        substituting the whole union -- the latter re-canonicalizes (sorts,
        collapses `X | None` to Optional), which would diverge from the
        template's fixed `std::variant<member0, member1, ...>` ordering."""
        info = self.alias_info
        if info is None or not isinstance(info.body, UnionType):
            return (self.substituted_body(),)
        subst = {
            p: a for p, a in zip(info.type_params, self.type_args)
            if isinstance(a, TpyType)
        }
        return tuple(
            substitute_type_params_structural(m, subst)
            for m in info.body.members
        )

    def wrapper_info(self) -> 'RecursiveUnionInfo | None':
        return RecursiveUnionInfo(
            name=self._short(), full_members=self.alternatives(),
            origin=self._origin(),
        )

    def needs_wrapper(self) -> bool:
        return True

    def member_pointers(self, borrow: bool) -> tuple[bool, ...]:
        # A wrapper's `.value` variant holds every member by value, as
        # `UnionType.member_pointers` answers for a wrapped union.
        return ()

    def to_cpp(self) -> str:
        # Identity-keyed (qname) lookup is collision-proof: a same-module alias
        # is absent from the map and renders bare via _short(); an imported one
        # renders the defining module's qualified wrapper name. Mixing the two
        # in one module (local `Tree` + imported `other.Tree`) stays correct
        # because the key is the qname, not the short name.
        base = (recursive_alias_cpp_name(self.qname)
                or shadowed_local_cpp_name(self.qname) or self._short())
        if self.type_args:
            # The alias is a template TPy emits: its arguments take the
            # FUNCTION form, `Own[X]` part of what it instantiates.
            rendered = ", ".join(
                type_arg_cpp(a, ArgPos.FUNCTION, lambda t: t.to_cpp())
                if isinstance(a, TpyType) else str(a)
                for a in self.type_args
            )
            return f"{base}<{rendered}>"
        return base

    def inner_types(self) -> tuple['TpyType', ...]:
        return tuple(a for a in self.type_args if isinstance(a, TpyType))

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return RecursiveAliasInstanceType(
            self.qname, types, self.name, self.alias_info)

    def is_value_type(self) -> bool:
        key = (self.qname, self.type_args)
        if key in _evaluating_alias_value:
            return False
        _evaluating_alias_value.add(key)
        try:
            return self.substituted_body().is_value_type()
        finally:
            _evaluating_alias_value.discard(key)

    def is_send(self) -> bool:
        return False

    def is_sync(self) -> bool:
        return False

    def __str__(self) -> str:
        if self.type_args:
            return f"{self._short()}[{', '.join(str(a) for a in self.type_args)}]"
        return self._short()


def alternative_can_hold_none(t: 'TpyType', _seen: 'frozenset[int]' = frozenset()) -> bool:
    """Whether a value of type `t` can be None to Python: None itself, an
    optional (`inner | None`), a pointer, a type parameter (decided per
    instantiation), a union with such a member, or a recursive alias whose
    alternatives include one -- a wrapper holds None only through its
    members. Read by the `is None` render (`THIRIsNone.tests_held_none`,
    `union_holds_nested_none`) and the match refusals."""
    t = unwrap_qualifiers(t)
    if is_void_like_type(t) or isinstance(t, (OptionalType, PtrType, TypeParamRef)):
        return True
    if isinstance(t, AliasRef):
        decl = t.decl
        body = decl.body if decl is not None else None
        if body is None or body is PENDING_ALIAS_BODY:
            return True
        t = body
    alternatives = union_or_wrapper_alternatives(t)
    if alternatives is None or id(t) in _seen:
        return False
    seen = _seen | {id(t)}
    return any(alternative_can_hold_none(m, seen) for m in alternatives)


def union_holds_nested_none(t: 'TpyType') -> bool:
    """Whether a union (or a recursive alias's wrapper) has, besides any
    None member, an alternative that can itself be None to Python (an
    optional, a pointer, a wrapper holding None): its `is None` /
    `case None` test reads the value, not only the variant index."""
    members = union_or_wrapper_alternatives(t)
    return members is not None and any(
        not is_void_like_type(m) and alternative_can_hold_none(m) for m in members)


def is_recursive_alias_value(t: 'TpyType') -> bool:
    """Whether `t` is a recursive type alias's value: the alias named
    (`AliasRef`), an anchor's wrapper union or a generic instance."""
    t = unwrap_qualifiers(t)
    return isinstance(t, AliasRef) or t.needs_wrapper()


def nested_recursive_alias_member(t: 'TpyType') -> 'TpyType | None':
    """The first alternative of union (or wrapper) `t` that is itself a
    recursive type alias's value. Such a member can hold a value of any
    of its own members, so a test of the outer alternatives alone
    (`isinstance`, a class pattern, `case None`) has no answer."""
    members = union_or_wrapper_alternatives(t)
    return next((m for m in members or () if is_recursive_alias_value(m)), None)


def union_or_wrapper_alternatives(t: 'TpyType') -> 'tuple[TpyType, ...] | None':
    """The alternatives a value of type `t` may hold: a recursive alias's
    (`recursive_union_alternatives`), else a union's members; None for
    any other type."""
    t = unwrap_qualifiers(t)
    alternatives = recursive_union_alternatives(t)
    if alternatives is None and isinstance(t, UnionType):
        alternatives = t.members
    return alternatives


def recursive_union_alternatives(typ: 'TpyType') -> 'tuple[TpyType, ...] | None':
    """The variant alternatives behind a recursive-union wrapper, in the
    wrapper struct's std::variant ordering, or None if `typ` is not a
    recursive-union wrapper."""
    if isinstance(typ, RecursiveAliasInstanceType):
        return typ.alternatives()
    if isinstance(typ, UnionType):
        info = typ.wrapper_info()
        if info is not None:
            return info.full_members
    return None


def cpp_alternative(t: 'TpyType') -> 'TpyType | None':
    """The type naming the C++ alternative a union member of type `t` is:
    the member under its access and ownership wrappers, a `Literal` -- at
    any depth -- as its base type. None for a class, which is spelled
    qualified by its module where it is emitted, so two never share one."""
    t = repr_shape(t)
    if getattr(t, "is_user_record", False):
        return None
    return _literal_erased(t)


def _literal_erased(t: 'TpyType') -> 'TpyType':
    while isinstance(t, LiteralType):
        t = t.base_type
    return t.map_inner_types(_literal_erased)


def members_share_alternative(members: tuple['TpyType', ...]) -> bool:
    """Whether two of a union's `members` are one C++ alternative
    (`cpp_alternative`)."""
    alts = [a for a in map(cpp_alternative, members) if a is not None]
    return len(set(alts)) < len(alts)


@dataclass(frozen=True)
class UnionType(TpyType):
    """Union of multiple types: A | B | C -> std::variant<A, B, C>.

    Members are stored in canonical sorted order for deterministic eq/hash.
    NoneType is always first if present (maps to std::monostate).
    """
    members: tuple[TpyType, ...]
    # The anchor this union is the settled body of, by value: (defining
    # module, alias name). Part of equality and hash, so two anchors with
    # equal members are two types and the relation stays transitive; set
    # only on the exact settled body (never on `A | None` or `A | S`).
    wrapper_key: Optional[tuple[str, str]] = field(default=None, repr=False)
    # `A | None` over anchor A: the anchor whose body the non-None members
    # are. Part of equality and hash like `wrapper_key`, so `A | None` and
    # `B | None` over equal-member anchors stay two types; the members are
    # the flattened union's. Read by the None narrowing and the Optional rewrite.
    none_of: Optional[tuple[str, str]] = field(default=None, repr=False)
    # Identity, never equality. `denotes`: the alias declaration this union
    # was read as by name -- through renames (`type My = q.Tree`, `import
    # as`) and type-parameter substitution, never through a union expression
    # (`make_union` drops it). `alias_none_of`: the declaration `A` this
    # union is the flattened `A | None` of, read while A's recursion through
    # classes may still be undecided; the cycle's settle
    # (`sema.alias_settle`) makes it A's optional once A is recursive.
    denotes: Optional['TypeAliasInfo'] = field(default=None, compare=False, repr=False)
    alias_none_of: Optional['TypeAliasInfo'] = field(default=None, compare=False, repr=False)

    def wrapper_info(self) -> 'RecursiveUnionInfo | None':
        """Return the wrapper-struct identity if this union needs a C++
        wrapper (recursive alias), else None. Reads the active compiler's
        canonical `union_wrapper_index`; returns None outside a
        compilation context. Looks up by full members and, when None is
        a direct member, by the non-None subset so a narrowed-by-None
        type still resolves to the same wrapper."""
        compiler = get_current_compiler()
        if compiler is None:
            return None
        if self.wrapper_key is not None:
            by_key = compiler.wrapper_of_key.get(self.wrapper_key)
            if by_key is not None:
                return by_key
        index = compiler.union_wrapper_index
        if not index:
            return None
        info = index.get(self.members)
        if info is not None:
            return info
        if self.has_none_member():
            non_none = tuple(m for m in self.members if not is_void_like_type(m))
            return index.get(non_none)
        return None

    def needs_wrapper(self) -> bool:
        """True if this union requires a C++ wrapper struct (recursive alias)."""
        return self.wrapper_info() is not None

    def drop_runs_user_code(self) -> bool:
        return any(m.drop_runs_user_code() for m in self.members)

    def alias_cpp_name(self) -> 'str | None':
        """The alias this union is spelled by in the module being printed
        (a plain alias's `using`, a recursive alias's wrapper struct), None
        when it is spelled out."""
        env = active_render_env()
        alias = env.union_alias_names.get(self.members)
        if self.wrapper_key is not None:
            alias = env.wrapper_cpp_by_key.get(self.wrapper_key, alias)
        return alias

    def to_cpp(self) -> str:
        return self.to_cpp_with(lambda m: m.to_cpp())

    def to_cpp_with(self, member_cpp: 'Callable[[TpyType], str]') -> str:
        """The union's spelling, a spelled-out member rendered by
        `member_cpp`."""
        alias = self.alias_cpp_name()
        # A plain alias is a `using` of this very union: where a body
        # name may shadow the alias, the expansion is spelled, its
        # leaves qualified. A recursive alias names its wrapper struct.
        if alias is not None:
            info = self.wrapper_info()
            if not _qualify_shadowed_nominals:
                return alias
            if info is not None:
                return (shadowed_local_cpp_name(
                    f"{info.origin}.{info.name}") or alias)
        cpp_members = [
            spell_std("std::monostate") if is_void_like_type(m)
            else member_cpp(m)
            for m in self.members
        ]
        # Every union spells the TPy type that owns Python's comparison
        # rule -- the bare variant compares the alternative INDEX first,
        # which is wrong for a reference union's container element just as
        # it is for a value union's. One head at every position: the
        # ALTERNATIVES say whether this is the owning or the borrowing form,
        # and a union whose own members are all `Ptr[T]` needs no carve-out
        # because its alternatives already say "borrowed".
        return f"::tpy::Union<{', '.join(cpp_members)}>"

    def has_none_member(self) -> bool:
        return any(is_void_like_type(m) for m in self.members)

    def shares_alternative(self) -> bool:
        """Two members are one C++ alternative (`Literal["a"] |
        Literal["b"]`, `str | Literal["x"]`)."""
        return members_share_alternative(self.members)

    def is_value_type(self) -> bool:
        # Note: recursive union aliases (type Tree = int | list[Tree]) have
        # non-value members but their C++ wrapper struct IS a value type.
        # Codegen handles this via UnionType.needs_wrapper() overrides.
        return all(m.is_value_type() for m in self.members)

    def is_send(self) -> bool:
        return all(m.is_send() for m in self.members)

    def is_sync(self) -> bool:
        return all(m.is_sync() for m in self.members)

    def is_movable(self) -> bool:
        # A union holding a reference is a borrow form of pointers or a
        # recursive-alias wrapper moving its heap-held variant; a value
        # variant<...> moves iff every member moves.
        if not self.is_value_type():
            return True
        return all(m.is_movable() for m in self.members)

    def _uses_pointer_repr(self) -> bool:
        """Any member is a reference type. Private: outside this module a
        holder asks `union_borrow_form` and a member `member_is_pointer`, so
        no reader re-derives a member's form from the whole union."""
        return not self.is_value_type()

    def member_is_pointer(self, borrow: bool, m: 'TpyType') -> bool:
        """Whether member `m` is held as a pointer (`M*`) in this union at a
        holder that renders the borrow form (`borrow`) or the storage form.
        The union half of `TupleType._element_is_pointer_repr`. None
        (`std::monostate`) and a recursive-alias wrapper's members are never
        pointers; at a borrow every other member of a union holding a
        reference type is one (the sibling rule)."""
        if not borrow or is_void_like_type(m) or self.needs_wrapper():
            return False
        return self._uses_pointer_repr()

    def member_pointers(self, borrow: bool) -> tuple[bool, ...]:
        """Per variant index, `member_is_pointer` at a holder rendering the
        borrow form (`borrow`) or the storage form; empty for a recursive
        alias's wrapper, whose `.value` variant holds every member by
        value."""
        if self.needs_wrapper():
            return ()
        return tuple(self.member_is_pointer(borrow, m) for m in self.members)

    def to_cpp_ptr_variant(self, spell: 'Callable[[TpyType], str] | None' = None
                           ) -> str:
        """Return the borrow-form type: ::tpy::Union<Dog*, Cat*>. `spell`
        renders a member (default `to_cpp`; codegen passes its qualifying
        renderer for a cross-module member).

        The TPy type that owns Python's comparison rule AT A BORROW (through
        the pointee, identity when the pointee defines no `__eq__`), and that
        carries the borrow/storage verdict itself rather than leaving the
        runtime to infer it from the alternative shapes.

        Monostate members (None) stay as std::monostate.
        Does not use type aliases (aliases are for value variants only).
        """
        return self._borrow_cpp("", spell)

    def to_cpp_const_ptr_variant(
            self, spell: 'Callable[[TpyType], str] | None' = None) -> str:
        """Return the read-borrow form: ::tpy::Union<const Dog*, const Cat*>."""
        return self._borrow_cpp("const ", spell)

    def _borrow_cpp(self, const: str,
                    spell: 'Callable[[TpyType], str] | None') -> str:
        render = spell or (lambda m: m.to_cpp())
        cpp_members = [
            spell_std("std::monostate") if is_void_like_type(m)
            else f"{const}{render(m)}*" if self.member_is_pointer(True, m)
            else render(m)
            for m in self.members
        ]
        return f"::tpy::Union<{', '.join(cpp_members)}>"

    def to_cpp_param_type(self) -> str:
        # A recursive-alias wrapper is a single nominal struct, not a
        # pointer-variant; it follows the reference-type param convention
        # (mutable `X&`, const `const X&`, `param_decl_cpp`), checked
        # before uses_pointer_repr so a wrapper never renders as a ptr-variant.
        if self.needs_wrapper():
            return f"{self.to_cpp()}&"
        if union_borrow_form(self) is not None:
            return self.to_cpp_ptr_variant()
        return f"const {self.to_cpp()}&"

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        # A union of structural protocols with no None is one deduced
        # template parameter, bound by reference like a single protocol.
        if self.needs_wrapper() or (is_protocol_union(self) and not any(
                is_void_like_type(m) for m in self.members)):
            return ParamPassing.CONST_REF if signature_const else ParamPassing.MUT_REF
        if union_borrow_form(self) is not None:
            return ParamPassing.POINTER
        return ParamPassing.CONST_REF

    def held_by_value(self) -> tuple['TpyType', ...]:
        # Every member (in the storage form, or in the recursive alias's
        # wrapper around it); `None` has no C++ class.
        return tuple(m for m in self.members if not is_void_like_type(m))

    def param_decl_cpp(self, const: bool = False) -> str:
        if self.needs_wrapper():
            return f"{'const ' if const else ''}{self.to_cpp()}&"
        if union_borrow_form(self) is not None:
            # DEEP const: the const belongs on the pointees. On the by-value
            # borrow union itself it would freeze the union and nothing it
            # points at, and a const-bound source could not reach the slot at
            # all.
            return (self.to_cpp_const_ptr_variant() if const
                    else self.to_cpp_ptr_variant())
        return f"const {self.to_cpp()}&"

    def to_cpp_return(self) -> str:
        # A recursive-alias wrapper is a single nominal struct (not a
        # pointer-variant); it follows the reference-type return convention
        # (`X&`), with Own[X] required for fresh values.
        passing = self.return_passing()
        if passing is ReturnPassing.REFERENCE:
            return f"{self.to_cpp()}&"
        if passing is ReturnPassing.POINTER:
            return self.to_cpp_ptr_variant()
        return self.to_cpp()

    def to_cpp_return_const(self) -> str:
        passing = self.return_passing()
        if passing is ReturnPassing.REFERENCE:
            return f"const {self.to_cpp()}&"
        if passing is ReturnPassing.POINTER:
            return self.to_cpp_const_ptr_variant()
        return self.to_cpp()

    def return_passing(self) -> ReturnPassing:
        if self.needs_wrapper():
            return ReturnPassing.REFERENCE
        if union_borrow_form(self) is not None:
            return ReturnPassing.POINTER
        return ReturnPassing.VALUE

    def is_ref_param(self) -> bool:
        # A union holding a reference passes its pointer variant by value;
        # every other union is a value type.
        return False

    def param_needs_copy_for_reassign(self) -> bool:
        return False

    def __str__(self) -> str:
        # Prefer the user-spelled alias name when this union body matches
        # a registered type alias (`Shape = Circle | Rect` -> "Shape"
        # instead of "Circle | Rect"). Falls back to the expanded form
        # outside a compilation context or for unnamed unions.
        compiler = get_current_compiler()
        if self.wrapper_key is not None:
            return self.wrapper_key[1]
        if compiler is not None:
            display = compiler.union_display_names.get(self.members)
            if display is not None:
                return display
        return self.expanded_str()

    def expanded_str(self) -> str:
        """Always render as `A | B | ...`, ignoring any registered alias name.

        For diagnostics that suggest the structural form as an alternative
        ("Use `A | B` directly") -- using `str()` there would print the
        rejected alias name, contradicting the suggestion.
        """
        parts = [
            "None" if is_void_like_type(m) else str(m)
            for m in self.members
        ]
        return " | ".join(parts)

    def inner_types(self) -> tuple['TpyType', ...]:
        return self.members

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        rebuilt = make_union(*types)
        # A rewrite that leaves the members as they were keeps the anchor.
        if ((self.wrapper_key is not None or self.none_of is not None)
                and isinstance(rebuilt, UnionType)
                and rebuilt.members == self.members):
            return self
        if ((self.denotes is not None or self.alias_none_of is not None)
                and isinstance(rebuilt, UnionType) and rebuilt.members == self.members):
            return dc_replace(rebuilt, denotes=self.denotes,
                              alias_none_of=self.alias_none_of)
        return rebuilt


# validate_recursive_union_paths now lives in tpyc.cycle_detection so it can
# share _is_indirecting_type with the wider cycle walker without an inverted
# typesys -> cycle_detection lazy-import.


@dataclass(frozen=True)
class TupleType(TpyType):
    """Fixed-length tuple: tuple[T1, T2, ...] -> std::tuple<T1, T2, ...>."""
    element_types: tuple[TpyType, ...]

    def drop_runs_user_code(self) -> bool:
        return any(t.drop_runs_user_code() for t in self.element_types)

    def to_cpp(self) -> str:
        args = ", ".join(t.to_cpp() for t in self.element_types)
        return spell_std(f"std::tuple<{args}>")

    def to_cpp_stored(self) -> str:
        args = ", ".join(t.to_cpp_stored() for t in self.element_types)
        return spell_std(f"std::tuple<{args}>")

    def stored_form_differs(self) -> bool:
        return any(t.stored_form_differs() for t in self.element_types)

    def is_value_type(self) -> bool:
        return True

    def is_send(self) -> bool:
        return all(t.is_send() for t in self.element_types)

    def is_sync(self) -> bool:
        return all(t.is_sync() for t in self.element_types)

    def is_movable(self) -> bool:
        return all(t.is_movable() for t in self.element_types)

    def is_expensive_copy(self) -> bool:
        return any(t.is_expensive_copy() for t in self.element_types)

    def to_cpp_return(self) -> str:
        args = ", ".join(self._element_to_cpp_param(t, const=False) for t in self.element_types)
        return spell_std(f"std::tuple<{args}>")

    def to_cpp_return_const(self) -> str:
        args = ", ".join(self._element_to_cpp_param(t, const=True) for t in self.element_types)
        return spell_std(f"std::tuple<{args}>")

    def return_passing(self) -> ReturnPassing:
        return ReturnPassing.ELEMENTS

    def element_forms(self) -> tuple['ValueForm', ...]:
        """Per-element C++ value-category classification (see `ValueForm`)."""
        return tuple(e.value_form() for e in self.element_types)

    def has_ref_elements(self) -> bool:
        # A non-value element that is not moved-by-value (OWN) nor a generic
        # proxy (TYPE_PARAM) -- i.e. a borrowed reference or pointer-repr slot.
        return any(
            not e.is_value_type()
            and e.value_form() not in (ValueForm.OWN, ValueForm.TYPE_PARAM)
            for e in self.element_types
        )

    def has_own_element(self) -> bool:
        # An OWN element (`Own[T]`, `Own[T] | None`) owns its payload, so the
        # tuple takes ownership transfer even though `is_value_type()`
        # reports it True.
        return any(e.value_form() is ValueForm.OWN for e in self.element_types)

    def owned_elements(self) -> list[tuple[int, 'TpyType']]:
        """(index, payload) of each OWN element -- the elements
        `has_own_element` counts -- the payload read under its `Own` and
        any `readonly` there."""
        return [(i, unwrap_readonly(owned.wrapped))
                for i, e in enumerate(self.element_types)
                if e.value_form() is ValueForm.OWN
                and (owned := unwrap_optional_own(e)) is not None]

    def needs_frame_slot(self) -> bool:
        """Whether a frame field of this tuple may hold storage that is not
        default-constructible: an OWN element held by value. An
        `Own[T] | None` element is a `std::optional`, which always is."""
        return any(e.value_form() is ValueForm.OWN
                   and not isinstance(e, OptionalType)
                   for e in self.element_types)

    def has_nested_element(self, pred: 'Callable[[TpyType], bool]') -> bool:
        """Depth-first over the element tree: True if `pred` holds at any
        element position, here or inside a nested value tuple.

        The walker owns the DESCENT -- an element reaches a nested tuple
        through the readonly / ref / Own wrappers it may carry -- and `pred`
        owns the element test. They are separate because the two questions
        asked of an element differ: ownership is about the payload under an
        element's wrappers, while the borrow form is about the element as
        written (peeling `Own[Box]` to `Box` would answer a different
        question)."""
        for e in self.element_types:
            if pred(e):
                return True
            inner = unwrap_own(unwrap_readonly(unwrap_ref_type(e)))
            if isinstance(inner, TupleType) and inner.has_nested_element(pred):
                return True
        return False

    def has_nested_own_element(self) -> bool:
        """True if an element AT ANY DEPTH through nested value tuples owns
        its payload -- `Own[T]`, and `Own[T] | None` alike.

        The ownership-transfer question, not the frame-slot form question:
        a sink that owns this tuple consumes the source's owned members
        wherever they sit in the element tree. `has_own_element` stays
        direct-only because a frame field's own slot wrapping is decided by
        the outer tuple's own elements."""
        return self.has_nested_element(
            lambda e: unwrap_optional_own(
                unwrap_readonly(unwrap_ref_type(e))) is not None)

    def is_owned_movable(self) -> bool:
        # A "purely owned" tuple: at least one Own element and NO bare borrow
        # element (every non-value element is Own). Such a tuple has a single
        # storage form with no slot aliasing the caller, so the value IS owned
        # storage and an owning slot takes it as-is. A mixed owned+borrow
        # tuple (`tuple[Own[A], A]`) is excluded: an owning slot must
        # materialize its borrowed half first. Whether a PARAMETER takes the
        # tuple by ownership transfer is `param_takes_ownership`.
        return self.has_own_element() and not self.has_ref_elements()

    def is_mixed_own(self) -> bool:
        # The complement of is_owned_movable() among Own-carrying tuples: an
        # owned element AND a borrow element, so the tuple has no single form --
        # the owned half wants storage, the borrowed half a pointer. Every
        # owning sink must therefore materialize the borrowed half rather than
        # take the value as-is, which is what makes "is this tuple owned
        # storage?" answerable only by is_owned_movable(), never by
        # has_own_element().
        return self.has_own_element() and self.has_ref_elements()

    def has_pointer_repr_optional_element(self) -> bool:
        """True if any element is a pointer-repr OptionalType.

        Marks tuples that have distinct borrow form (`std::tuple<T*, ...>`)
        and storage form (`std::tuple<std::optional<T>, ...>`); a boundary
        between the two converts the tuple element by element
        (`convert.per_element`).
        """
        return any(f is ValueForm.PTR_OPTIONAL for f in self.element_forms())

    @staticmethod
    def _element_is_pointer_repr(e: 'TpyType') -> bool:
        """Whether element `e`'s borrow form is a bare pointer `T*` -- a
        pointer-repr Optional (nullable) or a plain non-value reference
        (record / list / dict / set; non-null).

        Excludes UnionType elements: a pointer-variant union (`Dog | Cat`)
        borrows as `::tpy::Union<A*, B*>` and a recursive-union wrapper as
        `X&` -- neither is a bare `T*`, and both keep their own borrow form and
        conversion path, not a tuple's bare-pointer element conversion."""
        form = e.value_form()
        if form is ValueForm.PTR_OPTIONAL:
            return True
        if form is ValueForm.BORROW_REF:
            peeled = unwrap_readonly(unwrap_ref_type(e))
            # TypeParamRef keeps its `val_or_ref_t<T>` proxy (resolved at C++
            # instantiation); a recursive-union wrapper keeps its nominal `X&`
            # form; a (pointer-variant) union keeps `::tpy::Union<A*,B*>`.
            if isinstance(peeled, (UnionType, TypeParamRef)):
                return False
            if peeled.needs_wrapper():
                return False
            return True
        return False

    @staticmethod
    def _element_is_val_or_ptr(e: 'TpyType') -> bool:
        """Whether element `e`'s borrow form is `val_or_ptr_t<T>` (or its
        const twin): an open `T`, a pointer at a reference instantiation."""
        return (isinstance(unwrap_readonly(unwrap_ref_type(e)), TypeParamRef)
                and e.value_form() in (ValueForm.TYPE_PARAM,
                                       ValueForm.BORROW_REF))

    def has_pointer_repr_element(self) -> bool:
        """True if any element's borrow form is a bare pointer `T*`.

        Generalizes `has_pointer_repr_optional_element` to also cover plain
        non-value (BORROW_REF) elements: both share one borrow representation
        (`std::tuple<T*, ...>`) distinct from storage form, so a boundary
        converts the tuple element by element: storage -> borrow lends each
        element, borrow -> storage copies each pointee in. Drives the
        storage<->pointer wrap sites."""
        return any(self._element_is_pointer_repr(e) for e in self.element_types)

    @staticmethod
    def _element_is_plain_value(e: 'TpyType') -> bool:
        """Whether element `e` is a plain value: no nested tuple, union,
        Optional, `Own` or open `T`."""
        p = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(e)))
        return (not isinstance(p, (TupleType, UnionType, OptionalType,
                                   OwnType, TypeParamRef))
                and p.is_value_type())

    @classmethod
    def _element_result_is_storage(cls, e: 'TpyType') -> bool:
        """Whether element `e` is a plain value whose result form is its
        storage (not a Literal-str's view)."""
        return (cls._element_is_plain_value(e)
                and unwrap_readonly(unwrap_ref_type(unwrap_send_sync(e)))
                .return_passing() is ReturnPassing.VALUE)

    def all_elements_plain_values(self) -> bool:
        """True if every element is a plain value, so the tuple's storage
        form holds each element as a scalar of its own."""
        return all(self._element_is_plain_value(e)
                   for e in self.element_types)

    def holds_result_form_payload(self) -> bool:
        """True if an async payload of this tuple is held in its result form
        (`to_cpp_return`), as the sync return is: every element a plain
        reference type (a `T*`), an open `T` (`val_or_ptr_t<T>`), or a
        plain value whose result form is its storage, and at least one of
        the first two. Every other tuple keeps its storage form, which
        equals the result form for a value / `Own` tuple; a nested tuple,
        union or Optional element has a form no await consumer holds yet."""
        lends = False
        for e in self.element_types:
            if (self._element_is_val_or_ptr(e)
                    or (self._element_is_pointer_repr(e)
                        and e.value_form() is ValueForm.BORROW_REF)):
                lends = True
            elif not self._element_result_is_storage(e):
                return False
        return lends

    def has_nested_pointer_repr_element(self) -> bool:
        """True if any element AT ANY DEPTH through nested value tuples is a
        bare-pointer borrow: a form question about the element tree, for the
        sites that convert between a tuple's borrow and storage forms. The
        copy diagnostics ask reference-ness instead (`reference_paths`), a
        union leaf included. `has_pointer_repr_element` deliberately stays
        direct-only because the outer tuple genuinely has no pointer slot of
        its own when the reference sits a level down -- every codegen form
        site must keep asking that shallower question."""
        return self.has_nested_element(self._element_is_pointer_repr)

    @staticmethod
    def element_borrows(e: 'TpyType') -> bool:
        """Whether this tuple's borrow form holds element `e` as a borrow of
        storage outside the tuple rather than by value: a borrowing view, or
        any borrow value form -- BORROW_REF (every non-value element: record,
        container, non-value union), PTR_OPTIONAL, or TYPE_PARAM (its
        `val_or_ptr_t` resolves to a pointer at a reference instantiation).
        Wider than `_element_is_pointer_repr`, which asks for a bare `T*`."""
        if _is_borrowing_view_type(e):
            return True
        return e.value_form() in (ValueForm.BORROW_REF, ValueForm.PTR_OPTIONAL,
                                  ValueForm.TYPE_PARAM)

    def has_open_proxy_element(self) -> bool:
        """True if a direct element is an open-`T` proxy (`val_or_ptr_t<T>`
        in the borrow form, `T` in storage)."""
        return any(self._element_is_val_or_ptr(e) for e in self.element_types)

    def has_copy_free_borrow_form(self) -> bool:
        """Whether a copy of this tuple's borrow form copies no referenced
        object and no buffer beyond what each element costs as a scalar
        local: every element a concrete pointer (`T*`) or a scalar
        `is_bufferless_scalar` accepts, or every element an open-`T` proxy
        or such a scalar -- `int` among them, whose limbs the copy
        duplicates exactly as an `int` local's copy does
        (`::tpy::BigInt y = x;`). A `str` element is not -- a `str` local
        from a parameter is a view, so the tuple copy would duplicate a
        buffer the scalar does not. An owned
        element (`tuple[A, Own[B]]`) copies its object; a proxy beside a
        `str` or a pointer (`tuple[T, str]`, `tuple[A, T]`) is outside too,
        since a `str` instantiation of the proxy holds a buffer."""
        if self.has_open_proxy_element():
            elem_ok = self._element_is_val_or_ptr
        elif self.has_pointer_repr_element():
            elem_ok = self._element_is_pointer_repr
        else:
            return False
        return all(elem_ok(e) or is_bufferless_scalar(e)
                   for e in self.element_types)

    def has_pointer_or_copy_free_borrow_form(self) -> bool:
        """True if a direct element's borrow form is a bare pointer
        (`has_pointer_repr_element`) or the whole borrow form is copy-free
        (`has_copy_free_borrow_form`)."""
        return (self.has_pointer_repr_element()
                or self.has_copy_free_borrow_form())

    def has_pointer_or_proxy_element(self) -> bool:
        """True if a direct element's borrow form is a pointer (`T*`) or an
        open-`T` proxy (`val_or_ptr_t<T>`): the tuple's borrow form may differ
        from its storage. Nested tuples, union elements and a value-bounded
        `T` (one form) are excluded; unlike `has_pointer_repr_element` it
        counts the open proxy. Which bindings take the borrow form is
        `has_copy_free_borrow_form`'s question."""
        return any(self._element_is_pointer_repr(e)
                   or self._element_is_val_or_ptr(e)
                   for e in self.element_types)

    def has_borrowing_element(self) -> bool:
        """True if an element at any depth through nested value tuples
        borrows (`element_borrows`): a copy of the tuple still aliases
        storage outside it."""
        return self.has_nested_element(self.element_borrows)

    @staticmethod
    def element_lends(slot: 'TpyType') -> bool:
        """Whether a tuple's borrow form holds what fills element slot `slot`
        as a borrow of storage outside the tuple: a borrowing element
        (`element_borrows`), or a nested tuple holding one."""
        bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(slot)))
        if isinstance(bare, TupleType):
            return bare.has_borrowing_element()
        return TupleType.element_borrows(bare)

    @staticmethod
    def element_holds_storage(slot: 'TpyType') -> bool:
        """Whether a tuple holds, BY VALUE at element slot `slot`, storage a
        view or reference can point into: an owned element (a `str`, an
        `Own[T]`) other than a bufferless scalar, or a nested tuple holding
        one. A tuple temporary built for a call owns that storage, so a
        result borrowing the tuple can point into what dies with it."""
        bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(slot)))
        if isinstance(bare, TupleType):
            return bare.has_nested_element(TupleType._element_owns_storage)
        return TupleType._element_owns_storage(bare)

    @staticmethod
    def _element_owns_storage(e: 'TpyType') -> bool:
        bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(e)))
        # has_nested_element descends into a nested tuple itself.
        if isinstance(bare, TupleType):
            return False
        return (not TupleType.element_borrows(bare)
                and not is_bufferless_scalar(bare))

    def _element_to_cpp_param(self, t: 'TpyType', const: bool) -> str:
        """C++ type for a tuple element in param/return (borrow) context.

        A non-value element borrows as a bare pointer `T*` / `const T*` (a
        reference can't be a `std::tuple` member, and pointer form is both
        constructible and aliasing). A pointer-variant union borrows as the
        const pointer variant `::tpy::Union<const A*, B const*>`: std::variant
        has no mutable->const converting ctor, so this form must match the
        call-site slot exactly (const is the read-borrow form). OptionalType of
        a non-value inner already lowers to `T*` via its own `to_cpp_return`.
        The `std::optional<T>` / value-`T` storage forms are reserved for
        field/storage contexts and reached via to_cpp() / to_cpp_stored()."""
        if self._element_is_pointer_repr(t) and t.value_form() is ValueForm.BORROW_REF:
            peeled = unwrap_ref_type(t)
            is_const = const or isinstance(peeled, ReadonlyType)
            base = unwrap_readonly(peeled).to_cpp()
            return f"const {base}*" if is_const else f"{base}*"
        # Generic element: val_or_ptr_t<T> (pointer sibling of val_or_ref_t) so
        # the instantiated slot matches the concrete borrow form (`T*` for
        # non-value T, `T` for value T). Plain val_or_ref_t would instantiate
        # to `T&`, which neither a std::tuple member nor a concrete pointer-form
        # caller can satisfy.
        core = unwrap_readonly(unwrap_ref_type(t))
        if self._element_is_val_or_ptr(t):
            peeled = unwrap_ref_type(t)
            is_const = const or isinstance(peeled, ReadonlyType)
            return f"{pointer_trait_cpp('val_or_ptr_t', is_const)}<{core.cpp_name}>"
        # A pointer-variant union element always borrows as the const pointer
        # variant: std::variant has no mutable->const converting ctor, so the
        # call-site slot (which uses union_convert (ref, read borrow)) and this param/return
        # form must agree on const pointees regardless of the surrounding const.
        if isinstance(core, UnionType) and not core.is_value_type():
            return t.to_cpp_return_const()
        return t.to_cpp_return_const() if const else t.to_cpp_return()

    def _param_spelling(self, const: bool) -> str:
        args = ", ".join(self._element_to_cpp_param(t, const=const) for t in self.element_types)
        if param_takes_ownership(self):
            # Rvalue ref so the callee can move the owned elements out --
            # mirrors Own[T] -> T&&. A body that only reads keeps the transfer
            # and makes the borrowed POINTEES const, never the tuple: a const
            # tuple could not be moved out of.
            return f"std::tuple<{args}>&&"
        return f"const std::tuple<{args}>&"

    def to_cpp_param_type(self) -> str:
        return self._param_spelling(const=False)

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        # `_param_spelling`: the transfer ignores `signature_const`.
        if param_takes_ownership(self):
            return ParamPassing.OWN
        return ParamPassing.CONST_REF

    def held_by_value(self) -> tuple['TpyType', ...]:
        return self.element_types

    def param_decl_cpp(self, const: bool = False) -> str:
        return self._param_spelling(const=const)

    def __str__(self) -> str:
        parts = ", ".join(str(t) for t in self.element_types)
        return f"tuple[{parts}]"

    def inner_types(self) -> tuple['TpyType', ...]:
        return self.element_types

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        return TupleType(types)


def resolve_int_literals(
    typ: TpyType,
    resolver: 'TpyType | Callable[[TpyType], TpyType]',
) -> TpyType:
    """Recursively resolve IntLiteralType (and FloatLiteralType) inside composite types.

    resolver can be a fixed type or a callable (e.g. default_int_for_literal)
    that maps IntLiteralType -> concrete int type.
    FloatLiteralType always resolves to FLOAT (float64).
    """
    def _resolve(t: TpyType) -> TpyType:
        if isinstance(t, IntLiteralType):
            return resolver(t) if callable(resolver) else resolver
        if isinstance(t, FloatLiteralType):
            return FLOAT
        return t.map_inner_types(_resolve)
    return _resolve(typ)


def make_union(*types: TpyType) -> TpyType:
    """Normalize a sequence of types into a canonical union form.

    - Flattens nested UnionType/OptionalType members
    - Deduplicates by structural equality
    - Single type collapses to itself
    - Single type + None -> OptionalType(T) (and OptionalType.__new__ may
      further collapse to PtrType when T is pointer-shaped; see that class
      for the pointer-inner collapse rule)
    - Multiple types +/- None -> UnionType(sorted..., [NoneType])
    """
    # Flatten nested unions and optionals
    flat: list[TpyType] = []
    has_none = False
    for t in types:
        if isinstance(t, UnionType):
            for m in t.members:
                if is_void_like_type(m):
                    has_none = True
                else:
                    flat.append(m)
        elif isinstance(t, OptionalType):
            has_none = True
            flat.append(t.inner)
        elif is_void_like_type(t):
            has_none = True
        else:
            flat.append(t)

    # Deduplicate preserving order.  `NominalType` equality includes
    # `_module_qname`, so two records with the same short name from
    # different modules (e.g. `pkg_a.Foo` vs `pkg_b.Foo`) are distinct
    # and survive the set-dedup.
    seen: set[TpyType] = set()
    deduped: list[TpyType] = []
    for t in flat:
        if t not in seen:
            seen.add(t)
            deduped.append(t)

    # Sort for canonical order. `str(t)` renders a NominalType's short name
    # only, so two same-short-name records / alias-instances from different
    # modules would tie and fall back to insertion order -- producing two
    # unequal, layout-incompatible variants for the same semantic union across
    # module boundaries. Break ties on the qualified name when available.
    deduped.sort(key=lambda t: (str(t), t.qualified_name() or ""))

    if len(deduped) == 0:
        # Only None members -- caller should handle this
        return VoidType()
    elif len(deduped) == 1 and not has_none:
        return deduped[0]
    elif len(deduped) == 1 and has_none:
        return OptionalType(deduped[0])
    else:
        members = ((NoneType(),) if has_none else ()) + tuple(deduped)
        # A union adding nothing to an anchor's body is that anchor
        # (`B | B`, `B | int32` over `type B = int32 | ...`); two different
        # anchors with these members leave the union anchorless.
        same = {t.wrapper_key: t for t in types
                if isinstance(t, UnionType) and t.wrapper_key is not None
                and t.members == members}
        if len(same) == 1:
            anchor = next(iter(same.values()))
            # A union expression is not a read of the anchor by name.
            return (dc_replace(anchor, denotes=None, alias_none_of=None)
                    if anchor.denotes is not None or anchor.alias_none_of is not None
                    else anchor)
        # `A | None` over one anchor, whatever else adds nothing to it
        # (`Opt | None`, `A | int32 | None`): A's optional.
        if has_none:
            keys = {t.wrapper_key for t in types
                    if isinstance(t, UnionType) and t.wrapper_key is not None
                    and t.members == members[1:]}
            keys |= {t.none_of for t in types
                     if isinstance(t, UnionType) and t.none_of is not None
                     and t.members == members}
            if len(keys) == 1:
                return UnionType(members, none_of=next(iter(keys)))
        return UnionType(members)


def alias_optional(member: TpyType, own_module: 'str | None') -> 'TpyType | None':
    """`member | None` where `member` (a union, under no qualifier) denotes
    another module's non-generic alias declaration D by name
    (`UnionType.denotes`): D's optional when D is recursive -- the form
    an imported recursive alias has; else the flattened union
    `make_union` gives, marked with D (`alias_none_of`) so an import cycle's
    settle makes it D's optional if D turns out recursive through classes
    -- in a peer that reads it, also through D's module's own alias body
    (`type Public = Expr | None`).
    None where the rule does not apply (`make_union` decides)."""
    decl = member.denotes if isinstance(member, UnionType) else None
    if (decl is None or decl.type_params
            or not is_published(decl, TypeAliasInfo.decl_module)):
        return None
    if decl.is_recursive:
        # This module's own recursive alias is rewritten by its module's post-pass
        # (`_fix_recursive_optional_annotations`).
        return None if decl.decl_module == own_module else OptionalType(member)
    flat = make_union(member, NoneType())
    if isinstance(flat, UnionType):
        return dc_replace(flat, alias_none_of=decl)
    return None


def union_none_narrow(union: UnionType) -> tuple[TpyType, TpyType]:
    """Compute narrowing facts for a nullable union's None check.

    Returns (non_none_type, none_type) where non_none_type is the union
    with NoneType/VoidType members removed.
    """
    non_none = [m for m in union.members if not is_void_like_type(m)]
    narrowed = make_union(*non_none)
    if union.none_of is not None and isinstance(narrowed, UnionType):
        narrowed = UnionType(narrowed.members, wrapper_key=union.none_of)
    return narrowed, NoneType()


def keep_anchor(old: 'TpyType', new: 'TpyType') -> 'TpyType':
    """`new`, a rewrite of `old`'s members (a generic member formed or
    finalized), still naming the anchor `old` names."""
    if not (isinstance(old, UnionType) and isinstance(new, UnionType) and new is not old
            and len(new.members) == len(old.members)):
        return new
    carried: dict[str, object] = {}
    if ((old.wrapper_key is not None or old.none_of is not None)
            and new.wrapper_key is None and new.none_of is None):
        carried.update(wrapper_key=old.wrapper_key, none_of=old.none_of)
    # The declaration a union is read as by name (an alias's body, a
    # rename) is an identity too.
    if ((old.denotes is not None or old.alias_none_of is not None)
            and new.denotes is None and new.alias_none_of is None):
        carried.update(denotes=old.denotes, alias_none_of=old.alias_none_of)
    return dc_replace(new, **carried) if carried else new


def narrow_union(subject: 'UnionType', kept: 'list[TpyType]') -> 'TpyType':
    """The union of the `kept` members of `subject`: `subject` itself when
    every member is kept, so an anchor's identity survives a test that
    excludes nothing."""
    if kept and set(kept) == set(subject.members):
        return subject
    return make_union(*kept)


def make_array(element_type: 'TpyType', size: 'int | TypeParamRef') -> 'NominalType':
    """Factory for Array[T, N]. Plain NominalType with qname tpy.Array;
    behavior (is_send/is_sync propagate from element, subscript_borrows,
    needs_explicit_element_target, cpp_formatter -> std::array<T, N>)
    comes from the TypeDef registry."""
    return NominalType(name="Array", type_args=(element_type, size),
                       _module_qname="tpy.Array")


def make_span(element_type: 'TpyType', is_readonly: bool = False) -> 'NominalType':
    """Factory for Span[T] / Span[readonly[T]]. Plain NominalType with qname
    tpy.Span; behavior (is_value_type=True, is_send=False, is_sync depends on
    readonly, cpp_formatter handling const) comes from the TypeDef registry."""
    if is_readonly and not isinstance(element_type, ReadonlyType):
        element_type = ReadonlyType(element_type)
    return NominalType(name="Span", type_args=(element_type,),
                       _module_qname="tpy.Span")


def span_is_readonly(t: 'TpyType') -> bool:
    """True if t is a Span whose element is wrapped in ReadonlyType."""
    from tpyc.type_def_registry import is_span
    return is_span(t) and isinstance(t.type_args[0], ReadonlyType)


def view_is_inherently_const(t: 'TpyType') -> bool:
    """Distinguish views a method can return from self's storage without
    handing out write access to it (a C++ `const` member may return them,
    `const_inferable`).

    A mutable Span[T] / SpanIter[T] hands the caller write access to self.
    StrView, BytesView, Span[readonly[T]], and SpanIter[readonly[T]] are
    inherently const, so they grant none; neither does an `Iterator` handle
    over a VALUE element (`Iterator[str]`), whose steps are copies whatever
    the receiver's const-ness.
    """
    from tpyc.type_def_registry import is_str_view_type, is_bytes_view_type, is_span_iter
    if is_str_view_type(t) or is_bytes_view_type(t):
        return True
    if span_is_readonly(t):
        return True
    if is_span_iter(t):
        return isinstance(t.type_args[0], ReadonlyType)
    if (isinstance(t, NominalType) and t.is_protocol
            and t.qualified_name() == "typing.Iterator" and t.type_args):
        # A value element is a copy per step -- unless the value is or
        # carries a mutable alias (a `Span[T]`, a `Ptr[T]`, a tuple holding
        # one), which const would turn into its readonly twin like the
        # SpanIter arm above.
        elem = t.type_args[0]
        return isinstance(elem, TpyType) and _value_carries_no_mutable_alias(elem)
    return False


def _value_carries_no_mutable_alias(t: 'TpyType') -> bool:
    """A VALUE type whose copy aliases nothing mutable: not a pointer, not a
    non-readonly borrowing view, and no tuple element that is one."""
    from tpyc.type_def_registry import is_borrowing_view_type
    if not t.is_value_type() or t.is_pointer():
        return False
    if is_borrowing_view_type(t) and not view_is_inherently_const(t):
        return False
    if isinstance(t, TupleType):
        return all(_value_carries_no_mutable_alias(e) for e in t.element_types)
    return True


def span_inner_element(t: 'TpyType') -> 'TpyType':
    """Unwrapped element type of a Span (strips ReadonlyType). Caller must
    have confirmed `is_span(t)`."""
    return unwrap_readonly(t.type_args[0])


def span_as_const(t: 'TpyType') -> 'NominalType':
    """Return a const variant (Span[readonly[T]]) of a Span. No-op if already readonly."""
    if span_is_readonly(t):
        return t
    return make_span(ReadonlyType(t.type_args[0]))


def span_as_mutable(t: 'TpyType') -> 'NominalType':
    """Return a mutable (Span[T]) variant. No-op if already mutable."""
    if not span_is_readonly(t):
        return t
    return make_span(span_inner_element(t))


def make_varargs(element_type: 'TpyType', is_readonly: bool = False) -> 'NominalType':
    """Factory for the *args body view varargs[T] / varargs[readonly[T]].
    Plain NominalType with qname `tpy.varargs`; behavior comes from the
    TypeDef registry. Distinct from Span so it never coerces to std::span."""
    if is_readonly and not isinstance(element_type, ReadonlyType):
        element_type = ReadonlyType(element_type)
    return NominalType(name="varargs", type_args=(element_type,),
                       _module_qname="tpy.varargs")


def varargs_is_readonly(t: 'TpyType') -> bool:
    """True if t is a varargs whose element is wrapped in ReadonlyType."""
    from tpyc.type_def_registry import is_varargs
    return is_varargs(t) and isinstance(t.type_args[0], ReadonlyType)


def _pack_const(whole_readonly: bool, pack: object) -> bool:
    return isinstance(pack, TpyType) and (
        whole_readonly or varargs_is_readonly(unwrap_ref_type(pack)))


def pack_emits_const(fi: 'FunctionInfo | None', slot: 'TpyType | None') -> bool:
    """Whether a call's `*args` pack at `slot` is emitted `varargs<const T>`:
    the callee's pack declared readonly, or the callee declared
    whole-readonly (`declares_whole_readonly`), else (no FunctionInfo) the
    declared slot."""
    if fi is not None:
        va = next((p for p in fi.params if p.is_variadic), None)
        return va is not None and _pack_const(fi.declares_whole_readonly, va.type)
    return _pack_const(False, slot)


class PackOwner(Protocol):
    """What `vararg_pack_is_const` reads off a body's declaration (a
    `TpyFunction`): its parameters, whose types may still be unresolved
    references, and its `*args` pack's name."""
    @property
    def params(self) -> Sequence[tuple[str, object]]: ...
    @property
    def vararg_name(self) -> str | None: ...


def vararg_pack_is_const(name: str, func: PackOwner) -> bool:
    """Whether `name` is body `func`'s `*args` pack and its ELEMENTS are
    const: emitted `varargs<const T>` (`pack_emits_const` of the body,
    whose pack a whole-readonly declaration made readonly at body analysis).
    A pack's const-ness is not its parameter's declared const
    (`ParamDecl.const`); a consumer asking that alone spells a mutable
    borrow out of a const element."""
    if func.vararg_name is None or name != func.vararg_name:
        return False
    return _pack_const(False, next((t for n, t in func.params if n == name), None))


def varargs_as_const(t: 'TpyType') -> 'NominalType':
    """Const variant (varargs[readonly[T]]) of a varargs. No-op if already
    readonly. Parallels span_as_const but preserves the varargs qname so a
    readonly-inferred *args slot does not silently become a Span."""
    if varargs_is_readonly(t):
        return t
    return make_varargs(ReadonlyType(t.type_args[0]))


def make_span_iter(element_type: 'TpyType') -> 'NominalType':
    """Factory for SpanIter[T]. Produces a plain NominalType with qname
    `tpy.SpanIter`; behavior (is_value_type, is_send=False, is_sync=False,
    const-aware cpp_formatter) comes from the TypeDef registry."""
    return NominalType(name="SpanIter", type_args=(element_type,),
                       _module_qname="tpy.SpanIter")


def make_iterator(element_type: 'TpyType') -> 'NominalType':
    return NominalType(name="Iterator", type_args=(element_type,),
                       is_protocol=True, _module_qname="typing.Iterator")


def make_iterable(element_type: 'TpyType') -> 'NominalType':
    return NominalType(name="Iterable", type_args=(element_type,),
                       is_protocol=True, _module_qname="typing.Iterable")


def make_awaitable(awaited_type: 'TpyType') -> 'NominalType':
    """Factory for the structural protocol Awaitable[T] (tpy.coro.Awaitable).
    Used at sites that need the bare `__poll__`-shaped protocol -- e.g.
    `__anext__` / `__aenter__` / `__aexit__` return-type unwrapping where
    user types might legitimately implement just `__poll__`. The result
    type of an `async def` call is `Cancellable[T]` instead (see
    `make_cancellable`), which is a structural extension of Awaitable."""
    from tpyc import qnames
    return NominalType(name="Awaitable", type_args=(awaited_type,),
                       is_protocol=True,
                       _module_qname=qnames.AWAITABLE)


def make_cancellable(awaited_type: 'TpyType') -> 'NominalType':
    """Factory for the @dynamic protocol Cancellable[T] (tpy.coro.Cancellable).
    Used as the sema-visible return type of `async def f() -> T` so that
    callers expecting `Own[Cancellable[T]]` (e.g. `create_task`,
    `wait_for`) can match the call result; codegen still emits a concrete
    `__coro_<funcname>` struct that auto-implements `cancel()` (mirrors
    generator `Iterator[T]` return + concrete `__gen_<funcname>` factory).
    Cancellable structurally extends Awaitable via its `__poll__` member,
    so `await coro` and other Awaitable-consumer sites continue to work."""
    from tpyc import qnames
    # Own is a return-ABI decoration, not part of what type the awaited
    # result is: `-> Own[C]` and `-> C` both await to a C. Normalizing it
    # out here lets an Own-returning coro match `Own[Cancellable[T]]`
    # consumers (run / create_task / wait_for) at T=C; the borrow-vs-own
    # distinction lives on `FunctionInfo.async_inner_return`.
    if isinstance(awaited_type, OwnType):
        awaited_type = awaited_type.wrapped
    # is_dynamic_protocol matches the lib declaration (tpy.coro.Cancellable
    # is @dynamic); without it is_dyn_protocol() disagrees with the
    # registry's protocol_info and Own[Cancellable[T]] renders as the
    # structural-protocol placeholder instead of unique_ptr<P>.
    return NominalType(name="Cancellable", type_args=(awaited_type,),
                       is_protocol=True,
                       is_dynamic_protocol=True,
                       _module_qname=qnames.CANCELLABLE)


@dataclass(frozen=True)
class ConcreteFrameType(NominalType):
    """A generator or coroutine object whose concrete frame struct is
    statically known (the result of binding a direct generator /
    async-def call).

    A subtype of the protocol the frame implements (`Iterator[T]` /
    `Cancellable[T]`), so every conformance, compat and diagnostic path
    treats it as that protocol; the concreteness is a REPRESENTATION fact:
    the value is one frame object, a non-copyable reference type (a
    generator object is aliased the way a record is; a coroutine handle
    still moves on a second binding). Never printed to users (renders as the
    protocol via the inherited __str__); has no self-contained C++
    spelling -- codegen names the frame struct.
    """
    # Identity fields participate in equality: two DIFFERENT functions'
    # frames must compare unequal (a branch-join merge collapsing them
    # would bind one frame type's storage to the other's object).
    frame_func_name: str = ""
    # Methods: the receiver's owner NominalType (carries the class-level
    # type args the struct name needs). None for free functions.
    frame_owner: 'NominalType | None' = None
    frame_inferred_type_args: 'tuple[TpyType, ...] | None' = None
    # Defining module when it differs from the binding module (qualifies
    # the struct name with the callee's C++ namespace).
    frame_module_qual: 'str | None' = None
    # The function whose frame this is, for what destroying one may run.
    frame_fi: 'FunctionInfo | None' = field(
        default=None, compare=False, hash=False, repr=False)

    def drop_runs_user_code(self) -> bool:
        fi = self.frame_fi
        return fi is None or fi.root.frame_close_runs_user_code is not False

    def is_value_type(self) -> bool:
        return False

    def to_cpp(self) -> str:
        raise RuntimeError(
            f"{type(self).__name__} has no self-contained C++ spelling; "
            f"render via codegen's type_to_cpp (frame struct naming)")

    def with_inner_types(self, types: tuple['TpyType', ...]) -> 'TpyType':
        # NominalType's override reconstructs a plain NominalType, which
        # would silently strip the frame identity if a generic-substitution
        # walk ever traverses one of these. Preserve every field.
        base = super().with_inner_types(types)
        return dc_replace(self, type_args=base.type_args)


@dataclass(frozen=True)
class ConcreteCoroType(ConcreteFrameType):
    """A coroutine handle with a known frame struct: erased to
    unique_ptr<Cancellable<T>> only at typed boundaries (create_task/run
    args, Own[Cancellable[T]] params/returns)."""
    # Awaiting this handle yields a borrow (pointer Poll payload aliasing
    # caller-durable storage), per the callee's declared-return form. A
    # borrow-result handle is direct-await-only: it must never erase to
    # Own[Cancellable[T]] (task results are owned slots).
    result_is_borrow: bool = False


@dataclass(frozen=True)
class ConcreteGenType(ConcreteFrameType):
    """A generator object with a known frame struct (`g = gen()`)."""


def frame_module_qual(fi: 'FunctionInfo', current_module: 'str | None'
                      ) -> 'str | None':
    """The module a free generator or coroutine function's frame struct is
    spelled in, where it is not the current one: a specialization of a
    generic is defined where its root is."""
    origin = fi.root.originating_module
    return origin if origin is not None and origin != current_module else None


def make_concrete_coro(awaited_type: 'TpyType', func_name: str,
                       owner: 'NominalType | None' = None,
                       inferred_type_args: 'tuple[TpyType, ...] | None' = None,
                       module_qual: 'str | None' = None,
                       result_is_borrow: bool = False,
                       fi: 'FunctionInfo | None' = None) -> 'ConcreteCoroType':
    from tpyc import qnames
    return ConcreteCoroType(
        name="Cancellable", type_args=(awaited_type,),
        is_protocol=True, is_dynamic_protocol=True,
        _module_qname=qnames.CANCELLABLE,
        frame_func_name=func_name, frame_owner=owner,
        frame_inferred_type_args=inferred_type_args,
        frame_module_qual=module_qual,
        frame_fi=fi.root if fi is not None else None,
        result_is_borrow=result_is_borrow)


def make_concrete_gen(iterator: 'NominalType', func_name: str,
                      owner: 'NominalType | None' = None,
                      inferred_type_args: 'tuple[TpyType, ...] | None' = None,
                      module_qual: 'str | None' = None,
                      fi: 'FunctionInfo | None' = None) -> 'ConcreteGenType':
    """The concrete frame of a generator call typed `iterator`
    (`typing.Iterator[T]`)."""
    return ConcreteGenType(
        name=iterator.name, type_args=iterator.type_args,
        is_protocol=iterator.is_protocol,
        _module_qname=iterator._module_qname,
        is_dynamic_protocol=iterator.is_dynamic_protocol,
        frame_func_name=func_name, frame_owner=owner,
        frame_inferred_type_args=inferred_type_args,
        frame_module_qual=module_qual,
        frame_fi=fi.root if fi is not None else None)


# Singleton for the non-generic Waker type. Registered as a value-type
# nominal so user code can declare `def poll(self, w: Waker) -> Poll[T]`.
WAKER = NominalType(name="Waker", type_args=(),
                    _module_qname="tpy.coro.Waker")


def make_range(element_type: 'TpyType') -> 'NominalType':
    """Factory for Range[T]. Plain NominalType with qname builtins.Range;
    behavior (is_value_type=True, cpp_formatter -> ::tpy::Range<T>) comes
    from the TypeDef registry."""
    return NominalType(name="Range", type_args=(element_type,),
                       _module_qname="builtins.Range")


def is_readonly_span(typ: 'TpyType') -> bool:
    """Check if a type is a read-only span (Span[readonly[T]])."""
    return span_is_readonly(typ)


def make_list(element_type: 'TpyType') -> 'NominalType':
    """Factory for list[T]. Plain NominalType with qname builtins.list;
    behavior (is_send from element, is_sync=False, subscript_borrows=True,
    cpp_formatter -> std::vector<T>) comes from the TypeDef registry."""
    return NominalType(name="list", type_args=(element_type,),
                       _module_qname="builtins.list")


def make_dict(key_type: 'TpyType', value_type: 'TpyType') -> 'NominalType':
    """Factory for dict[K, V]. Plain NominalType with qname builtins.dict;
    behavior (is_send, is_sync=False, subscript_borrows=True, element_of=V,
    cpp_formatter -> ::tpy::ordered_map<K, V>) comes from the registry."""
    return NominalType(name="dict", type_args=(key_type, value_type),
                       _module_qname="builtins.dict")


def make_set(element_type: 'TpyType') -> 'NominalType':
    """Factory for set[T]. Produces a plain NominalType with qname
    `builtins.set`; behavior (is_send=element.is_send(), is_sync=False,
    cpp_formatter -> ::tpy::ordered_set<T>) comes from the TypeDef registry."""
    return NominalType(name="set", type_args=(element_type,),
                       _module_qname="builtins.set")


def make_dict_keys_view(key_type: 'TpyType', value_type: 'TpyType') -> 'NominalType':
    """Factory for `dict.keys()` view type. Produces a plain NominalType
    with qname `builtins.dict_keys`; behavior comes from the TypeDef
    registry (is_value_type=True, is_send/is_sync=False) and the stub
    (`@native("tpy::dict_keys_view")`)."""
    return NominalType(name="dict_keys", type_args=(key_type, value_type),
                       _module_qname="builtins.dict_keys")


def make_dict_values_view(key_type: 'TpyType', value_type: 'TpyType') -> 'NominalType':
    return NominalType(name="dict_values", type_args=(key_type, value_type),
                       _module_qname="builtins.dict_values")


def make_dict_items_view(key_type: 'TpyType', value_type: 'TpyType') -> 'NominalType':
    return NominalType(name="dict_items", type_args=(key_type, value_type),
                       _module_qname="builtins.dict_items")


@dataclass(frozen=True)
class UnknownElementType(TpyType):
    """Sentinel for empty container literals whose element type is not yet known.

    Used as the element/key/value type for PendingListType and PendingDictType
    created from empty literals ([], {}, list(), dict()). The actual type is
    inferred from subsequent usage and stored in the corresponding info object.
    """

    def to_cpp(self) -> str:
        raise RuntimeError("UnknownElementType should be resolved before codegen")

    def __str__(self) -> str:
        return "???"


UNKNOWN_ELEMENT = UnknownElementType()


def contains_unknown_element(t: 'TpyType | int') -> bool:
    """Whether `t` holds, at any depth, an empty literal's element type
    nothing decided yet."""
    if isinstance(t, UnknownElementType):
        return True
    if not isinstance(t, TpyType):
        return False
    if isinstance(t, NominalType) and t.type_args:
        return any(contains_unknown_element(a) for a in t.type_args)
    return any(contains_unknown_element(i) for i in t.inner_types())


def contains_pending_num(t: TpyType) -> bool:
    """Whether `t` is, or holds at any depth, a pending number."""
    if isinstance(t, PendingNumType):
        return True
    return any(contains_pending_num(i) for i in t.inner_types())


# The steps from a container to its parts: a list's or set's element, a
# dict's key and value (a tuple member is its index).
ELEM = "elem"
KEY = "key"
VALUE = "value"


@dataclass(frozen=True)
class PendingContainerType(TpyType):
    """A list, dict or set literal bound to a function local whose type is
    not decided yet: its record (`ContainerLiteralInfo`, by `literal_id`)
    resolves it once the function is analyzed. Its parts are at `STEPS`.
    Parts that hold a pending number at any depth name the record's cells
    (`tpyc/sema/pending_num.py`), which the settle sweeps reach through
    `inner_types`; any other part is the literal's own snapshot, resolved
    with the literal and not by a type walk."""
    KIND = ""
    STEPS = ()
    # The dataclass fields holding the parts, in `STEPS` order.
    PART_FIELDS = ()

    def __post_init__(self) -> None:
        # The container owns its parts whatever expression decided them, so
        # a source's borrow or ownership marker never reaches the slot type
        # (`Ref[P]` would spell a container of references).
        for f in self.PART_FIELDS:
            object.__setattr__(self, f, owned_element_type(getattr(self, f)))

    # How an annotation hint names a container of this kind that has no
    # name of its own, and spells its empty and its written initializer.
    HINT_NAME = ""
    INITS = ("", "")

    @classmethod
    def declares(cls, other: TpyType) -> bool:
        """Whether declared container `other` is one a literal of this
        kind can be stored as."""
        raise NotImplementedError

    @classmethod
    def written_as(cls) -> tuple[type, ...]:
        """The literals a container of this kind is written as (a method:
        the parse nodes import this module)."""
        raise NotImplementedError

    @classmethod
    def new_record(cls, literal_id: int, expr: 'TpyExpr',
                   **fields: Any) -> 'ContainerLiteralInfo':
        """A record of a literal of this kind whose parts are not known
        yet."""
        raise NotImplementedError

    def parts(self) -> tuple[TpyType, ...]:
        raise NotImplementedError

    def with_parts(self, parts: tuple[TpyType, ...]) -> 'PendingContainerType':
        raise NotImplementedError

    def part(self, step: str) -> TpyType:
        return self.parts()[self.STEPS.index(step)]

    def spelled(self, parts: tuple[TpyType, ...]) -> TpyType:
        """The container a literal of this kind holding `parts` is, as the
        source spells it (a list literal's storage is decided apart)."""
        raise NotImplementedError

    def inner_types(self) -> tuple[TpyType, ...]:
        parts = self.parts()
        if any(contains_pending_num(p) for p in parts):
            return parts
        return ()

    def with_inner_types(self, types: tuple[TpyType, ...]) -> 'TpyType':
        return self.with_parts(tuple(types))

    def value_ops_run_user_code(self) -> bool:
        # The builtin container it settles to runs user code only through
        # its parts.
        return any(p.value_ops_run_user_code() for p in self.parts())

    def to_cpp(self) -> str:
        raise RuntimeError(f"{type(self).__name__} should be resolved before "
                           f"codegen (literal_id={self.literal_id})")

    def qualified_name(self) -> Optional[str]:
        return f"builtins.{self.KIND}"


def bound_as_spelled(t: TpyType, *, lists: bool) -> TpyType:
    """What container literal type `t`, not decided yet, binds a type
    parameter as: the container it spells. With `lists` False a list
    literal stays itself, its storage (Array or list) still open. Any
    other type is itself."""
    if not isinstance(t, PendingContainerType) or (
            not lists and isinstance(t, PendingListType)):
        return t
    return t.spelled(t.parts())


@dataclass(frozen=True)
class PendingListType(PendingContainerType):
    """Unresolved list literal type - becomes Array or list based on usage.

    This type is assigned to list literals in function-local contexts during
    the first analysis phase. After analyzing the full function, we resolve
    pending types based on collected usage information (mutation, parameter passing).
    """
    element_type: TpyType
    size: int
    # None: a list ranked as built (`as_ranked_list`).
    literal_id: int | None
    KIND = "list"
    STEPS = (ELEM,)
    PART_FIELDS = ("element_type",)
    HINT_NAME = "xs"
    INITS = ("[]", "[...]")

    @classmethod
    def declares(cls, other: TpyType) -> bool:
        from .type_def_registry import is_list, is_span, is_array
        return is_list(other) or is_span(other) or is_array(other)

    @classmethod
    def written_as(cls) -> tuple[type, ...]:
        from .parse.nodes import TpyArrayLiteral, TpyListRepeat
        return (TpyArrayLiteral, TpyListRepeat)

    @classmethod
    def new_record(cls, literal_id: int, expr: 'TpyExpr',
                   **fields: Any) -> 'ListLiteralInfo':
        fields.setdefault("size", 0)
        return ListLiteralInfo(literal_id=literal_id, expr=expr,
                               element_type=UNKNOWN_ELEMENT, **fields)

    def parts(self) -> tuple[TpyType, ...]:
        return (self.element_type,)

    def with_parts(self, parts: tuple[TpyType, ...]) -> 'PendingListType':
        return PendingListType(parts[0], self.size, self.literal_id)

    def spelled(self, parts: tuple[TpyType, ...]) -> TpyType:
        return make_list(parts[0])

    def get_element_type(self) -> Optional[TpyType]:
        return self.element_type

    def __str__(self) -> str:
        return f"PendingList[{self.element_type}, {self.size}]#{self.literal_id}"


@dataclass(frozen=True)
class ListRepeatType(TpyType):
    """Lazy list repeat type -- [val]*N that hasn't been materialized.

    Produced by _resolve_pending_list_types when a list repeat with variable
    count is never mutated or passed to a container param. Conforms to
    Iterable[T], Sized, NativeIterable[T]. Materializes to list[T] or
    Array[T, N] when assigned to those types.
    """
    element_type: TpyType

    def to_cpp(self) -> str:
        return f"::tpy::repeat_range<{self.element_type.to_cpp()}>"

    def get_element_type(self) -> Optional[TpyType]:
        return self.element_type

    def __str__(self) -> str:
        return f"repeat[{self.element_type}]"

    def qualified_name(self) -> Optional[str]:
        return None


@dataclass(frozen=True)
class GenExprType(TpyType):
    """Generator expression type -- lazy iterable producing T.

    Internal type, not user-facing. Satisfies Iterable[T].
    The C++ type is the frame of the generator function sema builds for the
    expression (auto-deduced where it is bound).
    """
    element_type: TpyType

    def get_element_type(self) -> Optional[TpyType]:
        return self.element_type

    def to_cpp(self) -> str:
        return "auto"

    def __str__(self) -> str:
        return f"<genexpr>[{self.element_type}]"

    def qualified_name(self) -> Optional[str]:
        return None


@dataclass(frozen=True)
class CallableType(TpyType):
    """Callable[[ParamType, ...], ReturnType] or Fn[[ParamType, ...], ReturnType].

    Two modes distinguished by `is_template`:
    - is_template=False (Callable): type-erased via std::function; valid in
      all positions (params, fields, returns, containers, locals).
    - is_template=True (Fn): zero-cost template parameter with a requires
      clause. Valid only in function parameter position; to_cpp is an error
      because Fn params are rendered as template parameters, not concrete
      types.
    """
    param_types: tuple[TpyType, ...]
    return_type: TpyType
    is_template: bool = False

    @staticmethod
    def _callable_param_cpp(t: 'TpyType') -> str:
        """C++ type for a parameter in a std::function / Fn requires signature.

        Uses to_cpp_param_type() for types that override it (str -> string_view,
        BigInt -> const BigInt&). Non-value params spell MUTABLE ref unless
        wrapped readonly[...]: a callable contract says nothing about mutation,
        so the callback must be allowed to mutate (CPython semantics), and the
        permissive C++ direction is mutable -- a const-ref-taking callee
        converts into a mutable-ref std::function slot, not vice versa.
        readonly[T] params keep const ref (the explicit non-mutating contract).
        """
        if isinstance(t, ReadonlyType):
            cpp = t.wrapped.to_cpp_param_type()
            if not t.wrapped.is_value_type() and not cpp.startswith("const "):
                return f"const {t.wrapped.to_cpp()}&"
            return cpp
        cpp = t.to_cpp_param_type()
        if not t.is_value_type() and cpp.startswith("const "):
            return f"{t.to_cpp()}&"
        return cpp

    def contract_return(self) -> TpyType:
        """The return a call through this callable hands back, read as a
        `def`'s declared return: a bare reference type is a borrow
        (`Ref`), `readonly[R]` a const one, `Own[R]` a fresh value. A
        return that is an open type parameter keeps its spelling: each
        instantiation's own convention answers it."""
        if self.returns_open():
            return self.return_type
        return make_ref(self.return_type)

    def closure_return(self) -> TpyType:
        """The result a closure implementing this contract (a lambda at
        the slot) hands back: `contract_return`, with a const borrow
        (`readonly[R]`) as the borrow it is (`Ref[readonly[R]]`)."""
        contract = self.contract_return()
        if isinstance(contract, ReadonlyType) and self.returns_reference():
            return RefType(contract)
        return contract

    def returns_open(self) -> bool:
        """THE question whether this callable's return is an open type
        parameter (`is_open_type_param_return`): an `Own[T]` is not one, its
        form is decided; a substituted one is what its type argument says
        (`P` a borrow, `Own[P]` a fresh value)."""
        return is_open_type_param_return(self.return_type)

    def returns_reference(self) -> bool:
        """A call through this callable hands back a C++ reference, as a
        call to a def declaring its `contract_return` does (the sync call
        convention, `_sync_result_is_reference`)."""
        return (not self.returns_open()
                and _sync_result_is_reference(self.contract_return(), None))

    def result_form(self) -> 'CallableResultForm':
        """THE form a call through this callable hands its result back in:
        its def twin's return form for the type as written
        (`callable_result_form`). Every reader of a callable's result form
        reads this."""
        return callable_result_form(self.return_type)

    def returns_borrow(self) -> bool:
        """Rule R: the result is a borrow of the arguments, a C++
        reference or a pointer form (`result_form` BORROW)."""
        return self.result_form() is CallableResultForm.BORROW

    def hands_storage(self) -> bool:
        """Whether a call through this callable hands its result out in its
        storage form (`result_form` STORAGE). A bare open result is a
        std::function's value and a template's `val_or_ref_t<U>`; a result
        returned by value in a form of its own (a view) is a std::function's
        value and a template callee's own."""
        form = self.result_form()
        if form is CallableResultForm.STORAGE:
            return True
        if form in (CallableResultForm.OPEN_BARE, CallableResultForm.BY_VALUE):
            return not self.is_template
        return False

    def returns_owned_object(self) -> bool:
        """A call through this callable hands back a fresh object of a
        reference type by value (`Own[R]`)."""
        ret = unwrap_readonly(self.return_type)
        return (not self.returns_open() and isinstance(ret, OwnType)
                and not ret.wrapped.is_value_type()
                and not contains_type_param(ret))

    def _std_function_sig(self) -> str:
        representation = classify_result_representation(
            self.return_type, position=ResultPosition.ERASED_CALLABLE)
        # An open return hands back what its instantiation says: a borrow at
        # `U = P`, the value at `U = Own[P]` (`val_or_ref_t<U>`).
        form = self.result_form()
        ret = ("void" if representation is ResultRepresentation.ERASED_VOID
               else self.return_type.to_cpp()
               if form in (CallableResultForm.STORAGE,
                           CallableResultForm.BY_VALUE)
               else self.contract_return().to_cpp_return())
        params = ", ".join(self._callable_param_cpp(t) for t in self.param_types)
        return spell_std(f"std::function<{ret}({params})>")

    def to_cpp(self) -> str:
        if self.is_template:
            raise RuntimeError(
                "CallableType(is_template=True).to_cpp() should not be called "
                "directly; Fn params use template codegen"
            )
        return self._std_function_sig()

    def to_cpp_param_type(self) -> str:
        return f"const {self._std_function_sig()}&"

    def param_passing(self, signature_const: bool = False) -> 'ParamPassing':
        # A `Fn` param is a template parameter of its own; the const form
        # (a constructor param) takes the std::function by value.
        if self.is_template:
            return ParamPassing.TRAIT
        return ParamPassing.VALUE if signature_const else ParamPassing.CONST_REF

    def param_decl_cpp(self, const: bool = False) -> str:
        if const:
            return super().param_decl_cpp(True)
        return f"const {self._std_function_sig()}&"

    def is_value_type(self) -> bool:
        return True

    def is_send(self) -> bool:
        # The erased closure may capture non-Send state; opting in is via
        # the Send[Callable[...]] wrapper checked at the construction site.
        return False

    def is_sync(self) -> bool:
        return False

    def inner_types(self) -> tuple[TpyType, ...]:
        return self.param_types + (self.return_type,)

    def with_inner_types(self, types: tuple[TpyType, ...]) -> 'TpyType':
        return CallableType(types[:-1], types[-1], self.is_template)

    def __str__(self) -> str:
        params = ", ".join(str(t) for t in self.param_types)
        name = "Fn" if self.is_template else "Callable"
        return f"{name}[[{params}], {self.return_type}]"

    def qualified_name(self) -> Optional[str]:
        return None


def make_fn_type(param_types: tuple['TpyType', ...], return_type: 'TpyType') -> CallableType:
    """Factory for Fn[[...], R] -- callable template (zero-cost parameter position)."""
    return CallableType(param_types, return_type, is_template=True)


def is_fn_type(t: 'TpyType') -> bool:
    """True if t is a template-mode CallableType (Fn[[...], R]), with a
    parameter's own access peeled (`param_access_core`): `readonly[Fn[...]]`
    is the Fn parameter a `@readonly` callable declares."""
    t = param_access_core(t)
    return isinstance(t, CallableType) and t.is_template


def contains_fn_type(typ: TpyType) -> bool:
    """Check if a type contains a template-mode Callable (Fn) anywhere in its structure."""
    if isinstance(typ, CallableType) and typ.is_template:
        return True
    return any(contains_fn_type(inner) for inner in typ.inner_types())


@dataclass(kw_only=True)
class ContainerLiteralInfo:
    """The record of a container literal bound to a function local whose
    type is resolved once the function is analyzed: a list's (written,
    empty or built), a dict's or a set's. The literal's type is its
    `pending_type()`, which names this record by `literal_id`; the kind is
    that type's class."""
    literal_id: int
    expr: 'TpyExpr'
    variable_name: Optional[str] = None
    decl_line: Optional[int] = None
    is_global: bool = False
    has_explicit_annotation: bool = False
    explicit_type: Optional[TpyType] = None
    source_literal_id: Optional[int] = None  # Alias tracking: b = a
    # The record of the container literal whose tree holds this one as a
    # part (a dict or set nested in another container literal); its
    # cells are that container's.
    part_of: Optional[int] = None
    resolved_type: Optional[TpyType] = None
    # The pending-number cells that decide the numeric leaves of the
    # container, by the leaf's path from it (`ELEM` / `KEY` / `VALUE`
    # first, then an int for a tuple member and further steps into a
    # nested container): its parts are then the type trees whose leaves
    # are the `PendingNumType`s naming them, and the cells, not this
    # record, are where uses add what they store. None for a container no
    # cell decides.
    elem_cells: Optional[dict] = None
    # The records of the containers that are rows at one position of one
    # outer container (shared, the same list object on every member): a
    # list row's records are stored as one C++ type, so a requirement for
    # a vector on one of them is one on all
    # (`LocalTypeDeduction._close_row_groups`).
    row_group: Optional[list] = None
    # The lists a store admitted as rows of this record's rows, each named
    # by its literal's id or, for a typed list, its type
    # (`PendingNums._stored_as_row`): the store's own check reads them.
    stored_rows: set = field(default_factory=set)
    # The reads that handed out an element before the literal resolved:
    # (the element type the read was compiled at, the reading node).
    elem_reads: list = field(default_factory=list)

    # The fields holding the parts; every write to one takes the owned slot
    # form, as the pending type's parts do (`PendingContainerType`), so the
    # record and the type it spells never disagree about a reference marker.
    PART_FIELDS = ()

    def __setattr__(self, name: str, value: Any) -> None:
        if name in self.PART_FIELDS and isinstance(value, TpyType):
            value = owned_element_type(value)
        super().__setattr__(name, value)

    def pending_type(self) -> 'PendingContainerType':
        """The type of the literal, its parts as this record has them."""
        raise NotImplementedError

    def set_parts(self, node: 'PendingContainerType') -> None:
        """Hold the parts of container type `node` from here on."""
        raise NotImplementedError

    @property
    def kind(self) -> str:
        return self.pending_type().KIND


@dataclass(kw_only=True)
class ListLiteralInfo(ContainerLiteralInfo):
    """Tracks usage information for a list literal to determine its resolved type."""
    expr: 'TpyArrayLiteral | TpyListRepeat | TpyListComprehension | TpyCall'
    PART_FIELDS = ("element_type",)
    element_type: TpyType
    size: int  # -1 for unknown (variable count repeat)
    is_mutated: bool = False
    needs_indexing: bool = False
    passed_to_list_param: bool = False
    passed_to_span_param: bool = False
    coerced_element_type: Optional[TpyType] = None  # Element type from typed param (list[T] or Span[T])
    needs_list_type: bool = False  # Used in or/and/ternary with another list -- cannot become Array
    # A repeat written directly at a `list` slot is built as that list there,
    # also where the record resolves to the lazy repeat its unknown count
    # gives it. Read by the copy record alone (`takings._answered`): the
    # container the record resolves to does not follow from it.
    built_at_list_slot: bool = False

    def pending_type(self) -> 'PendingListType':
        return PendingListType(self.element_type, self.size, self.literal_id)

    def set_parts(self, node: 'PendingContainerType') -> None:
        (self.element_type,) = node.parts()


@dataclass(frozen=True)
class PendingDictType(PendingContainerType):
    """Unresolved dict literal bound to a function local -- an empty one
    (`{}`, `dict()`), whose key/value types its uses give, or a written one
    whose numeric leaves its record's cells decide.

    After full function analysis, resolved to a dict type from its record.
    """
    key_type: TpyType
    value_type: TpyType
    literal_id: int
    KIND = "dict"
    STEPS = (KEY, VALUE)
    PART_FIELDS = ("key_type", "value_type")
    HINT_NAME = "d"
    INITS = ("{}", "{...}")

    @classmethod
    def declares(cls, other: TpyType) -> bool:
        from .type_def_registry import is_dict
        return is_dict(other)

    @classmethod
    def written_as(cls) -> tuple[type, ...]:
        from .parse.nodes import TpyDictLiteral
        return (TpyDictLiteral,)

    @classmethod
    def new_record(cls, literal_id: int, expr: 'TpyExpr',
                   **fields: Any) -> 'DictLiteralInfo':
        return DictLiteralInfo(literal_id=literal_id, expr=expr,
                               key_type=UNKNOWN_ELEMENT,
                               value_type=UNKNOWN_ELEMENT, **fields)

    def parts(self) -> tuple[TpyType, ...]:
        return (self.key_type, self.value_type)

    def with_parts(self, parts: tuple[TpyType, ...]) -> 'PendingDictType':
        return PendingDictType(parts[0], parts[1], self.literal_id)

    def spelled(self, parts: tuple[TpyType, ...]) -> TpyType:
        return make_dict(parts[0], parts[1])

    def get_element_type(self) -> Optional[TpyType]:
        return self.value_type

    def __str__(self) -> str:
        return f"PendingDict[{self.key_type}, {self.value_type}]#{self.literal_id}"


@dataclass(kw_only=True)
class DictLiteralInfo(ContainerLiteralInfo):
    """Tracks a dict literal bound to a function local: an empty one, whose
    key and value types its uses give, or a written one whose numeric
    leaves cells decide."""
    expr: 'TpyDictLiteral | TpyCall'
    PART_FIELDS = ("key_type", "value_type")
    key_type: TpyType
    value_type: TpyType

    def pending_type(self) -> 'PendingDictType':
        return PendingDictType(self.key_type, self.value_type, self.literal_id)

    def set_parts(self, node: 'PendingContainerType') -> None:
        self.key_type, self.value_type = node.parts()


@dataclass(frozen=True)
class PendingSetType(PendingContainerType):
    """Unresolved set literal bound to a function local -- an empty one
    (`set()`), whose element type its uses give, or a written one whose
    numeric leaves its record's cells decide.

    After full function analysis, resolved to a set type from its record.
    """
    element_type: TpyType
    literal_id: int
    KIND = "set"
    STEPS = (ELEM,)
    PART_FIELDS = ("element_type",)
    HINT_NAME = "s"
    INITS = ("set()", "{...}")

    @classmethod
    def declares(cls, other: TpyType) -> bool:
        from .type_def_registry import is_set
        return is_set(other)

    @classmethod
    def written_as(cls) -> tuple[type, ...]:
        from .parse.nodes import TpySetLiteral
        return (TpySetLiteral,)

    @classmethod
    def new_record(cls, literal_id: int, expr: 'TpyExpr',
                   **fields: Any) -> 'SetLiteralInfo':
        return SetLiteralInfo(literal_id=literal_id, expr=expr,
                              element_type=UNKNOWN_ELEMENT, **fields)

    def parts(self) -> tuple[TpyType, ...]:
        return (self.element_type,)

    def with_parts(self, parts: tuple[TpyType, ...]) -> 'PendingSetType':
        return PendingSetType(parts[0], self.literal_id)

    def spelled(self, parts: tuple[TpyType, ...]) -> TpyType:
        return make_set(parts[0])

    def get_element_type(self) -> Optional[TpyType]:
        return self.element_type

    def __str__(self) -> str:
        return f"PendingSet[{self.element_type}]#{self.literal_id}"


# Builtin containers whose concrete type can still wrap a pending leaf in a type
# arg (a non-empty `dict`/`list`/`set` literal is concrete but its element/value
# may stay pending). `literal_peer_children` descends these; nothing else.
_PENDING_WRAPPER_QNAMES = frozenset({"builtins.list", "builtins.dict", "builtins.set"})


def contains_pending_leaf(typ: 'TpyType') -> bool:
    """True if typ is, or nests, a Pending* container type or a pending
    integer.

    Type-structural, so it lives with the types: the deferred-resolution
    machinery (cached snapshots, the peer-unify traversal below) uses it to tell
    a fully-concrete type from one that still has a pending leaf to resolve."""
    if isinstance(typ, (PendingListType, PendingDictType, PendingSetType,
                        PendingNumType)):
        return True
    return any(contains_pending_leaf(t) for t in typ.inner_types())


def nests_pending_view(typ: 'TpyType') -> bool:
    """True if a pending view (a `str` / `bytes` local's view-or-owned type)
    sits INSIDE typ (`T | None` inferred from a str local): unlike a bare
    one, which the view resolution rebinds itself, a nested one is settled
    with the composite's other pending leaves. It takes the verdict of the
    local it was inferred from, which is safe only while a view of a local
    whose backing may die stays refused
    (BUGS.md#optional-view-result-local-dangles)."""
    return any(isinstance(t, PendingViewType) or nests_pending_view(t)
               for t in typ.inner_types())


def literal_peer_children(
    a: 'TpyType', b: 'TpyType',
) -> 'tuple[tuple[TpyType, TpyType], ...] | None':
    """The child type pairs a literal peer-unify of `a` and `b` descends into,
    or None when the pair is not one it descends: two tuples of one arity, two
    pending containers of one kind, or two same builtin containers of which one
    still wraps a pending leaf.

    Pending lists pair whatever their sizes: jagged peers share `list[T]`, and
    the Array-vs-list decision is left to `unify_literal_types`' demotion hook.
    A concrete builtin container is descended only while it wraps a pending
    leaf (a non-empty dict literal `{1: [2, 3]}` is a concrete
    dict[int32, PendingList...]), so fully concrete generics keep their exact
    equal-or-nothing verdict; user records are never descended, so a
    same-named one that carried a pending leaf is not treated as unifiable.

    Shared by `unify_literal_types` and the inferred-join verdict
    (`sema/type_join.py`), so the leaves one reaches are the leaves the other
    judges."""
    if isinstance(a, TupleType) and isinstance(b, TupleType):
        if len(a.element_types) != len(b.element_types):
            return None
        return tuple(zip(a.element_types, b.element_types))
    if isinstance(a, PendingListType) and isinstance(b, PendingListType):
        return ((a.element_type, b.element_type),)
    if isinstance(a, PendingDictType) and isinstance(b, PendingDictType):
        return ((a.key_type, b.key_type), (a.value_type, b.value_type))
    if isinstance(a, PendingSetType) and isinstance(b, PendingSetType):
        return ((a.element_type, b.element_type),)
    if (isinstance(a, NominalType) and isinstance(b, NominalType)
            and a.qualified_name() in _PENDING_WRAPPER_QNAMES
            and a.qualified_name() == b.qualified_name()
            and (contains_pending_leaf(a) or contains_pending_leaf(b))):
        ia, ib = a.inner_types(), b.inner_types()
        if len(ia) != len(ib):
            return None
        return tuple(zip(ia, ib))
    return None


def unify_literal_types(
    a: 'TpyType', b: 'TpyType',
    on_pending_pair: 'Callable[[TpyType, TpyType], None] | None' = None,
) -> 'TpyType | None':
    """Unify two literal/pending element types -- the single source of truth for
    "are these two element types peer-compatible". An IntLiteralType is
    compatible with another and with a concrete integer, a FloatLiteralType
    likewise with floats (an int never unifies with a float: see
    `sema/type_join.py`); the pairs `literal_peer_children` names recurse.
    Returns the unified type or None.

    Used by both the peer-unification path (list/dict/set literal element merge)
    and the assignability path (`check_type_compatible`'s expected-Pending branch,
    via `... is not None`), so the two cannot drift in what they accept.

    `on_pending_pair`, when given, fires for every matched pending-container pair
    on this one traversal (inner pairs before the pair enclosing them), letting a
    caller apply a side effect -- e.g. demoting a jagged pending list to vector --
    wherever a pending pair is reachable, including inside tuples and dict values.
    This keeps the side-effecting and pure paths from drifting on which shapes
    they reach. The function stays pure when the hook is None (the default).
    """
    if a == b:
        return a
    if isinstance(a, UnknownElementType) or isinstance(b, UnknownElementType):
        # An empty peer (`[[], [2]]`) holds what its siblings do; the pair of
        # lists is answered with the non-empty one below, and the hook gives
        # the empty one's record that element.
        return b if isinstance(a, UnknownElementType) else a
    if (isinstance(a, PendingNumType) and isinstance(b, PendingNumType)
            and a.is_float == b.is_float):
        # Leaves of two lists' element cells: a store between the lists
        # links them, so they settle to one type.
        return a
    if isinstance(a, IntLiteralType) and isinstance(b, IntLiteralType):
        return a
    if isinstance(a, IntLiteralType) and is_integer_type(b):
        return b
    if isinstance(b, IntLiteralType) and is_integer_type(a):
        return a
    if isinstance(a, FloatLiteralType) and isinstance(b, FloatLiteralType):
        return a
    if isinstance(a, FloatLiteralType) and is_float_type(b):
        return b
    if isinstance(b, FloatLiteralType) and is_float_type(a):
        return a
    pairs = literal_peer_children(a, b)
    if pairs is None:
        return None
    unified: list[TpyType] = []
    for ea, eb in pairs:
        u = unify_literal_types(ea, eb, on_pending_pair)
        if u is None:
            return None
        unified.append(u)
    if isinstance(a, TupleType):
        return TupleType(tuple(unified))
    if on_pending_pair is not None and isinstance(
            a, (PendingListType, PendingDictType, PendingSetType)):
        on_pending_pair(a, b)
    if (isinstance(a, PendingListType) and isinstance(b, PendingListType)
            and isinstance(a.element_type, UnknownElementType)):
        return b
    return a


@dataclass(kw_only=True)
class SetLiteralInfo(ContainerLiteralInfo):
    """Tracks a set literal bound to a function local: an empty one, whose
    element type its uses give, or a written one whose numeric leaves
    cells decide."""
    expr: 'TpySetLiteral | TpyCall'
    PART_FIELDS = ("element_type",)
    element_type: TpyType

    def pending_type(self) -> 'PendingSetType':
        return PendingSetType(self.element_type, self.literal_id)

    def set_parts(self, node: 'PendingContainerType') -> None:
        (self.element_type,) = node.parts()


@dataclass(frozen=True)
class PendingGenericInstanceType(TpyType):
    """Unresolved generic record instance -- type params inferred from usage.

    Created when a generic record is constructed without explicit type args
    and without enough context to infer them. Resolved eagerly once all
    type params are constrained by subsequent method calls.
    """
    record_name: str
    instance_id: int

    def to_cpp(self) -> str:
        raise RuntimeError(
            f"PendingGenericInstanceType should be resolved before codegen "
            f"(record={self.record_name}, instance_id={self.instance_id})"
        )

    def __str__(self) -> str:
        return f"{self.record_name}[?]"

    def qualified_name(self) -> Optional[str]:
        return None

    def is_value_type(self) -> bool:
        return False


@dataclass
class PendingGenericInstanceInfo:
    """Tracks a deferred generic instance for type parameter inference."""
    instance_id: int
    variable_name: str
    record_info: 'RecordInfo'
    type_params: list[str]
    inferred: dict[str, 'TpyType']
    expr: 'TpyCall'
    decl_line: Optional[int] = None
    # The construction's `**kwargs` region, built where it is written; its
    # completion lays it out as it is.
    kwargs_region: Optional['TpyExpr'] = None


@dataclass(frozen=True)
class ViewTypeFamily:
    """Descriptor for a view-type family (str or bytes).

    Parameterizes the shared pending-view-type infrastructure so that
    str and bytes paths share one implementation.
    """
    owned_type: TpyType
    view_type: TpyType
    promote_param_match: Callable[['TpyType'], bool]  # predicate: matches String/ByteArray
    is_any_member: Callable[['TpyType'], bool]  # predicate: matches any str/bytes-category type
    pending_type_class: type  # PendingStrType or PendingBytesType
    element_type: TpyType
    display_name: str
    qualified: str


@dataclass(frozen=True)
class PendingViewType(TpyType):
    """Base for unresolved view-type locals (str or bytes).

    Assigned to str/bytes-typed locals in function contexts during the
    first analysis phase. After the full function body is analyzed,
    resolved based on collected usage (augmented assignment, owned
    source, etc.).
    """
    var_id: int

    @property
    def family(self) -> ViewTypeFamily:
        raise NotImplementedError

    def to_cpp(self) -> str:
        raise RuntimeError(
            f"{type(self).__name__} should be resolved before codegen (var_id={self.var_id})"
        )

    def __str__(self) -> str:
        return self.family.display_name

    def qualified_name(self) -> Optional[str]:
        return self.family.qualified

    def is_value_type(self) -> bool:
        return True

    def get_element_type(self) -> Optional[TpyType]:
        return self.family.element_type


@dataclass(frozen=True)
class PendingStrType(PendingViewType):
    """Unresolved string local -- becomes StrView or str based on usage."""

    @property
    def family(self) -> ViewTypeFamily:
        return STR_FAMILY


@dataclass(frozen=True)
class PendingBytesType(PendingViewType):
    """Unresolved bytes local -- becomes BytesView or bytes based on usage."""

    @property
    def family(self) -> ViewTypeFamily:
        return BYTES_FAMILY


def literal_values(t: Optional[TpyType]) -> Optional[tuple[LiteralValue, ...]]:
    """The values `t` holds when it is a `Literal` (under its qualifiers),
    else None: what a value-set reading asks before any base-type rule,
    which a `Literal` answers as its base."""
    if t is None:
        return None
    t = unwrap_own(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t))))
    return t.values if isinstance(t, LiteralType) else None


def holds_literal(t: TpyType) -> bool:
    """Whether a parameter type is or wraps a `Literal` (an optional or
    union member, under its qualifiers)."""
    t = unwrap_own(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t))))
    if isinstance(t, LiteralType):
        return True
    if isinstance(t, OptionalType):
        return holds_literal(t.inner)
    if isinstance(t, UnionType):
        return any(holds_literal(m) for m in t.members)
    return False


def pending_view_of(t: Optional[TpyType]) -> Optional[PendingViewType]:
    """The pending view-vs-owned storage a local's binding type stands for:
    a pending view itself, or the one a `Literal` local carries."""
    if isinstance(t, PendingViewType):
        return t
    if isinstance(t, LiteralType):
        return t.storage
    return None


@dataclass
class ViewVarInfo:
    """Tracks usage of a view-type local to decide view vs owned."""
    var_id: int
    variable_name: str
    decl_line: Optional[int] = None
    initialized_from_owned: bool = False
    used_in_augassign: bool = False
    passed_to_promote_param: bool = False
    reassigned_from_owned: bool = False
    source_var_ids: list[int] = field(default_factory=list)
    # Owned-storage roots this view borrows from (a compound ternary/and-or
    # source borrows every root reachable through its arms). Mutating any one
    # demotes the view to owned.
    source_storages: list[StorageKey] = field(default_factory=list)
    source_mutated: bool = False
    # A view-safe source whose storage is not static (param, container
    # element, tuple-unpack temp, ...). Irrelevant in a sync body -- the
    # source outlives the function-scoped view -- but in a resumable frame
    # the binding outlives case-block temps and suspensions, so resolution
    # promotes the local to owned storage. Literal / Final sources have
    # static storage and never set this.
    frame_unsafe_source: bool = False
    # What every binding of this view reads from, for the hoist rule: the
    # storage roots it views, resolved at the binding (a view name is
    # followed through its own entries), or unknown -- no binding recorded,
    # or a source with no root the rule can place -- which owns once hoisted.
    hoist_roots: set[str] = field(default_factory=set)
    hoist_unknown: bool = False
    # False for a binding whose storage the next step of its producer
    # reuses (a `for` loop variable, a loop-head unpack target): the
    # local itself may stay a view, but an inferred local bound off it
    # (`k = n`, `k = n[1:]`) outlives the step, so it owns.
    lends_to_aliases: bool = True
    # The first binding read STORED storage a spelled view may keep (a field
    # or a container element), which the view rule copies: the source's
    # spelling (None when it has no short one), for a diagnostic that names
    # the view-keeping spellings. Unset for a temporary source.
    stored_source: Optional[str] = None
    owns_stored_source: bool = False
    # Registered by the module's own statements (the `__tpy_init` carrier),
    # where the name may be a module slot: whether it is, is the binding
    # record's fact (`NameBinding.module_slot`), read at the decision.
    module_body: bool = False
    resolved_type: Optional[TpyType] = None


# Singleton instances for built-in types
INT8 = NominalType("int8", (), _module_qname="tpy.int8")
INT16 = NominalType("int16", (), _module_qname="tpy.int16")
INT32 = NominalType("int32", (), _module_qname="tpy.int32")
INT64 = NominalType("int64", (), _module_qname="tpy.int64")
UINT8 = NominalType("uint8", (), _module_qname="tpy.uint8")
UINT16 = NominalType("uint16", (), _module_qname="tpy.uint16")
UINT32 = NominalType("uint32", (), _module_qname="tpy.uint32")
UINT64 = NominalType("uint64", (), _module_qname="tpy.uint64")
ALL_FIXED_INTS = [INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64]

VOID = VoidType()
STR = NominalType("str", (), _module_qname="builtins.str")
STRING = NominalType("String", (), _module_qname="tpy.String")
STRVIEW = NominalType("StrView", (), _module_qname="tpy.StrView")
CHAR = NominalType("char", (), _module_qname="tpy.char")
BYTES = NominalType("bytes", (), _module_qname="builtins.bytes")
BYTEARRAY = NominalType("bytearray", (), _module_qname="builtins.bytearray")
BYTESVIEW = NominalType("BytesView", (), _module_qname="tpy.BytesView")
BOOL = NominalType("bool", (), _module_qname="builtins.bool")
FLOAT = NominalType("float", (), _module_qname="builtins.float")
FLOAT32 = NominalType("float32", (), _module_qname="tpy.float32")

BIGINT = NominalType("int", (), _module_qname="builtins.int")
NONE = NoneType()
ANY = AnyType()
BASIC_SLICE = NominalType("basic_slice", (), _module_qname="tpy.basic_slice")
SLICE = NominalType("slice", (), _module_qname="builtins.slice")


# Categories whose "element type" is the first type argument by default
# (consulted by NominalType.get_element_type when no explicit element_of
# override is set on the TypeDef). Anything not in this set returns None --
# user records, protocols, enums, primitives, etc.
from tpyc.type_def_registry import TypeCategory as _TypeCategory
from tpyc.type_def_registry import CppDefaultInit, ParamPassing, get_type_def, int_traits_of, type_def_of
from tpyc.type_def_registry import is_dict as _is_dict, is_list as _is_list, is_set as _is_set
from tpyc.type_def_registry import is_span as _is_span_type
from tpyc.type_def_registry import is_varargs
_ELEMENT_FROM_FIRST_ARG_CATEGORIES = frozenset({
    _TypeCategory.LIST,
    _TypeCategory.DICT,
    _TypeCategory.DICT_VIEW,
    _TypeCategory.SET,
    _TypeCategory.ARRAY,
    _TypeCategory.SPAN,
    _TypeCategory.ITERATOR,
    _TypeCategory.RANGE,
})

# View-type family descriptors (must follow singleton definitions)
from .type_def_registry import is_string_type as _is_string_type, is_bytearray_type as _is_bytearray_type, enum_info_of as _enum_info_of, protocol_info_of as _protocol_info_of, protocol_getitem as _protocol_getitem
from .type_def_registry import is_borrowing_view_type as _is_borrowing_view_type
from .type_def_registry import is_big_int_type as _is_big_int_type
from .type_def_registry import protocol_ancestor_at as _protocol_ancestor_at
from .type_def_registry import record_info_of as _record_info_of, type_def_of as _type_def_of


def _holds_leaf(t: 'TpyType | None',
                leaf: 'Callable[[TpyType], bool]') -> bool:
    """Whether `leaf` holds of `t` or of a part of it, through Optionals,
    tuples and unions."""
    if t is None:
        return False
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if isinstance(t, OwnType):
        t = unwrap_readonly(t.wrapped)
    if isinstance(t, (OptionalType, TupleType, UnionType)):
        return any(_holds_leaf(p, leaf) for p in t.inner_types())
    return leaf(t)


def holds_borrowing_view(t: 'TpyType | None') -> bool:
    """Whether a slot of type `t` keeps pointing into its source's buffer
    past the statement: a borrowing view (the TypeDef fact -- `StrView`,
    `BytesView`, `Span`, ...), or an Optional, tuple or union holding one."""
    return _holds_leaf(t, _is_borrowing_view_type)


def holds_indirection(t: 'TpyType | None') -> bool:
    """Whether a value stored in a slot of type `t` keeps pointing at another
    object: a pointer or a view, itself or as a part."""
    return _holds_leaf(t, is_indirection_type)


def contains_reference_type(typ: TpyType, *,
                            open_params_as_values: bool = False,
                            held_only: bool = False) -> bool:
    """True when copying `typ` copies a reference type -- the copy question.

    Recursive, because a structural type answers `is_value_type()` for its
    own shape and not for what it holds: `TupleType` hardcodes True, so
    `tuple[str, Node]` is a value type that copies a `Node`. An open
    `TypeParamRef` counts as a possible reference; at discharge the payload
    is fully substituted, so the answer there is definite.

    `open_params_as_values` reads every open type parameter as a value type,
    so the answer is whether the copy is CERTAIN whatever the parameters
    turn out to be (`tuple[T, Box]` copies a `Box` at every instantiation;
    `tuple[T, int32]` only maybe).

    `held_only` asks what the copy holds by value: an indirection (`Ptr`,
    `Span`, a view) copies the reference, never its referent, so it holds
    no reference type whatever it points at.

    One predicate for the sink that RECORDS an own-copy obligation, the
    discharge that ANSWERS it and the callback fit's by-value test; a
    second would let them disagree.
    """
    if open_params_as_values:
        # Substituted rather than skipped in the walk: an Optional / union
        # answers `is_value_type()` from its members, so an open member
        # would read as a reference one level up.
        names = inner_type_param_names(typ)
        if names:
            typ = substitute_type_params_simple(typ,
                                                dict.fromkeys(names, INT32))
    if held_only and is_indirection_type(typ):
        return False
    if not typ.is_value_type():
        return True
    return any(contains_reference_type(inner, held_only=held_only)
               for inner in typ.inner_types())


def holds_reference_object(typ: TpyType, *,
                           owned_leaves: bool | None = None) -> bool:
    """Whether a name of `typ` that refers to its object -- a parameter, a
    loop variable -- holds a reference object, itself, as a union member or
    as a tuple element: rebinding such a name would replace that object
    where CPython rebinds the name, so it is refused. An `Own[...]` name
    owns what it holds, so a rebind replaces nothing anyone else sees. The
    one predicate of the assignment, the parameter set and the for-head
    rebind, and of what an unpack target copies (`owned_leaves`: whether
    the value's holder hands over its `Own` leaves at any depth -- True --
    or none of them, even at the top -- False)."""
    bare = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(typ)))
    if isinstance(bare, OwnType):
        if owned_leaves is False:
            return contains_reference_type(bare, held_only=True)
        return False
    if owned_leaves and isinstance(bare, TupleType):
        return any(holds_reference_object(e, owned_leaves=True)
                   for e in bare.element_types)
    return contains_reference_type(bare, held_only=True)


def lands_in_view_member(slot: 'TpyType', value_type: 'TpyType | None') -> bool:
    """For a union slot holding a view, whether a value of `value_type`
    lands in a view member: a view, or a str / bytes value the view member
    takes -- a value of another type picks its own member, which holds none.
    Any other slot that holds a view lands the value in it."""
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(slot)))
    if not isinstance(t, UnionType) or value_type is None:
        return holds_borrowing_view(t)
    if not holds_borrowing_view(t):
        return False
    v = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(value_type)))
    if isinstance(v, OwnType):
        v = unwrap_readonly(v.wrapped)
    return (holds_borrowing_view(v) or is_any_str_type(v)
            or is_any_bytes_type(v))


def lands_in_indirection(slot: 'TpyType', value_type: 'TpyType | None') -> bool:
    """Whether a value of `value_type` converted into `slot` lands in a
    member that only refers to it, so the conversion takes the source's
    address and consumes nothing: a `Ptr` slot over a value that is not
    itself a handle, or a view member (`lands_in_view_member`), through
    `Own` and an Optional's inner. A union with a `Ptr` member and no view
    consumes (BUGS.md#ptr-union-member-record-store) -- its member is
    picked by sema's union coercion, not by this predicate."""
    if value_type is None:
        return False
    s = _bare_slot_part(slot)
    if isinstance(s, OptionalType):
        s = _bare_slot_part(s.inner)
    if isinstance(s, PtrType):
        v = _bare_slot_part(value_type)
        if isinstance(v, OptionalType):
            v = _bare_slot_part(v.inner)
        return not is_indirection_type(v)
    if holds_borrowing_view(s):
        # Only an owner the view member borrows is referred to; a value
        # that is or holds a view moves in like any other value.
        return (lands_in_view_member(s, value_type)
                and not holds_borrowing_view(value_type))
    return False


def _bare_slot_part(t: 'TpyType') -> 'TpyType':
    t = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
    if isinstance(t, OwnType):
        t = unwrap_readonly(t.wrapped)
    return t

STR_FAMILY = ViewTypeFamily(
    owned_type=STR, view_type=STRVIEW, promote_param_match=_is_string_type,
    is_any_member=is_any_str_type,
    pending_type_class=PendingStrType, element_type=CHAR,
    display_name="str", qualified="builtins.str",
)
BYTES_FAMILY = ViewTypeFamily(
    owned_type=BYTES, view_type=BYTESVIEW, promote_param_match=_is_bytearray_type,
    is_any_member=is_any_bytes_type,
    pending_type_class=PendingBytesType, element_type=UINT8,
    display_name="bytes", qualified="builtins.bytes",
)
VIEW_TYPE_FAMILIES = (STR_FAMILY, BYTES_FAMILY)

# Family lookup tables. Owned types share the NominalType class, so dispatch
# on qname; pending types each have their own class.
_VIEW_OWNED_QNAME_TO_FAMILY: dict[str, ViewTypeFamily] = {
    _f.owned_type.qualified_name(): _f for _f in VIEW_TYPE_FAMILIES
}
_VIEW_PENDING_CLASS_TO_FAMILY: dict[type, ViewTypeFamily] = {
    _f.pending_type_class: _f for _f in VIEW_TYPE_FAMILIES
}


def view_family_for_type(var_type: 'TpyType') -> Optional[ViewTypeFamily]:
    """Return the ViewTypeFamily for a str/bytes/pending-view type, or None.

    `LiteralType` over a str/bytes base also resolves to its base's family --
    Literal-annotated locals get the same view-storage inference as plain
    str/bytes locals, while the LiteralType annotation is preserved for
    overload dispatch / narrowing / out-of-set rejection.
    """
    family = _VIEW_PENDING_CLASS_TO_FAMILY.get(type(var_type))
    if family is not None:
        return family
    if isinstance(var_type, LiteralType):
        return view_family_for_type(var_type.base_type)
    qn = var_type.qualified_name() if isinstance(var_type, NominalType) else None
    return _VIEW_OWNED_QNAME_TO_FAMILY.get(qn) if qn else None


def view_family_of(t: 'TpyType') -> Optional[ViewTypeFamily]:
    """The view family a runtime member type belongs to: its owned type, an
    owned sibling (`String`, `bytearray`) or its view type (`StrView`,
    `BytesView`). Unlike `view_family_for_type`, which answers the members
    sema infers view locals for, this answers the VIEW member too; pending
    and Literal types are no runtime member and answer None."""
    if not isinstance(t, NominalType) or t.type_args:
        return None
    return next((f for f in VIEW_TYPE_FAMILIES if f.is_any_member(t)), None)


def view_family_result(ret: 'TpyType') -> Optional[TpyType]:
    """The str / bytes family member a result declared `ret` is, whatever
    wraps it: `readonly[...]`, `Own[...]`, a Literal (its base). None for a
    type of no family."""
    member = _storage_subject(unwrap_ref_type(ret))
    return member if view_family_of(member) is not None else None


def view_owned_leaf(t: 'TpyType') -> Optional[TpyType]:
    """The owned leaf a borrowing view reads through: its family's owned
    type when `t` is the family's view type and that owned type is an owned
    leaf (`StrView` reads a `str`, `BytesView` a `bytes`). None for every
    other type -- a Span or dict view borrows container storage, not a leaf."""
    family = view_family_of(t)
    if family is None or t != family.view_type or not _is_borrowing_view_type(t):
        return None
    return family.owned_type if is_owned_leaf(family.owned_type) else None


def through_view(t: TpyType) -> TpyType:
    """An operand as the leaf its operation reads: a view reads the owned
    leaf of its family through the borrow it holds."""
    owned = view_owned_leaf(t)
    return owned if owned is not None else t


# int32 range limits (for runtime-constant checks). Use int_traits_of(t) for
# other widths.
INT32_MIN = -(2 ** 31)
INT32_MAX = 2 ** 31 - 1


def is_protocol_type(typ: TpyType) -> bool:
    """Check if a type is a protocol type."""
    return isinstance(typ, NominalType) and typ.is_protocol


def admits_generator_return(declared: 'TpyType | None') -> bool:
    """Whether a def declaring return `declared` may be a generator: only
    the `typing.Iterator` protocol is (the `expanded` seal refuses a def
    that yields under any other return)."""
    return (is_protocol_type(declared)
            and declared.qualified_name() == qnames.ITERATOR)


def iterator_return_needs_no_yield(func: 'TpyFunction',
                                   in_record: bool) -> bool:
    """Whether def `func` may declare an `Iterator` return without
    yielding: a record's method named `__iter__` (handing out another
    object's iterator; `in_record` -- its membership, not how a macro
    spelled the def) or a nested def (registered without the
    protocol-return refusal). Any other def declaring one -- a
    module-level function named `__iter__` included -- is a generator:
    the `expanded` seal refuses it when its body does not yield."""
    return func.is_nested_def or (in_record and func.name == "__iter__")


def bare_protocol_param(declared: 'TpyType | None') -> 'NominalType | None':
    """The protocol a parameter declared `declared` takes, when it names
    one without type arguments (`Stringable`, `Sized`; not
    `Iterable[int]`): a parameter that constrains nothing about the
    argument's own type."""
    t = declared
    while t is not None:
        peeled = unwrap_qualifiers(t)
        if peeled is t:
            break
        t = peeled
    if not is_protocol_type(t) or t.type_args:
        return None
    return t


def property_getter_returns_storage_ref(rt: 'TpyType | None') -> bool:
    """A property GETTER's return convention differs from a plain method's for
    the two pointer-repr shapes: the getter hands back the FIELD'S STORAGE by
    reference (`std::optional<T>&`, `::tpy::Union<A, B>&`) where a method
    returns the borrow form by value (`T*`, `::tpy::Union<A*, B*>`).

    The emitter that spells the return type and the value-category rule that
    calls such a getter an lvalue must agree on WHICH shapes those are, or a
    reference return reads as a temporary (or the reverse) at every hop off a
    property. A generic `T | None` getter returns its trait form, as any
    method does.
    """
    return ((pointer_repr_optional(rt) is not None
             and generic_opt_trait_type(rt) is None)
            or union_borrow_form(rt) is not None)


def is_polymorphic_class_type(typ: TpyType, registry: 'TypeRegistry') -> bool:
    """True if `typ` is a concrete class that inherits a @dynamic protocol
    (directly or transitively through any ancestor class).

    Such classes have a real C++ vtable, support dynamic_cast, and require
    care at value-conversion boundaries to avoid slicing. Result is cached
    on RecordInfo (the answer is stable post-Phase-1 sema; MRO and
    implemented_protocols don't change after registration).
    """
    if not isinstance(typ, NominalType) or typ.is_protocol:
        return False
    record_info = registry.get_record_for_type(typ)
    if record_info is None:
        return False
    cached = record_info._is_polymorphic_class
    if cached is not None:
        return cached
    answer = any(registry.iter_dynamic_protocols(record_info))
    record_info._is_polymorphic_class = answer
    return answer


def is_dynamic_dispatch_inner(typ: TpyType, registry: 'TypeRegistry') -> bool:
    """True if values of `typ` carry a @dynamic-rooted C++ vtable reachable
    through a pointer/reference, so dynamic_cast to a descendant is sound:
    either a polymorphic class (`is_polymorphic_class_type`) or a direct
    @dynamic protocol. The two share one fact -- a pointer/reference to such
    a value is the input to isinstance's dynamic_cast -- so callers treat
    them uniformly.

    Behind such a pointer/reference the runtime object is either an
    inheritance conformer (a real IS-A `dynamic_cast` target) or, for a
    structural conformer, an owned `Adapter<P,U>` / `RefAdapter<P,U>` reached
    via `tpy::dyn_adapter_cast` -- both vtable-carrying, so the descendant cast
    is sound either way."""
    if is_polymorphic_class_type(typ, registry):
        return True
    if isinstance(typ, NominalType) and typ.is_protocol:
        from .type_def_registry import protocol_info_of
        pi = protocol_info_of(typ)
        return pi is not None and pi.is_dynamic
    return False


def polymorphic_source_inner(
    declared: 'TpyType | None', registry: 'TypeRegistry'
) -> 'NominalType | None':
    """If `declared` is a dynamic-dispatch source -- a bare dispatch inner
    (`T&`), `Optional[inner]` (pointer-repr `T*`), or `Ptr[inner]` (`T*`),
    where `inner` is a polymorphic class or direct @dynamic protocol
    (`is_dynamic_dispatch_inner`) -- return that inner. Returns None
    otherwise. Centralizes the predicate used by the isinstance narrowing
    fact filter (sema) and the cast-and-cache extraction (codegen)."""
    if declared is None:
        return None
    opt = pointer_repr_optional(declared)
    if (opt is not None
            and isinstance(opt.inner, NominalType)
            and is_dynamic_dispatch_inner(opt.inner, registry)):
        return opt.inner
    unwrapped = unwrap_readonly(declared)
    if isinstance(unwrapped, PtrType):
        pointee = unwrapped.inner_pointee
        if (isinstance(pointee, NominalType)
                and is_dynamic_dispatch_inner(pointee, registry)):
            return pointee
    if (isinstance(unwrapped, NominalType)
            and is_dynamic_dispatch_inner(unwrapped, registry)):
        return unwrapped
    return None


def is_polymorphic_subclass_fact(
    var_decl: 'TpyType | None', narrowed: 'TpyType', registry: 'TypeRegistry'
) -> bool:
    """True when `narrowed` is a strict polymorphic subclass narrowing of
    `var_decl`. Composed predicate: `var_decl` is a polymorphic-class source
    (via `polymorphic_source_inner`), `narrowed` is a `NominalType`, and the
    narrowed class is distinct from the declared root (identity narrowings
    like `is not None` are gated out). Centralizes the check used at the
    isinstance fact filter (sema), the if-init cast pre-bind (codegen),
    the post-guard cast-and-cache (codegen), and the early-return
    post-guard fact filter (codegen)."""
    if not isinstance(narrowed, NominalType):
        return False
    source_inner = polymorphic_source_inner(var_decl, registry)
    return source_inner is not None and source_inner != narrowed


def polymorphic_source_is_pointer(declared: 'TpyType | None') -> bool:
    """True if a polymorphic-class source is pointer-shaped at the C++ level
    (`Optional[Polymorphic]` lowered to `T*`), False for bare polymorphic
    sources lowered to `T&`. Callers should first confirm the source IS
    polymorphic via `polymorphic_source_inner`. Drives the `&var` vs `var`
    cast-input choice in dynamic_cast emission."""
    if declared is None:
        return False
    if isinstance(unwrap_readonly(declared), PtrType):
        return True
    return pointer_repr_optional(declared) is not None


def polymorphic_subclass_into_optional(
    target_type: TpyType, init_type: TpyType | None, registry: 'TypeRegistry'
) -> 'NominalType | None':
    """If `target_type` is `Optional[Polymorphic]` and `init_type` is a
    polymorphic strict subclass of its inner, return `init_type` (the
    rvalue's actual class). Otherwise return None.

    Centralizes the slicing-risk predicate for Optional[Polymorphic] slots
    (parameter-passing temp materialization, local init slot, local rebind
    slot). The caller decides how to react: argument-passing widens the
    temp to the returned type; local init does the same; local rebind
    raises because the shared rebind slot can't be retyped per rvalue.

    The inner may be a concrete polymorphic class (`Optional[Animal]`) or a
    direct @dynamic protocol (`Optional[Pet]`) -- both lower to a pointer-repr
    borrow that an init-only local can back with a widened slot, and both face
    the same shared-rebind-slot retyping problem.
    """
    if not (isinstance(target_type, OptionalType)
            and isinstance(init_type, NominalType)
            and is_polymorphic_class_type(init_type, registry)
            and init_type != target_type.inner):
        return None
    inner = target_type.inner
    if (is_polymorphic_class_type(inner, registry)
            or is_dynamic_dispatch_inner(inner, registry)):
        return init_type
    return None


def none_default_cpp_spelling(ptype: TpyType) -> str:
    """How a `None` default/argument spells in C++ for a parameter of `ptype`.

    THE single answer, so a consumer that only needs "is it the bare `nullptr`?"
    (a target-less render can reproduce that and nothing else) asks the same
    function that emits it. `Own[T]` forces value form regardless of the inner
    repr, and a None-including union keeps `std::monostate` first in BOTH reprs,
    so `{}` default-constructs to None either way. A generic `T | None`
    slot's None is the open slot's (`thir.constants.open_none_node`).
    """
    inner = ptype.wrapped if isinstance(ptype, OwnType) else ptype
    if isinstance(inner, OptionalType):
        if isinstance(ptype, OwnType) or not inner.uses_pointer_repr():
            return "std::nullopt"
    if isinstance(inner, UnionType) and not is_protocol_union(inner):
        return "{}"
    return "nullptr"


def default_needs_call_site_fill(ptype: TpyType, default: Any,
                                 module: 'str | None') -> bool:
    """Whether a default on this parameter must be filled at the CALL site
    rather than emitted as a C++ default argument.

    A value-form `std::optional<Rec>` / `std::variant<..., Rec, ...>` default
    has its conversion to the parameter type checked AT THE DECLARATION, and
    free functions are declared ahead of every record definition -- so the
    class template instantiates over an incomplete type and the build dies
    inside <type_traits>. Pointer-form (`Rec*`) members and scalars are
    complete at that point and keep the C++ default -- except under `Own[T]`,
    which renders the value form whatever the inner repr says, so the
    pointer-form escape does not apply to it.

    A recursive alias's wrapper struct is declared after the free-function
    prototypes of its own `module` too, so a value `default` building it
    (the alias, or its Optional's payload) is filled there as well; `None`
    builds no wrapper.
    """
    def _is_record(t: TpyType) -> bool:
        # Only NominalType carries the flag; a NoneType/monostate arm does not.
        return isinstance(t, NominalType) and t.is_user_record

    # `readonly` changes access, not the class template the default converts to.
    inner = unwrap_readonly(ptype)
    own = isinstance(inner, OwnType)
    if own:
        inner = unwrap_readonly(inner.wrapped)
    if wrapper_default_incomplete(ptype, default, module):
        return True
    if isinstance(inner, OptionalType):
        return (own or not inner.uses_pointer_repr()) and _is_record(inner.inner)
    if isinstance(inner, UnionType):
        # `Own` renders the storage form, so only an unowned union holding a
        # reference (borrow form or wrapper) keeps the C++ default.
        if is_protocol_union(inner) or (not own and not inner.is_value_type()):
            return False
        return any(_is_record(m) for m in inner.members)
    return False


def wrapper_storage(t: TpyType) -> TpyType:
    """The type whose storage `t` names for a recursive alias's wrapper:
    `readonly`, `Own`, Send/Sync and the reference marker peeled, and an
    Optional's payload -- what a slot points at or a source holds."""
    t = unwrap_readonly(unwrap_own(unwrap_readonly(unwrap_send_sync(
        unwrap_ref_type(unwrap_readonly(t))))))
    if isinstance(t, OptionalType):
        t = unwrap_readonly(t.inner)
    return t


def slot_wrapper(ptype: TpyType) -> 'TpyType | None':
    """The recursive alias's wrapper a slot of type `ptype` builds from a
    member value (`wrapper_storage`), or None; a placeholder stands for its
    wrapper."""
    t = wrapper_storage(ptype)
    return t if isinstance(t, AliasRef) or t.needs_wrapper() else None


def wrapper_complete_at(ptype: TpyType, module: 'str | None'
                        ) -> 'bool | None':
    """Whether the wrapper a slot of type `ptype` builds (`slot_wrapper`)
    is complete at a declaration in `module`: another module's is, unless
    it is an import-cycle peer (whose header only forward-declares it
    there); the declaring module's is emitted after its records and
    free-function prototypes. None where the slot builds no wrapper."""
    wrapper = slot_wrapper(ptype)
    if wrapper is None:
        return None
    return module is None or not (wrapper_declared_in(wrapper, module)
                                  or _wrapper_of_cycle_peer(wrapper, module))


def _wrapper_of_cycle_peer(t: TpyType, module: str) -> bool:
    """Whether `t` is the wrapper of a recursive alias declared by another
    member of `module`'s import cycle."""
    compiler = get_current_compiler()
    here = compiled_module(module)
    if compiler is None or here is None:
        return False
    if isinstance(t, AliasRef):
        origin = t.module
    else:
        info = t.wrapper_info()
        origin = info.origin if info is not None else None
    there = compiled_module(origin)
    if there is None or there is here:
        return False
    return any(here.name in c and there.name in c
               for c in compiler.compile_components if len(c) > 1)


def _builds_wrapper_default(ptype: TpyType, default: Any) -> bool:
    """A default that builds a wrapper at its slot: a member value, not
    `None`."""
    return (default is not None and slot_wrapper(ptype) is not None
            and not getattr(default, "spells_none", False))


def wrapper_default_incomplete(ptype: TpyType, default: Any,
                               module: 'str | None') -> bool:
    """Whether `default` builds a wrapper that is incomplete where the
    callee is declared, so no C++ default argument spells it -- at a free
    function or a member alike: a member's default is checked at its
    declaration even in a class template, ahead of the wrapper."""
    return (_builds_wrapper_default(ptype, default)
            and wrapper_complete_at(ptype, module) is False)


def wrapper_default_temporary(ptype: TpyType, default: Any,
                              module: 'str | None', *, frame: bool) -> bool:
    """Whether the C++ default argument renders the explicit argument's
    wrapper temporary. Only where the wrapper is complete at the
    declaration, and never at a frame factory: its frame would keep the
    parameter past the caller's statement, where the temporary dies."""
    return (not frame and _builds_wrapper_default(ptype, default)
            and wrapper_complete_at(ptype, module) is True)


def wrapper_default_builds_temporary(ptype: TpyType, default: Any,
                                     module: 'str | None', *,
                                     frame: bool) -> bool:
    """Whether the C++ default argument builds a wrapper temporary of the
    caller's statement that the parameter refers to -- the lend question,
    apart from the render (`wrapper_default_temporary`): a reference
    parameter converts a member value it keeps as rendered too. An owning
    parameter takes the value, a pointer form keeping it builds nothing."""
    if not _builds_wrapper_default(ptype, default) or param_takes_ownership(ptype):
        return False
    return (wrapper_default_temporary(ptype, default, module, frame=frame)
            or pointer_repr_optional(ptype) is None)


def wrapper_declared_in(t: TpyType, module: str) -> bool:
    """Whether `t` is the wrapper of a recursive alias module `module`
    declares (its placeholder names no module inside its own)."""
    compiled = compiled_module(module)
    if isinstance(t, AliasRef):
        return t.module is None or (compiled is not None
                                    and compiled is compiled_module(t.module))
    info = t.wrapper_info()
    # `origin` is the compiled module's name, or sema's `__main__`.
    return (info is not None and compiled is not None
            and compiled is compiled_module(info.origin))


# (param_type, default_expr); the expr is a parser TpyExpr, spelled Any here for
# the same circular-import reason as ParamInfo.default_expr.
DefaultSlot = tuple[TpyType, Any]


def default_emittable_at(slots: Sequence[DefaultSlot], i: int,
                         is_member: bool, emits_defaults: bool, *,
                         module: 'str | None',
                         frame: bool = False,
                         per_call: bool = True) -> bool:
    """Whether parameter `i`'s default can be a C++ default argument.

    `slots`: (param_type, default_expr) in signature order. THE rule -- codegen
    emits from it and the call-site fill is its complement, so the two cannot
    define "needs filling" differently.

    `emits_defaults` is the callee's `emits_cpp_defaults`: a callee whose C++
    declaration TPy does not write with default arguments (a bodyless
    binding, an `extern "C"` export) has none, so the call fills every
    omitted argument.

    C++ requires defaults to form a trailing suffix, which Python does not. A
    default whose type would instantiate a class template over a user record
    additionally has no spelling where a FREE function is declared, since that
    block precedes every record definition; inside a record the alternatives
    are already defined, so a member keeps such a default (a member whose union
    forward-references a LATER record is the residual, tracked in BUGS.md).
    A default reading storage of an import-cycle peer of the declaring module
    has no spelling either: that header sees the peer only through its
    forward declarations (`Compiler.cycle_peer_defaults`). `module`: the
    declaring module, whose own wrapper structs follow its records and
    free-function prototypes: a default building one has no spelling at a
    member either (`wrapper_default_incomplete`) -- except at a generator's
    or coroutine's (`frame`), whose call would hand the frame a reference to
    the statement's conversion temporary
    (BUGS.md#frame-arg-conversion-temp-dangles), so its default stays
    spelled at the declaration, which refuses it.

    A one-character `str` default at a type-parameter slot is filled too
    (`_spelled_per_instantiation`).

    A default evaluated at each call (`per_call_default`) is never a C++
    default argument, nor is any default before it: every TPy call passes
    it, and C++ host code passes it too. `per_call`: False for a signature
    with no def behind it (`signature_only`), whose call relies on the
    declaration it reaches.
    """
    if slots[i][1] is None or not emits_defaults:
        return False
    if per_call and any(d is not None and per_call_default(d)
                        for _t, d in slots[i:]):
        return False
    if any(d is not None
           and (default_needs_call_site_fill(t, d, module) if not is_member
                else not frame and wrapper_default_incomplete(t, d, module))
           for t, d in slots):
        return False
    compiler = get_current_compiler()
    peer_defaults = (compiler.cycle_peer_defaults if compiler is not None
                     else ())
    return all(slots[j][1] is not None and slots[j][1] not in peer_defaults
               and not _spelled_per_instantiation(slots[j][1])
               for j in range(i, len(slots)))


def _spelled_per_instantiation(default: Any) -> bool:
    """A default judged at a type-parameter slot whose C++ value depends on
    the instantiation: a one-character `str`, which is a `char` where the
    parameter binds `char` (`is_char_literal_init`) -- no one C++ default
    argument of the template spells both, so the call fills it."""
    judged = (judged_of(default) if getattr(default, "default_decl", None)
              is not None else None)
    return (judged is not None and judged.generic
            and isinstance(judged.value, str) and len(judged.value) == 1)


def any_default_suppressed(slots: Iterable[DefaultSlot],
                           is_member: bool, emits_defaults: bool, *,
                           module: 'str | None',
                           frame: bool = False,
                           per_call: bool = True) -> bool:
    """True when some default is not emittable, so every call must supply the
    omitted arguments explicitly. The exact complement of `default_emittable_at`."""
    slots = list(slots)
    return any(d is not None
               and not default_emittable_at(slots, i, is_member, emits_defaults,
                                            module=module, frame=frame,
                                            per_call=per_call)
               for i, (_t, d) in enumerate(slots))


def is_protocol_union(typ: TpyType) -> bool:
    """Check if a type is a union where all non-None members are static protocols.

    Matches UnionType with 2+ protocol members (with or without None).
    Does NOT match OptionalType(protocol) -- that has its own codegen paths.
    """
    if not isinstance(typ, UnionType):
        return False
    non_none = [m for m in typ.members if not is_void_like_type(m)]
    return len(non_none) >= 2 and all(is_protocol_type(m) for m in non_none)


def type_alternatives(typ: TpyType) -> 'tuple[TpyType, ...]':
    """The alternatives of a type: an Optional's or a union's members,
    flattened, readonly peeled, None spelled `NONE`; any other type is its
    own one alternative."""
    t = unwrap_readonly(typ)
    if isinstance(t, OptionalType):
        return (*type_alternatives(t.inner), NONE)
    if isinstance(t, UnionType):
        return tuple(a for m in t.members for a in type_alternatives(m))
    return (NONE,) if is_void_like_type(t) else (t,)


def protocol_return(return_type: 'TpyType') -> 'NominalType | None':
    """The protocol a return type renders through, or None. Unwraps
    Own[Protocol] so a consuming __iter__ returning Own[Iterator[T]] gets
    `auto` in C++; an abstract @dynamic P stays wrapped -- Own[P] lowers to
    std::unique_ptr<P> via OwnType.to_cpp(), and the protocol path would
    emit `P&` to a temporary."""
    unwrapped = unwrap_readonly(unwrap_ref_type(return_type))
    if (isinstance(unwrapped, OwnType) and is_protocol_type(unwrapped.wrapped)
            and not is_dyn_protocol(unwrapped.wrapped)):
        unwrapped = unwrapped.wrapped
    if is_protocol_type(unwrapped) and isinstance(unwrapped, NominalType):
        return unwrapped
    return None


def return_is_deduced(return_type: 'TpyType') -> bool:
    """The return renders `auto`: a non-@dynamic protocol return
    (`-> Iterator[T]`), whose C++ type is the return expression's."""
    proto = protocol_return(return_type)
    if proto is None:
        return False
    pi = _protocol_info_of(proto)
    return not (pi and pi.is_dynamic)


def protocol_param_alternatives(
        typ: 'TpyType | None',
        resolve: 'Callable[[TpyType], TpyType] | None' = None,
) -> 'tuple[TpyType, ...] | None':
    """The one classifier of a static-protocol template parameter: the
    alternatives of a bare protocol `P`, `P | None` or a union of static
    protocols with or without None, else None (`resolve` maps each
    alternative first, codegen's pre-sema protocol resolution). A bound
    generator / coroutine object is one concrete frame struct, not a
    template slot. A fact naming a strict subset of them is a compile-time
    test the template argument passes wherever the rest can run
    (alternatives may overlap: a list is both Sized and Iterable)."""
    if not isinstance(typ, TpyType):
        return None
    alts = type_alternatives(
        unwrap_own(unwrap_readonly(unwrap_ref_type(unwrap_send_sync(typ)))))
    if resolve is not None:
        alts = tuple(a if a is NONE else resolve(a) for a in alts)
    protocols = [a for a in alts if a is not NONE]
    if not protocols:
        return None
    for a in protocols:
        if not (isinstance(a, NominalType) and is_protocol_type(a)
                and not isinstance(a, ConcreteFrameType)):
            return None
        info = _protocol_info_of(a)
        if is_dyn_protocol(a) or (info is not None and info.is_dynamic):
            return None
    return alts


def protocol_union_protocols(typ: UnionType) -> list[TpyType]:
    """Get non-None protocol members from a protocol union."""
    return [m for m in typ.members if not is_void_like_type(m)]


def protocol_union_has_none(typ: UnionType) -> bool:
    """Check if a protocol union includes None."""
    return any(is_void_like_type(m) for m in typ.members)


def container_to_str_template(typ: TpyType) -> str | None:
    """Return the C++ to_str template for a container type, or None."""
    if isinstance(typ, TupleType):
        return "::tpy::tuple_to_str({0})"
    from tpyc.type_def_registry import is_array as _is_array, is_span as _is_span, is_list as _is_list_ctr
    if _is_array(typ) or _is_list_ctr(typ) or _is_span(typ):
        return "::tpy::list_to_str({0})"
    from tpyc.type_def_registry import is_set, is_dict
    if is_dict(typ):
        return "::tpy::dict_to_str({0})"
    if is_set(typ):
        return "::tpy::set_to_str({0})"
    return None


def get_covariant_params(record_info: 'RecordInfo') -> set[str]:
    """Get type param names marked covariant via Covariant[T] protocol."""
    result: set[str] = set()
    for proto in record_info.implemented_protocols:
        if proto.qualified_name() == "tpy.Covariant" and proto.type_args:
            for arg in proto.type_args:
                if isinstance(arg, TypeParamRef):
                    result.add(arg.name)
    return result


def type_value_init_indeterminate(typ: TpyType) -> bool:
    """Whether C++ default-initialization of a field of this type leaves it
    indeterminate.

    Raw pointers (`Ptr[T]`) and primitive scalars are the hazard: a
    non-trivial class `T() = default;` default-initializes each member, and
    primitives get no zeroing. Strings, containers, Optional, Span, and
    tuples of safe-defaults all yield defined states (their type has a
    well-behaved default ctor). User records propagate via their own
    `del_suppresses_default_ctor` rule -- this predicate treats them as
    defined here.
    """
    from .type_def_registry import is_array, is_enum_type
    if isinstance(typ, ReadonlyType):
        return type_value_init_indeterminate(typ.wrapped)
    if isinstance(typ, OwnType):
        return type_value_init_indeterminate(typ.wrapped)
    if isinstance(typ, OptionalType):
        return False
    if isinstance(typ, PtrType):
        return True
    if isinstance(typ, TupleType):
        return any(type_value_init_indeterminate(e) for e in typ.element_types)
    if is_array(typ):
        elem = typ.get_element_type()
        return elem is None or type_value_init_indeterminate(elem)
    if is_enum_type(typ):
        return False
    if is_primitive_type(typ):
        return True
    return False


def del_suppresses_default_ctor(record_info: 'RecordInfo') -> bool:
    """Whether this record has no usable zero-arg constructor.

    Three sources of suppression, each a state `~T()` must not see if `T()`
    were callable:

      - `__del__` with `__init__` that has any required parameter: the
        zero-arg overload is suppressed; callers must provide arguments.
      - `__del__` on a class declared `@nocopy`, itself or by a base: author
        intent -- no safe default state (Box, Rc, Weak). A class with
        `__copy__` has a state to copy, so it keeps the constructor. Only the
        declaration counts: what the fields hold decides whether the class
        can be copied, not whether it can be built.
      - `__del__` with no `__init__` and at least one own field whose
        value-initialization would leave it indeterminate (raw `Ptr[T]`,
        primitive scalar without an in-class initializer).

    Empty-fields `__del__`-only records (the abstract-base pattern) stay
    default-constructible so derived classes can value-init the base
    subobject. Codegen and sema both consult this predicate so the C++
    build never silently deletes a constructor that sema reported as
    available.
    """
    return _del_default_ctor_blocker(record_info) is not None


def nocopy_declarer(rec: 'RecordInfo') -> 'RecordInfo | None':
    """The class whose `@nocopy` declaration holds for `rec`: itself or a
    base, unless a `__copy__` on the way down answers instead."""
    if rec.has_copy:
        return None
    if rec.declared_nocopy:
        return rec
    bases = filter(None, map(_record_info_of, rec.parents))
    return next(filter(None, map(nocopy_declarer, bases)), None)


def _del_default_ctor_blocker(rec: 'RecordInfo') -> str | None:
    """The reason `del_suppresses_default_ctor` holds (a one-clause
    explanation), or None."""
    if not rec.has_del:
        return None
    if rec.has_init and any(default is None for _, _, default in rec.init_params):
        return f"'{rec.name}' has '__del__' and required '__init__' parameters"
    if (owner := nocopy_declarer(rec)) is not None:
        return (f"'{rec.name}' has '__del__' and is declared '@nocopy'"
                if owner is rec else
                f"'{rec.name}' has '__del__' and its base '{owner.name}' is "
                f"declared '@nocopy'")
    if not rec.has_init:
        for fld in rec.fields:
            if (fld.default_expr is None and not fld.is_factory_default
                    and type_value_init_indeterminate(fld.type)):
                return (f"'{rec.name}' has '__del__' and nothing sets its "
                        f"field '{fld.name}'")
    return None


def cpp_default_init(typ: TpyType) -> CppDefaultInit:
    """`CppDefaultInit` of `typ`'s STORAGE form (a field, a value slot): "has
    a default constructor" is a conservative verdict
    (BUGS.md#literal-field-default-init-none): a plain record without `__init__` declares
    `X() = default;` regardless and C++ decides from its members. A union
    default-constructs its first alternative (`std::variant`'s rule), a
    tuple / Array is built from its elements, a record is its own fact --
    the one codegen decides a record with an `__init__` or copy operations
    its `X() = default;` by. Protocols and unknown
    types have no default constructor."""
    return _type_fact(typ, set())[0]


def placeholder_value_inits(typ: TpyType) -> bool:
    """Whether a slot of `typ` declared before its first value is written
    `T x{};`: a ValueType record, reached directly or through a tuple, an
    array or a union's first alternative. Value-init zeroes the fields a
    defaulted constructor would leave indeterminate; an `__init__` callable
    without arguments is the default constructor and runs (LANGUAGE_FEATURES
    "Placeholders run the default constructor"). A generic `T | None` in
    its trait form is a pointer at a reference instantiation, so it is
    value-initialized too: its empty value at either form."""
    if trait_form_local(typ) is not None:
        return True
    shape = _storage_shape(typ)
    if shape.parts:
        return any(placeholder_value_inits(part) for _c, part in shape.parts)
    rec = shape.record
    if rec is None:
        return False
    return rec.is_value_type and not (
        rec.is_native and shape.init_override is not None)



def placeholder_suffix(t: 'TpyType | None') -> str:
    """The declarator suffix of a slot declared before its first value:
    `{}` (value-initialized, `P p{};`) where `placeholder_value_inits`
    asks for it, else "" for the bare `T x;`."""
    if isinstance(t, TpyType) and placeholder_value_inits(t):
        return "{}"
    return ""

def emits_default_ctor(rec: 'RecordInfo') -> bool:
    """Whether codegen gives `rec` -- a record with an `__init__` or copy
    operations -- a C++ default constructor where it would otherwise have
    none (its `X() = default;`). A generic template always
    gets it unless `__del__` suppresses it: C++ deletes it per
    instantiation, which the fact at the instance answers."""
    return _record_fact(rec, (), set())[0] is not CppDefaultInit.NONE


def cpp_default_init_blocker(typ: TpyType) -> str | None:
    """The first reason, on the fact's own walk, that `typ` has no default
    constructor (a one-clause explanation), or None when it has one."""
    if cpp_default_init(typ) is not CppDefaultInit.NONE:
        return None
    shape = _storage_shape(typ)
    for clause, part in shape.parts:
        inner = cpp_default_init_blocker(part)
        if inner is not None:
            return clause(inner)
    if shape.record is not None and shape.init_override is None:
        return record_default_init_blocker(shape.record, shape.type_args)
    return "the type has no zero-argument constructor"


def missing_default_ctor(typ: TpyType) -> 'RecordInfo | None':
    """The class held by value in open type `typ` that has no default
    constructor at any instantiation, or None: what `cpp_default_init`
    cannot say of an open type, whose own answer waits for its arguments."""
    return _missing_default_ctor(typ, frozenset(), set())


def _missing_default_ctor(typ: TpyType, inside: frozenset[str],
                          seen: set[tuple]) -> 'RecordInfo | None':
    """`inside`: the classes the walk is in, which stops a recursive one at
    any type argument. `seen`: the instances already walked, so one that
    several fields share is walked once."""
    shape = _storage_shape(typ)
    rec = shape.record
    if rec is None:
        held = [part for _clause, part in shape.parts]
    elif shape.init_override is not None or rec.qualified_name() in inside:
        return None
    elif (key := (rec.qualified_name(), shape.type_args)) in seen:
        return None
    elif (own := _own_default_init(rec)) is not None:
        return rec if own is CppDefaultInit.NONE else None
    else:
        held = [t for _fld, t in _default_ctor_parts(rec, shape.type_args)]
        inside |= {rec.qualified_name()}
        seen.add(key)
    return next(filter(None, (_missing_default_ctor(t, inside, seen)
                              for t in held)), None)


def record_default_init_blocker(rec: 'RecordInfo', type_args: tuple = ()
                                ) -> str:
    """`cpp_default_init_blocker` for a record known to answer NONE."""
    if rec.is_native and rec.has_init:
        return f"'{rec.name}' has no zero-argument constructor"
    if (reason := _del_default_ctor_blocker(rec)) is not None:
        return reason
    for fld, t in _default_ctor_parts(rec, tuple(type_args)):
        inner = cpp_default_init_blocker(t)
        if inner is None:
            continue
        if fld is not None:
            return f"field '{fld.name}' has type '{t}' ({inner})"
        return (f"ancestor '{t.name}' (inherited by '{rec.name}') "
                f"has the same restriction: {inner}")
    return "a field or ancestor has no zero-argument constructor"


def unwrap_storage(typ: TpyType) -> TpyType:
    """Peel the wrappers that do not change a slot's C++ storage type. An
    owned `@dynamic` protocol keeps its `Own`: it is a handle
    (`std::unique_ptr` / `std::optional<coro>`), not the protocol."""
    t = typ
    while True:
        u = unwrap_readonly(unwrap_ref_type(unwrap_send_sync(t)))
        if (isinstance(u, OwnType)
                and not is_dyn_protocol(unwrap_readonly(u.wrapped))):
            u = u.wrapped
        if u is t:
            return t
        t = u


class StepKind(Enum):
    """What one step of the storage walk (`stored_parts`) reached: a leaf
    holding nothing a capability walks into, a composite of parts, or a
    record at its type arguments."""
    OPEN = auto()       # a type parameter: the instantiation answers
    VALUE = auto()      # a scalar, enum, pointer, view, callable, None, Any
    CLOSURE = auto()    # a template-mode callable: the closure type
    OPAQUE = auto()     # a protocol or an unknown type
    HEAP = auto()       # a native owning its parts through a heap buffer
    NATIVE = auto()     # a native whose layout the compiler cannot see
    FRAME = auto()      # a generator / coroutine frame
    OPTIONAL = auto()   # `T | None` at its storage form
    UNION = auto()      # every alternative of a union / recursive wrapper
    TUPLE = auto()      # every element
    ARRAY = auto()      # `T` x `extent` (None: an open extent)
    RECORD = auto()     # a record (a native one included) at its type args


class Step(NamedTuple):
    """One step of the storage walk: `parts` are (blocker clause, part type)
    pairs, the clause wrapping a part's reason; a record carries its
    `RecordInfo`, type args and the TypeDef's own default-construction
    verdict (`init_override`) for a runtime type the compiler cannot
    introspect."""
    kind: StepKind
    parts: tuple = ()
    record: 'RecordInfo | None' = None
    type_args: tuple = ()
    init_override: 'CppDefaultInit | None' = None
    extent: int | None = None


def stored_parts(typ: TpyType) -> Step:
    """What a value of `typ` physically holds at its storage form, one step
    down: the shared walk every storage capability (MOVE, DEFAULT_INIT,
    `init_has_effects`) sets its own boundary on. Keys on the TypeDef's
    `indirecting` / `elements` facts and the record's declarations, never on
    a type's name."""
    from .type_def_registry import is_array, is_enum_type, type_def_of
    t = unwrap_storage(typ)
    if isinstance(t, TypeParamRef):
        return Step(StepKind.OPEN)
    if is_fn_type(t):
        return Step(StepKind.CLOSURE)
    if isinstance(t, OptionalType):
        return Step(StepKind.OPTIONAL, parts=(
            ((lambda r: f"its value '{t.inner}' ({r})"), t.inner),))
    if isinstance(t, (PtrType, CallableType, NoneType, AnyType, OwnType,
                      IntLiteralType, FloatLiteralType, PendingListType,
                      PendingDictType, PendingSetType, PendingViewType)):
        return Step(StepKind.VALUE)
    if isinstance(t, TupleType):
        return Step(StepKind.TUPLE, parts=tuple(
            ((lambda r, i=i: f"tuple element {i} ({r})"), e)
            for i, e in enumerate(t.element_types)))
    alts = union_or_wrapper_alternatives(t)
    if alts:
        return Step(StepKind.UNION, parts=tuple(
            ((lambda r, a=a: f"its alternative '{a}' ({r})"), a)
            for a in alts))
    if isinstance(t, ConcreteFrameType):
        return Step(StepKind.FRAME)
    if not isinstance(t, NominalType) or t.is_protocol:
        return Step(StepKind.OPAQUE)
    if is_enum_type(t):
        return Step(StepKind.VALUE)
    if is_array(t):
        elem = t.get_element_type()
        if elem is None:
            return Step(StepKind.OPAQUE)
        n = t.type_args[1] if len(t.type_args) > 1 else None
        return Step(StepKind.ARRAY, parts=(
            ((lambda r: f"array element type ({r})"), elem),),
            extent=n if isinstance(n, int) else None)
    td = type_def_of(t)
    if td is None:
        return Step(StepKind.OPAQUE)
    rec = td.record
    override = td.cpp_default_init
    if override is None and (rec is None or rec.builtin_type_key):
        override = CppDefaultInit.NONE
    kind = StepKind.RECORD
    if rec is None or rec.is_native or rec.builtin_type_key:
        # `list` / `dict` / `set` own elements too: the buffer handoff is
        # what a move does, so indirecting is asked first.
        kind = StepKind.HEAP if td.is_indirecting else StepKind.NATIVE
    return Step(kind, record=rec, type_args=tuple(t.type_args),
                init_override=override)


class _Shape(NamedTuple):
    """DEFAULT_INIT's view of one `stored_parts` step: a leaf's own fact, a
    composite's parts, or a record at its type args with the TypeDef's own
    verdict (`init_override`)."""
    leaf: 'CppDefaultInit | None' = None
    parts: tuple = ()
    record: 'RecordInfo | None' = None
    type_args: tuple = ()
    init_override: 'CppDefaultInit | None' = None


def _storage_shape(typ: TpyType) -> _Shape:
    """DEFAULT_INIT's boundary over the shared walk: an Optional is empty and
    a union builds its first alternative (a `void`-like one is inert)."""
    step = stored_parts(typ)
    k = step.kind
    if k in (StepKind.OPEN, StepKind.VALUE, StepKind.OPTIONAL):
        return _Shape(leaf=CppDefaultInit.INERT)
    if k in (StepKind.CLOSURE, StepKind.OPAQUE):
        return _Shape(leaf=CppDefaultInit.NONE)
    if k is StepKind.FRAME:
        return _frame_default_shape(typ)
    if k is StepKind.UNION:
        first = step.parts[0][1]
        if is_void_like_type(first):
            return _Shape(leaf=CppDefaultInit.INERT)
        return _Shape(parts=(
            ((lambda r: f"its first alternative '{first}' ({r})"), first),))
    if k in (StepKind.TUPLE, StepKind.ARRAY):
        return _Shape(parts=step.parts)
    return _Shape(record=step.record, type_args=step.type_args,
                  init_override=step.init_override)


def _frame_default_shape(typ: TpyType) -> _Shape:
    """A frame object's TypeDef verdict, as the record walk reads any
    nominal's."""
    t = unwrap_storage(typ)
    td = _type_def_of(t)
    if td is None:
        return _Shape(leaf=CppDefaultInit.NONE)
    rec = td.record
    override = td.cpp_default_init
    if override is None and (rec is None or rec.builtin_type_key):
        override = CppDefaultInit.NONE
    return _Shape(record=rec, type_args=tuple(t.type_args),
                  init_override=override)


class MoveVerdict(Enum):
    """MOVE of a storage type: whether a value of it can be relocated into
    storage it was not built in (the `@nomove` rule), or whether that
    depends on an open type parameter or extent the instantiation fills."""
    MOVABLE = auto()
    NOT_MOVABLE = auto()
    DEPENDS = auto()

    def join(self, other: 'MoveVerdict') -> 'MoveVerdict':
        if MoveVerdict.NOT_MOVABLE in (self, other):
            return MoveVerdict.NOT_MOVABLE
        if MoveVerdict.DEPENDS in (self, other):
            return MoveVerdict.DEPENDS
        return MoveVerdict.MOVABLE


class CycleWalk:
    """A walk over records that may reach a record again while that
    record's own answer is in progress: there it takes the walk's assumed
    answer, which stands only inside that walk. An answer computed under
    the assumption about a record further up is not final, so only final
    answers (and `decisive` ones, which no assumption could have turned)
    are stored; the root's answer is final once it finishes."""

    def __init__(self) -> None:
        self._depth: dict = {}
        # The shallowest in-progress record an assumed answer stood for.
        self._low: float = math.inf

    def visit(self, key: Any, compute: Callable[[], Any], assumed: Any,
              store: Callable[[Any], None] | None = None,
              decisive: Callable[[Any], bool] = lambda _r: False) -> Any:
        depth = self._depth.get(key)
        if depth is not None:
            self._low = min(self._low, depth)
            return assumed
        depth = len(self._depth)
        self._depth[key] = depth
        outer, self._low = self._low, math.inf
        try:
            result = compute()
        finally:
            del self._depth[key]
        low = self._low
        self._low = min(outer, low)
        if store is not None and (low >= depth or decisive(result)):
            store(result)
        return result


def storage_move(typ: TpyType) -> MoveVerdict:
    """MOVE over the storage walk: a `@nomove` record (a native stub's
    included) is not movable, `__move__` makes its owner movable, a heap
    buffer or a frame moves whole, every other composite moves its parts."""
    return _step_move(stored_parts(typ), CycleWalk())


def _step_move(step: Step, walk: CycleWalk) -> MoveVerdict:
    k = step.kind
    if k is StepKind.OPEN:
        return MoveVerdict.DEPENDS
    if k in (StepKind.OPTIONAL, StepKind.UNION, StepKind.TUPLE,
             StepKind.ARRAY):
        verdict = MoveVerdict.MOVABLE
        for _clause, part in step.parts:
            verdict = verdict.join(_step_move(stored_parts(part), walk))
        if k is StepKind.ARRAY:
            if step.extent == 0:
                return MoveVerdict.MOVABLE
            if step.extent is None and verdict is MoveVerdict.NOT_MOVABLE:
                # Zero elements move nothing: the extent decides.
                return MoveVerdict.DEPENDS
        return verdict
    if k is StepKind.NATIVE:
        rec = step.record
        return (MoveVerdict.NOT_MOVABLE
                if rec is not None and rec.move_override is False
                else MoveVerdict.MOVABLE)
    if k is StepKind.RECORD:
        return _record_move(step.record, step.type_args, walk)
    return MoveVerdict.MOVABLE


def _record_move(rec: 'RecordInfo', type_args: tuple,
                 walk: CycleWalk) -> MoveVerdict:
    if rec.move_override is False:
        return MoveVerdict.NOT_MOVABLE
    if rec.has_move:
        return MoveVerdict.MOVABLE
    args = tuple(type_args)
    if not rec.type_params or not args:
        # The record at its own root: the solved fact.
        return (MoveVerdict.MOVABLE if rec.is_storage_movable
                else MoveVerdict.NOT_MOVABLE)
    memo = _move_memo()
    per_rec = memo.get(rec) if memo is not None else None
    if per_rec is not None and args in per_rec:
        return per_rec[args]

    def store(verdict: MoveVerdict) -> None:
        if memo is not None:
            memo.setdefault(rec, {})[args] = verdict

    # A record reached again inside its own parts is assumed movable: it
    # adds no part of its own.
    return walk.visit((rec.qualified_name(), args),
                      lambda: record_parts_move(rec, args, walk),
                      MoveVerdict.MOVABLE, store,
                      lambda v: v is MoveVerdict.NOT_MOVABLE)


def record_parts_move(rec: 'RecordInfo', type_args: tuple,
                      walk: CycleWalk | None = None) -> MoveVerdict:
    """MOVE of a record's stored parts at `type_args`: every field (one with
    an in-class default too) and every base; the record's own `@nomove` /
    `__move__` are its caller's."""
    if walk is None:
        walk = CycleWalk()
    verdict = MoveVerdict.MOVABLE
    for fld, t in labeled_fields_and_parents_under_args(rec, tuple(type_args)):
        if fld is None and isinstance(t, NominalType) and t.is_protocol:
            continue
        verdict = verdict.join(_step_move(stored_parts(t), walk))
        if verdict is MoveVerdict.NOT_MOVABLE:
            return verdict
    return verdict


def _move_memo() -> 'IdentityMap | None':
    """The per-compilation MOVE memo of generic records at concrete args;
    None while a facts solve is open (its answers are provisional)."""
    compiler = get_current_compiler()
    if compiler is None:
        return None
    state = current_state()
    if state is not None and state.solves:
        return None
    return compiler.storage_move_facts


# The key a composite's part has to its holder (a record's parts are "field"
# and "base").
_PART_KEYS = {StepKind.OPTIONAL: "inner", StepKind.UNION: "alternative",
              StepKind.TUPLE: "element", StepKind.ARRAY: "type_arg"}


def _labeled_step_parts(step: Step, labels: 'Mapping[StepKind, str]',
                        ) -> 'Iterator[tuple[tuple, str, TpyType]]':
    """The parts one step down that a capability asks one by one, as (key,
    label, part) for its explanation chain: a composite's, each labeled by
    its kind's text in `labels`, or a record's fields and base classes."""
    if step.kind in _PART_KEYS:
        name = _PART_KEYS[step.kind]
        for i, (_clause, part) in enumerate(step.parts):
            key = (name, i, part) if name == "element" else (name, part)
            yield key, labels[step.kind].format(i=i, part=part), part
    elif step.record is not None:
        for fld, part in labeled_fields_and_parents_under_args(
                step.record, step.type_args):
            if fld is not None:
                yield ("field", fld.name, part), f"field '{fld.name}: {part}'", part
            elif not (isinstance(part, NominalType) and part.is_protocol):
                yield ("base", part), f"base '{part}'", part


_COPY_LABELS = {StepKind.OPTIONAL: "{part}", StepKind.UNION: "{part}",
                StepKind.TUPLE: "element {i}: {part}",
                StepKind.ARRAY: "type argument '{part}'"}

_COPYABLE_PROTOCOL = NominalType("Copyable", is_protocol=True,
                                 _module_qname=qnames.COPYABLE)


def _own_type_args(rec: 'RecordInfo') -> tuple:
    """`rec`'s type arguments inside its own body: its parameters."""
    return tuple(TypeParamRef(p, kind=k) for p, k in
                 zip(rec.type_params, rec.type_param_kinds))


def _step_type_args(step: Step) -> tuple:
    """A record step's type arguments; a class named without any stands for
    itself, still open."""
    return step.type_args or _own_type_args(step.record)


def is_copyable_bound(bound: 'TpyType | None') -> bool:
    """Whether `bound` is `Copyable` or a protocol inheriting it."""
    return (isinstance(bound, NominalType) and bound.is_protocol
            and _protocol_ancestor_at(bound, _COPYABLE_PROTOCOL) is not None)


def _type_arg_parts(type_args: tuple) -> 'list[tuple[tuple, str, TpyType]]':
    return [(("type_arg", a), f"type argument '{a}'", a) for a in type_args
            if isinstance(a, TpyType)
            and not (isinstance(a, TypeParamRef) and a.kind is TypeParamKind.INT)]


def record_copy_parts(rec: 'RecordInfo', type_args: tuple,
                      ) -> 'tuple[str | None, list[tuple[tuple, str, TpyType]]]':
    """`copy_parts` of class `rec` at `type_args`. A `__copy__` copies what
    it likes: only a class parameter every overload of it bounds by
    `Copyable` must be copyable."""
    if rec.has_copy:
        hooks = rec.get_method_overloads("__copy__")
        return None, _type_arg_parts(tuple(
            a for p, a in zip(rec.type_params, type_args)
            if hooks and all(is_copyable_bound((h.type_param_bounds or {}).get(p))
                             for h in hooks)))
    parts = list(_labeled_step_parts(
        Step(StepKind.RECORD, record=rec, type_args=type_args), _COPY_LABELS))
    if ((rec.is_native or rec.builtin_type_key is not None)
            and not rec.is_borrowing_view):
        # A native that does not say it only borrows is taken to hold its
        # arguments (BUGS.md#native-generic-args-undeclared).
        parts += _type_arg_parts(type_args)
    own = "declared" if rec.declared_nocopy else "del" if rec.has_del else None
    return own, parts


def _copied_storage(typ: TpyType) -> TpyType:
    """The storage type a copy of `typ` makes: a recursive alias's own name
    is its body, and a literal not settled yet the container it spells."""
    t = unwrap_storage(typ)
    if (isinstance(t, AliasRef) and t.decl is not None
            and t.decl.body is not PENDING_ALIAS_BODY):
        t = unwrap_storage(t.decl.body)
    return t.spelled(t.parts()) if isinstance(t, PendingContainerType) else t


def copy_parts(typ: TpyType,
               ) -> 'tuple[str | None, list[tuple[tuple, str, TpyType]]]':
    """What a copy of `typ` copies, one step down the storage walk, as (key,
    label, part) in the order a cause is named; before it, why `typ` has no
    copy whatever its parts are ("declared" @nocopy, its own "del", a
    "frame", a "dyn" protocol), or None. The verdict (`copy_needs`), its
    cause (`copy_cause`) and the explanation chain all read this list."""
    t = _copied_storage(typ)
    step = stored_parts(t)
    if step.kind is StepKind.FRAME:
        return "frame", []
    if is_dyn_protocol(unwrap_readonly(unwrap_own(t))):
        return "dyn", []
    if step.kind is StepKind.ARRAY and step.extent == 0:
        return None, []
    if step.record is not None:
        return record_copy_parts(step.record, _step_type_args(step))
    if step.type_args:
        # A runtime type with no stub is taken to hold its arguments.
        return None, _type_arg_parts(step.type_args)
    return None, list(_labeled_step_parts(step, _COPY_LABELS))


def _joined_needs(parts: 'Iterable[TpyType]', walked: set[TpyType],
                  ) -> frozenset[str] | None:
    needs: frozenset[str] = frozenset()
    for part in parts:
        one = copy_needs(part, walked)
        if one is None:
            return None
        needs |= one
    return needs


def record_copy_needs(rec: 'RecordInfo') -> frozenset[str] | None:
    """`copy_needs` of class `rec` itself, over what it stores: the rule the
    record's solved facts (`is_nocopy`, `nocopy_params`) hold."""
    own, parts = record_copy_parts(rec, _own_type_args(rec))
    return (None if own is not None
            else _joined_needs((p for _k, _l, p in parts), set()))


def copy_needs(typ: TpyType, _walked: set[TpyType] | None = None,
               ) -> frozenset[str] | None:
    """COPY over the storage walk: None where a value of `typ` can never be
    copied, else the names of the open type parameters it stores, each of
    which must be copyable (none: `typ` is). A class answers its solved
    facts at its type arguments, so the walk never enters one."""
    if _walked is None:
        _walked = set()
    alias = unwrap_storage(typ)
    if isinstance(alias, (AliasRef, RecursiveAliasInstanceType)):
        # The needs are a union and a None ends the whole query, so a
        # recursive alias met a second time, on any path, adds nothing.
        if alias in _walked:
            return frozenset()
        _walked.add(alias)
    t = _copied_storage(typ)
    step = stored_parts(t)
    if step.kind is StepKind.OPEN:
        return frozenset({t.name})
    rec = step.record
    if rec is not None:
        if rec.is_nocopy:
            return None
        args = dict(zip(rec.type_params, _step_type_args(step)))
        return _joined_needs((args[p] for p in rec.nocopy_params), _walked)
    own, parts = copy_parts(t)
    return (None if own is not None
            else _joined_needs((p for _k, _l, p in parts), _walked))


def is_copyable(typ: TpyType) -> bool:
    """Whether nothing known about `typ` keeps it from being copied; a
    stored open type parameter is the instantiation's to answer."""
    return copy_needs(typ) is not None


def _names_record(typ: TpyType, rec: 'RecordInfo') -> bool:
    return (isinstance(typ, NominalType)
            and typ.qualified_name() == rec.qualified_name()
            or any(_names_record(t, rec) for t in typ.inner_types()))


def _first_blocked(rec: 'RecordInfo | None', own: str | None,
                   parts: 'list[tuple[tuple, str, TpyType]]') -> tuple:
    # A recursive class is no cause of its own: a part naming it comes last.
    blocked = sorted((rec is not None and _names_record(part, rec), i)
                     for i, (_key, _label, part) in enumerate(parts)
                     if not is_copyable(part))
    if blocked:
        return parts[blocked[0][1]][0]
    # No blocked part and no reason of its own: an import-cycle peer's
    # default answer (BUGS.md#import-cycle-peer-record-traits).
    return (own or "nocopy",)


def copy_cause(typ: TpyType) -> tuple | None:
    """Why `typ` cannot be copied, or None: the key of the first of its
    `copy_parts` that cannot, else its own reason as a one-tuple (`("del",)`).
    An Optional answers for its value."""
    if is_copyable(typ):
        return None
    step = stored_parts(_copied_storage(typ))
    if step.kind is StepKind.OPTIONAL:
        return copy_cause(step.parts[0][1])
    cause = _first_blocked(step.record, *copy_parts(typ))
    if cause == ("nocopy",) and step.record is not None:
        # The class's fact is decided at its own parameters, an open extent
        # included; no part need be in the way at this instance's.
        return record_copy_cause(step.record) or cause
    return cause


def record_copy_cause(rec: 'RecordInfo') -> tuple | None:
    """`copy_cause` of class `rec` itself."""
    if not rec.is_nocopy:
        return None
    return _first_blocked(rec, *record_copy_parts(rec, _own_type_args(rec)))


_MOVE_LABELS = {StepKind.OPTIONAL: "value '{part}'",
                StepKind.UNION: "alternative '{part}'",
                StepKind.TUPLE: "element {i}: {part}",
                StepKind.ARRAY: "element '{part}'"}


def storage_move_parts(t: TpyType) -> 'Iterator[tuple[tuple, str, TpyType]]':
    """The parts MOVE walks one step below `t`, labeled for the explanation
    chain (`storage_write.refusal_text`)."""
    step = stored_parts(t)
    if step.kind in (StepKind.HEAP, StepKind.NATIVE):
        return
    rec = step.record
    if rec is None or (rec.move_override is not False and not rec.has_move):
        yield from _labeled_step_parts(step, _MOVE_LABELS)


def storage_move_leaf_reason(t: TpyType) -> str:
    step = stored_parts(t)
    if (step.kind in (StepKind.RECORD, StepKind.NATIVE)
            and step.record is not None
            and step.record.move_override is False):
        return "marked @nomove"
    return "not movable"


def _type_fact(typ: TpyType, visiting: set) -> tuple[CppDefaultInit, bool]:
    """(fact, cyclic): `cyclic` marks a fact that assumed an inert record
    already on the walk, which is therefore not cached."""
    shape = _storage_shape(typ)
    if shape.leaf is not None:
        return shape.leaf, False
    if shape.parts:
        init, cyclic = CppDefaultInit.INERT, False
        for _clause, part in shape.parts:
            f, c = _type_fact(part, visiting)
            init = init.meet(f)
            cyclic = cyclic or c
        return init, cyclic
    if shape.init_override is not None or shape.record is None:
        return shape.init_override, False
    return _record_fact(shape.record, shape.type_args, visiting)


def _first_alternative(t: TpyType) -> TpyType | None:
    """The alternative a union's variant (a recursive alias's wrapper
    included) default-constructs, or None for a non-union."""
    alts = union_or_wrapper_alternatives(t)
    return alts[0] if alts else None


def init_is_default_ctor(rec: 'RecordInfo') -> bool:
    """Whether the record's OWN `__init__` is its C++ default constructor:
    it takes no argument, or defaults every one (a structural-protocol
    parameter only when it is optional -- the ctor template then delegates
    its zero-argument form). A default each call computes still makes the
    call with none: the C++ zero-argument constructor then delegates
    (`delegating_default_ctor`)."""
    if not rec.defines_own_init:
        return False
    if any(d is None for _n, _t, d in rec.init_params):
        return False
    return all(_protocol_param_optional(pt) is not False
               for _n, pt, _d in rec.init_params)


def _protocol_param_optional(pt: TpyType) -> bool | None:
    """Of a parameter typed `pt`: whether it is a structural-protocol one
    that takes `None` (True) or one that does not (False); None for any
    other parameter (`protocol_param_alternatives`, the classifier the
    constructor's template parameters are emitted by)."""
    alts = protocol_param_alternatives(pt)
    if alts is None:
        return None
    return any(a is NONE for a in alts)


def delegating_default_ctor(rec: 'RecordInfo | None') -> bool:
    """Whether the class's zero-argument C++ constructor is generated to
    delegate to its `__init__` one (`K() : K(<args>) {}`): an `__init__`
    taking no argument (`init_is_default_ctor`) with an optional structural
    protocol parameter (a template constructor never serves as the
    zero-argument one) or a default computed at each call, which no C++
    declaration writes. A native class has no generated constructor."""
    if (rec is None or rec.is_native
            or not init_is_default_ctor(rec)):
        return False
    return any(
        _protocol_param_optional(pt)
        or (d is not None and per_call_default(d))
        for _n, pt, d in rec.init_params)


def _default_ctor_parts(rec: 'RecordInfo', type_args: tuple
                        ) -> Iterator[tuple[Optional['FieldInfo'], TpyType]]:
    """What a defaulted default constructor constructs: every field without
    an in-class initializer, then every base class (a protocol base is no
    C++ subobject that needs arguments)."""
    for fld, t in labeled_fields_and_parents_under_args(rec, type_args):
        if fld is None and isinstance(t, NominalType) and t.is_protocol:
            continue
        if fld is None or fld.default_expr is None:
            yield fld, t


def _default_ctor_memo() -> 'IdentityMap':
    """The active compilation's per-record fact memo
    (`Compiler.default_ctor_facts`: record -> {type args: fact}); a
    throwaway one outside a compilation."""
    compiler = get_current_compiler()
    if compiler is None:
        return IdentityMap()
    return compiler.default_ctor_facts


def _own_default_init(rec: 'RecordInfo') -> 'CppDefaultInit | None':
    """The part of `_record_fact` class `rec`'s own declarations decide,
    whatever its type arguments are; None where its fields and bases do."""
    if rec.is_native and rec.has_init:
        # A @native ValueType's default constructor is asserted beside its
        # declaration.
        return (CppDefaultInit.INERT
                if rec.is_value_type or all(
                    d is not None for _n, _t, d in rec.init_params)
                else CppDefaultInit.NONE)
    if del_suppresses_default_ctor(rec):
        return CppDefaultInit.NONE
    return CppDefaultInit.USER_INIT if init_is_default_ctor(rec) else None


def _record_fact(rec: 'RecordInfo', type_args: tuple,
                 visiting: set) -> tuple[CppDefaultInit, bool]:
    """A record's fact at `type_args`: the user `__init__` when it
    is the default constructor (USER_INIT), else `X() = default;` over the
    fields and bases, whose meet it is -- at an OPEN instantiation (a
    generic definition, or type args that still name a type-kind
    parameter) the template's own emission: C++ deletes it per
    instantiation. A `@native`
    record's stub `__init__` declares its C++ constructors; a stub without
    one declares an aggregate of its fields."""
    args = tuple(type_args)
    memo = _default_ctor_memo()
    per_rec = memo.get(rec)
    if per_rec is not None and args in per_rec:
        return per_rec[args], False
    key = (rec.qualified_name(), args)
    if key in visiting:
        return CppDefaultInit.INERT, True
    open_inst = bool(rec.type_params) and (
        not args or any(contains_type_kind_param(a) for a in args
                        if isinstance(a, TpyType)))
    cyclic = False
    own = _own_default_init(rec)
    if own is not None:
        fact = own
    elif open_inst:
        fact = CppDefaultInit.INERT
    else:
        fact = CppDefaultInit.INERT
        visiting.add(key)
        try:
            for _fld, t in _default_ctor_parts(rec, args):
                f, c = _type_fact(t, visiting)
                fact = fact.meet(f)
                cyclic = cyclic or c
        finally:
            visiting.discard(key)
    if not cyclic:
        if per_rec is None:
            per_rec = {}
            memo[rec] = per_rec
        per_rec[args] = fact
    return fact, cyclic


@dataclass
class FieldInfo:
    """Information about a record field."""
    name: str
    type: TpyType
    default_value: Optional[str] = None
    default_expr: Optional[Any] = None  # TpyExpr from parser (avoid circular import)
    is_factory_default: bool = False  # True for field(default_factory=...)
    loc: Optional[Any] = None  # SourceLocation from parse.py (avoid circular import)
    native_name: Optional[str] = None  # C++ member name override from native_field(...)

    @fact(Seal.SIGNATURES, Kind.DERIVED)
    def written_type(self) -> 'TpyType':  # type: ignore[empty-body]
        """A class constant's type as its declaration writes it, its `_`
        filled, where `type` is its storage (`Final[str]` writes `str` and
        stores a view). Published where the type is settled: a spelled
        one's at its class's registration, a filled one's by the constants
        step. Instance fields have none."""

    @fact(Seal.SIGNATURES, Kind.DERIVED)
    def constant_value(self) -> 'object':  # type: ignore[empty-body]
        """A compile-time class constant's folded value (int, float, bool,
        str, bytes or None), which a default narrowing it or constructing a
        number from it reads. Published by the constants step for a
        constant that folds to one; a mutable ClassVar's and instance
        fields have none."""


class _NoValue:
    """No folded value (`JudgedDefault.value`)."""

    def __repr__(self) -> str:
        return "NO_VALUE"


NO_VALUE: object = _NoValue()


@dataclass(frozen=True)
class JudgedDefault:
    """What the analyzer judged a default to be: its analyzed `type`; its folded Python `value` (int, float, bool, str, bytes or
    None; `NO_VALUE` when it folds to none); `ref`, the stamped read of the
    constant it is, when it reads one (an enum member, a `Final`, a class
    constant; its type `ref_type`), alone or under a widening numeric
    constructor (`ref_class`, the class that constructor builds); whether
    it is `fresh`, a value built at each call or construction omitting it
    and no constant (a field's `default_factory` call, or a value-type
    expression); the modules defining what it reads, builds or calls
    (`modules`)."""
    type: 'TpyType | None'
    value: object = NO_VALUE
    ref: 'Any | None' = None  # TpyExpr (avoid circular import)
    ref_type: 'TpyType | None' = None
    ref_class: 'TpyType | None' = None
    fresh: bool = False
    # Judged at a type parameter's slot, its value alone.
    generic: bool = False
    # The node judged, where the default is written, carrying the referent
    # stamps its every copy's fill and render read.
    written: 'Any | None' = None
    modules: frozenset[str] = field(default_factory=frozenset)
    # Its source text as written, which a diagnostic at a call filling it
    # quotes (`QuotedLocation`); None when it spans several lines.
    spelled: 'str | None' = None

    @property
    def has_value(self) -> bool:
        return self.value is not NO_VALUE


class DefaultDecl(Shared):
    """The owner of one written default's judgment, created where the
    default is declared and carried by its root node. Every copy of the
    node -- an overload copy, an `@auto_readonly` clone, a macro's unshared
    field, a parent's field read by a child's `__init__` -- shares it, so
    the default is judged once."""

    def __init__(self, loc: 'Any' = None, factory: bool = False) -> None:
        self.loc = loc
        # A dataclass field's `default_factory` call, run per construction.
        self.factory = factory

    def __copy__(self) -> 'DefaultDecl':
        return self

    def qualified_name(self) -> str:
        return f"default at {self.loc}"

    @fact(Seal.BODIES, Kind.DERIVED)
    def judged(self) -> 'JudgedDefault':  # type: ignore[empty-body]
        """The default as the expression analyzer judged it once, where it
        is written: its type, its folded value and the constant it reads.
        Every declaration and call using the default reads it at its own
        slot. Published before the module's top-level statements; a
        signature registered during body analysis is judged at once."""


class SlotKind(Enum):
    """The position a judged default fills, each analyzed as its twin: a
    parameter's as the explicit argument, a field's as `self.f = v` in a
    constructor, an `@export` glue slot's as its owned boundary local."""
    PARAM = auto()
    FIELD = auto()
    GLUE = auto()


@dataclass(frozen=True)
class DefaultLanding:
    """A judged default analyzed at one slot by the ordinary analyzer
    (`DefaultJudge.land_*`): `node` is the analyzed twin of `kind` -- the
    coerced argument (PARAM), the `self.f = v` assignment (FIELD), the
    boundary local's declaration (GLUE) -- built from the default's
    materialized node `source`, whose boundary holds the union member the
    analyzer landed it in. `default` is the default the slot holds;
    `callee` / `index` name the parameter, `record` the field's class;
    `module` is the module that analyzed it. A
    `default_factory` call is the call every construction runs, analyzed
    as that call written at the slot; at a field a user-written
    `__init__` owns (`init_owned`) it runs in no initializer: CPython's
    dataclass runs a factory only in the `__init__` it synthesizes."""
    kind: SlotKind
    slot: 'TpyType'
    node: Any  # TpyExpr / TpyStmt (avoid circular import)
    source: Any
    module: str
    default: Any
    callee: 'FunctionInfo | None' = None
    index: int = -1
    record: str | None = None
    init_owned: bool = False
    # The class a `default_factory` constructs with no argument
    # (`field(default_factory=K)`) when that construction fills a default
    # computed at each call: its zero-argument C++ constructor computes it.
    factory_class: 'TpyType | None' = None
    # A copied default: each written node with its copy in `source`
    # (`filled_default`'s pairs); for a folded value, the default with its
    # literal.
    pairs: 'IdentityMap | None' = None
    # The default was folded to one literal (`materialized_default`): its
    # written nodes are parts of that value.
    folded: bool = False


class DefaultLandings:
    """Each slot's analyzed default (`DefaultLanding`), stored with the slot
    it fills: a parameter's by its declaration's body (an overload copy, an
    `@auto_readonly` clone and each dataclass subclass's `__init__` are
    bodies of their own; a constructor with none by its declaring class)
    and index, a field's by its class and name, an `@export` glue slot's by
    the exported body (or bodiless constructor's class) and index."""

    def __init__(self) -> None:
        self._by_role: dict[SlotKind, IdentityMap[Any, dict[Any, DefaultLanding]]] = {}

    def put(self, role: SlotKind, owner: Any, key: Any,
            landing: DefaultLanding) -> None:
        table = self._by_role.setdefault(role, IdentityMap())
        table.setdefault(owner, {})[key] = landing

    def get(self, role: SlotKind, owner: Any,
            key: Any) -> 'DefaultLanding | None':
        table = self._by_role.get(role)
        slots = table.get(owner) if table is not None else None
        return slots.get(key) if slots is not None else None

    def of_role(self, role: SlotKind
                ) -> 'Iterator[tuple[Any, Any, DefaultLanding]]':
        """Every (owner, key, landing) of `role`, in the order stored."""
        table = self._by_role.get(role)
        if table is None:
            return
        for owner, slots in table.items():
            for key, landing in slots.items():
                yield owner, key, landing


def own_default(expr: Any, loc: Any = None, factory: bool = False) -> Any:
    """Give a written default `expr` the declaration owning its judgment
    (kept when it has one; `factory` for a `default_factory` call); returns
    `expr`."""
    if expr.default_decl is None:
        expr.default_decl = DefaultDecl(loc if loc is not None else expr.loc,
                                        factory)
    return expr


def judged_of(expr: Any) -> 'JudgedDefault | None':
    """The published judgment of default `expr` (None, or a slot marker
    that is no expression, has none), else None."""
    decl = getattr(expr, "default_decl", None)
    if decl is None or not is_published(decl, DefaultDecl.judged):
        return None
    return decl.judged


def judged_now(expr: Any) -> 'JudgedDefault | None':
    """The judgment of default `expr` (`judged_of`), judged on demand when
    a call meets it before its own module's drain did
    (`Compiler.default_pulls`): a default analyzed earlier -- another
    default, a field initializer -- may call the function owning it. The
    pulls close once the declarations are judged: a body only reads
    published judgments."""
    judged = judged_of(expr)
    if judged is not None:
        return judged
    decl = getattr(expr, "default_decl", None)
    compiler = get_current_compiler()
    if decl is None or compiler is None:
        return None
    pull = compiler.default_pulls.get(decl)
    assert pull is not None, (
        f"internal error: the default at {expr.loc} was never judged")
    return pull()


def per_call_default(expr: Any) -> bool:
    """Whether default `expr` is evaluated at each call omitting it
    (`JudgedDefault.fresh`), a field's `default_factory` aside: the one a
    call to a concrete callee passes as its argument. Sema's question: a
    default not judged yet is judged now (`judged_now`)."""
    judged = judged_now(expr)
    return (judged is not None and judged.fresh
            and not expr.default_decl.factory)


def per_call_judged(expr: Any) -> bool:
    """`per_call_default` of a default sema has judged, as codegen and
    the lowering ask it: read off the published judgment, never judged
    here."""
    decl = getattr(expr, "default_decl", None)
    if decl is None:
        return False
    judged = judged_of(expr)
    assert judged is not None, (
        f"internal error: the default at {expr.loc} was never judged")
    return judged.fresh and not decl.factory


def default_read(expr: Any) -> Any:
    """The constant read default `expr` renders through (`JudgedDefault.ref`
    under any widening constructor around it, as written), else the
    written node itself (`written_default`)."""
    judged = judged_of(expr)
    node = written_default(expr)
    if judged is None or judged.ref is None:
        return node
    while getattr(node, "args", None):
        node = node.args[0]
    return node


def written_default(expr: Any) -> Any:
    """The node default `expr` -- or the copy of it a slot holds -- was
    judged as, where it is written, which carries the referent stamps
    (`JudgedDefault.written`); `expr` itself before its judgment."""
    judged = judged_of(expr)
    return judged.written if judged is not None and judged.written is not None else expr


@dataclass
class PropertyInfo:
    """Descriptor for a @property on a record."""
    name: str
    # Every accessor body's own FunctionInfo, getter clones first, then the
    # setter -- so each body's analysis facts have a home.
    accessors: list['FunctionInfo'] = field(default_factory=list)

    @property
    def getter(self) -> 'FunctionInfo':
        """The getter call sites bind: the first live getter body's."""
        return next(fi for fi in self.accessors if fi.is_property_getter)

    @property
    def setter(self) -> Optional['FunctionInfo']:
        return next((fi for fi in self.accessors if fi.is_property_setter), None)

    @property
    def type(self) -> TpyType:
        return self.getter.return_type


class InitInheritBlock(Enum):
    """Why an `__init__`-less class does not inherit its parent's
    constructors."""
    FIELD_WITHOUT_DEFAULT = "field_without_default"
    NATIVE = "native"
    BASE_WITHOUT_INIT = "base_without_init"
    RETURN_EXCEPTION = "return_exception"
    BARE_GENERIC_BASE = "bare_generic_base"
    SEVERAL_INIT_BASES = "several_init_bases"


class BaseInitDuty(Enum):
    """What a child `__init__` owes one direct base (`base_init_duty`)."""
    # Nothing owed: a protocol or a builtin container base.
    NONE = "none"
    # A class in the base's ancestry, TPy or `@native` alike, defines
    # `__init__`: skipping the call is a warned divergence, since C++ builds
    # the base with its default constructor (which must exist), running a
    # zero-argument `__init__` Python never calls or filling fields Python
    # leaves unset. A return exception's `Exception` base is owed the call
    # too: it sets the message.
    CALL = "call"
    # Skipping the call builds the base with its C++ default constructor,
    # which must exist.
    DEFAULT = "default"


class InitInheritBlocker(NamedTuple):
    """The recorded `InitInheritBlock`, for the diagnostic on arguments
    passed through the class."""
    kind: InitInheritBlock
    name: str | None = None   # the offending field or base, for the kinds that have one


@dataclass
class RecordInfo:
    """Information about a user-defined record (class) or builtin type.

    For generic records like Stack[T]:
    - type_params stores the type parameter names (e.g., ["T"])
    - type_param_kinds stores the kind of each type param (TYPE or INT)
    - type_param_bounds stores bounds for each type param (e.g., {"T": Comparable})

    For generic records with integer type params like Matrix[T, N: int]:
    - type_params = ["T", "N"]
    - type_param_kinds = [TYPE, INT]

    For class inheritance:
    - parent stores the parent type (user-defined RecordType or builtin TpyType)
    - implemented_protocols stores explicitly declared protocol implementations

    For builtin types:
    - extends_protocols stores protocol implementations (e.g., ["NativeIterable[T]"])
    - Methods have cpp_template or native_function for codegen
    - __init__ overloads in methods store constructor signatures with cpp_template
    """
    name: str
    fields: list[FieldInfo]
    has_init: bool = False
    inherits_init_from: 'Optional[NominalType]' = None  # Set when init_params were copied from an MRO ancestor; drives `using Base::Base;` codegen.
    init_inherit_blocker: Optional[InitInheritBlocker] = None  # Set instead when a class without __init__ could not inherit one.
    init_params: list[tuple[str, TpyType, Optional[str]]] = field(default_factory=list)  # (name, type, default)
    # The constructor a record with no `__init__` builds from its fields (a
    # `@native` field constructor, a TypedDict): one signature, synthesized
    # at registration, that a construction binds as it binds an `__init__`.
    field_ctor: Optional['FunctionInfo'] = None
    methods: dict[str, list['FunctionInfo']] = field(default_factory=dict)  # method_name -> list of overloads
    properties: dict[str, 'PropertyInfo'] = field(default_factory=dict)  # property_name -> PropertyInfo
    class_constants: dict[str, FieldInfo] = field(default_factory=dict)  # class-scoped Final/ClassVar storage; partitioned out of `fields` during sema registration
    class_constants_finality: dict[str, bool] = field(default_factory=dict)  # per-entry: True for Final (read-only, static constexpr), False for mutable ClassVar (static inline)
    # Final class constants whose initializer is not a C++ constant
    # expression (sema's `final_is_runtime`): `static inline const`.
    runtime_class_constants: set[str] = field(default_factory=set)
    type_params: list[str] = field(default_factory=list)  # ["T", "U"] for class Stack[T, U]
    type_param_kinds: list[TypeParamKind] = field(default_factory=list)  # [TYPE, INT] for class Matrix[T, N: int]
    type_param_bounds: dict[str, 'NominalType'] = field(default_factory=dict)  # {"T": Comparable} (must be protocols)
    type_factory: "Optional[Callable[..., TpyType]]" = None  # Factory to create concrete type from params
    parents: list['TpyType'] = field(default_factory=list)  # Direct base classes in source order (equals MRO tail order, enforced by _check_multi_base_order).
    mro_ancestors: list['TpyType'] = field(default_factory=list)  # C3 linearization of ancestors (self excluded), populated by validate_record_inheritance
    # True if a C++ member (own or MRO-inherited method/field/property/class-
    # constant) shares a name with a same-module record/enum/@dynamic-protocol,
    # so the member shadows that type in record scope -- codegen/THIR then render
    # local type references fully-qualified. Computed once by sema after
    # inheritance validation; the single source both consumers read.
    shadows_local_type: bool = False
    implemented_protocols: list['NominalType'] = field(default_factory=list)  # Explicit protocol implementations
    # Qualified names of every protocol this record implements directly OR
    # transitively via parent-protocol chains. Populated once by sema
    # after implemented_protocols is finalized; never mutated afterward.
    # Single source of truth for record-implements-protocol queries; see
    # tpyc.type_def_registry.is_subtype.
    transitive_supertypes: frozenset[str] = field(default_factory=frozenset)
    _is_polymorphic_class: 'Optional[bool]' = None  # Lazy cache for is_polymorphic_class_type; populated on first call
    # Materialized by the declaration shape step (`classify_throwable`) so both
    # sema (slicing-rule, conformance check) and codegen (auto-emit) read
    # one source of truth instead of re-walking the MRO each time.
    implements_throwable: bool = False
    inherits_base_exception: bool = False
    # A `ReturnException` class is a plain value that travels in the error slot
    # of a std::expected and is never thrown: it keeps `Exception` among its
    # Python bases (CPython requires it) but is not a Throwable, so
    # `implements_throwable` is False for it.
    is_return_exception: bool = False

    @property
    def is_native_exception_class(self) -> bool:
        """A runtime-defined exception class of either tier (`::tpy::OSError`,
        `::tpy::StopIteration`): constructed by its `@native` C++ name."""
        return self.is_native and (self.implements_throwable
                                   or self.is_return_exception)
    extends_protocols: list[str] = field(default_factory=list)  # Protocol extensions: ["NativeIterable[T]"]
    native_name: Optional[str] = None  # C++ name for @native/@native_c records (e.g., "SDL_Rect")
    is_native: bool = False       # True for @native or @native_c records
    is_native_c: bool = False     # True for @native_c specifically
    is_indirecting: bool = False  # True for @native(indirecting=True) records that own heap storage of T (cycle-breaking)
    owns_elements: bool = False  # True for @native(elements=True): values own their type arguments' values as elements
    is_borrowing_view: bool = False  # True for @native(borrowing_view=True): values are borrow handles (lifetime-checked)
    iter_yields_ref_tuple_proxies: bool = False  # True for @native(iter_yields_ref_tuple_proxies=True)
    # The @nocopy declaration; the effective answer (`is_nocopy`, a managed
    # fact like `is_send` / `is_sync`) is derived by sema/record_traits.py.
    declared_nocopy: bool = False
    match_args: tuple[str, ...] | None = None  # Positional match arg names (set by macro, mirrors __match_args__)
    is_frozen: bool = False       # True for @dataclass(frozen=True) (field mutation rejected)
    is_typed_dict: bool = False   # True for TypedDict (struct with string-literal subscript)
    is_total_false: bool = False  # True for TypedDict(total=False) -- all fields Optional, absent by default
    is_value_type: bool = False   # True for ValueType marker protocol
    # Decorator overrides: True from @unsafe_send/@unsafe_sync, False from
    # @nosend/@nosync, None = structural auto-derive. Consulted by the
    # generic-record per-instantiation walk in NominalType.is_send/is_sync;
    # for non-generic records sema/record_traits.py folds them into the
    # published is_send/is_sync.
    send_override: bool | None = None
    sync_override: bool | None = None
    # Conditional overrides (@unsafe_send/@unsafe_sync with if_params_*): a tuple of
    # marker-trait qnames (tpy.Send / tpy.Sync) every type param must satisfy
    # for the trait to hold at a given instantiation; None = not conditional.
    # Consulted by NominalType.is_send/is_sync between the unconditional
    # override and the structural walk.
    send_override_when: tuple[str, ...] | None = None
    sync_override_when: tuple[str, ...] | None = None
    has_del: bool = False           # True if class declares __del__ (needs drop flag)
    has_copy: bool = False          # True if class defines __copy__ (custom copy semantics)
    has_move: bool = False          # True if class defines __move__ (custom relocating move)
    is_movable: bool = True         # False if a field/parent is non-movable and no __move__; derived by sema
    move_override: bool | None = None  # False from @nomove; None = structural auto-derive
    builtin_type_key: str | None = None  # e.g. "builtins.list" -- links .py class to type_factory
    # Methods this class declares as meant to hide an ancestor's (a macro's
    # synthesized `__eq__` on a subclass): never a lost override.
    hides_parent_methods: frozenset[str] = frozenset()
    virtual_raise: bool = False  # @virtual_raise: `raise X(args)` routes through the dispatching C++ __raise__, not a fresh throw
    module: str | None = None  # The module that identifies the class (`public_module_name`); used for qualified_name()
    defining_module: str | None = None  # The module of the file the class is written in; used by re-export logic to look up the record through ModuleInfo.records
    exposed_to_host: bool = False  # True for a bare `@export` class in an ext_module: exposed as a CPython type (PyType_FromSpec). Mirrors TpyFunction.exposed_to_host.
    enum_companion_of: str | None = None  # The enum whose body's methods this record carries (`__enum_<Name>`); never bound by name, reached through EnumInfo.companion
    # Where the class body first binds each name -- a nested class / enum, a
    # method, a field or constant given a value (bare name ->
    # SourceLocation): a default written before that point does not see it.
    body_locs: dict[str, Any] = field(default_factory=dict)
    # Field names (declared on THIS record) that some body assigns outside an
    # `__init__` with a bare-`self` receiver -- i.e. the field can be REBOUND
    # after construction. Populated during Phase-1 body analysis at the
    # field-store check. The CPython-interop borrow-view gate admits only
    # never-rebound fields: a live view aliases the field's storage SLOT, so
    # a rebind would show through it where Python's rebind leaves the old
    # object intact.
    fields_rebound_outside_init: set[str] = field(default_factory=set)

    # The derived record traits, solved per module at its `types` seal
    # (sema/record_traits.py).

    @fact(Seal.TYPES, Kind.DERIVED,
          cycle_peer_default=lambda r: r.declared_nocopy or (r.has_del and not r.has_copy))
    def is_nocopy(self) -> bool:  # type: ignore[empty-body]
        """The record can never be copied, whatever its type arguments: it is
        declared @nocopy, or it defines no `__copy__` and has a `__del__`, or
        a field or base that can never be copied. The declaration alone is
        `declared_nocopy`; `typesys.copy_cause` says why."""

    @fact(Seal.TYPES, Kind.DERIVED, cycle_peer_default=lambda r: frozenset(
        a.name for a in _own_type_args(r) if a.kind is TypeParamKind.TYPE))
    def nocopy_params(self) -> frozenset[str]:  # type: ignore[empty-body]
        """The type parameters whose arguments must be copyable for an
        instantiation to be: the ones the record stores by value, or those
        its `__copy__` bounds by `Copyable`. Empty where `is_nocopy`."""

    @fact(Seal.TYPES, Kind.DERIVED, cycle_peer_default=lambda _r: False)
    def is_send(self) -> bool:  # type: ignore[empty-body]
        """The record may move across threads: every field and base is Send
        (a field naming a type parameter counts as Send here and is checked
        per instantiation), unless @unsafe_send / @nosend decides."""

    @fact(Seal.TYPES, Kind.DERIVED,
          cycle_peer_default=lambda r: r.move_override is not False)
    def is_storage_movable(self) -> bool:  # type: ignore[empty-body]
        """MOVE at the record's own root (`typesys.storage_move`): not
        `@nomove`, and `__move__` or every stored part (a field with an
        in-class default included, a base) movable; a part naming a type
        parameter counts as movable here and is asked per instantiation."""

    @fact(Seal.TYPES, Kind.DERIVED, cycle_peer_default=lambda _r: False)
    def is_sync(self) -> bool:  # type: ignore[empty-body]
        """The record may be shared across threads: every field and base is
        Sync, unless @unsafe_sync / @nosync decides."""

    @fact(Seal.EXPANDED, Kind.EXPANDED)
    def emitted_member_order(self) -> 'list[FieldInfo]':  # type: ignore[empty-body]
        """The own fields in C++ member order (read through
        `emitted_fields`). A default-linkage class whose final `__init__`
        has a body takes the order that constructor initializes them in,
        decided over the expanded body; every other class keeps its
        declared field order. The declared view (`fields`) is unchanged."""

    @property
    def is_keyword_stub(self) -> bool:
        """True for @builtin_type stubs with no methods or fields.

        These exist only for parser/import resolution (e.g. typing.Protocol,
        typing.overload) and should not generate C++ code.
        """
        return self.builtin_type_key is not None and not self.methods and not self.fields

    @property
    def stub_names_hidden(self) -> bool:
        """Whether this type's dunders and their parameter names are a
        stub's, which the user never wrote (a builtin type's): a
        diagnostic about an operation on it speaks in the operation's
        terms (`dict key`, `slice assignment`), never in the stub's."""
        return self.builtin_type_key is not None

    @property
    def display_name(self) -> str:
        """The name a diagnostic spells: an enum's companion is the enum the
        user wrote, never its internal record name."""
        return self.enum_companion_of or self.name

    @property
    def defines_own_init(self) -> bool:
        """Whether this class's own body defines `__init__`: one inherited
        from a parent (`using Base::Base`) or a TypedDict's field-wise
        constructor does not count."""
        return self.has_init and self.inherits_init_from is None and not self.is_typed_dict

    def is_final_class_constant(self, name: str) -> bool:
        """True if `name` is declared on this record as a Final class
        constant (read-only `static constexpr`); False for mutable
        ClassVar (`static inline`). Defaults to True for missing keys --
        treating absent metadata as the safer read-only interpretation
        prevents accidental mutation if the finality dict drifts from
        `class_constants`.
        """
        return self.class_constants_finality.get(name, True)

    def is_recorded_final_constant(self, name: str) -> bool:
        """True only if this record records `name` as a Final class
        constant: the durable reading a lifetime takes, where a missing
        entry means a slot that may be rebound."""
        return self.class_constants_finality.get(name, False)

    def get_method(self, name: str) -> Optional['FunctionInfo']:
        """Get first overload of a method (for single-overload cases)."""
        overloads = self.methods.get(name)
        return overloads[0] if overloads else None

    def get_method_overloads(self, name: str) -> list['FunctionInfo']:
        """Get all overloads for a method."""
        return self.methods.get(name, [])

    def declares_str_or_repr(self) -> bool:
        """Whether the record itself declares `__str__` or `__repr__` (an
        inherited one is not in `methods`). Sema's Stringable rule and every
        lowering sink rendering through `::tpy::__str__` must agree on this
        fact, so both read it here."""
        return bool(self.get_method_overloads("__str__")
                    or self.get_method_overloads("__repr__"))

    def is_generic(self) -> bool:
        """Return True if this is a generic record with type parameters."""
        return bool(self.type_params)

    def emitted_fields(self) -> 'list[FieldInfo]':
        """The own fields in C++ member order (`emitted_member_order`)."""
        return self.emitted_member_order

    def qualified_name(self) -> str:
        """Stable qname for this record, usable as the key for type_def_of / TypeDef lookup."""
        return self.builtin_type_key or declared_qname(self.module, self.name)


def accessor_role(fn: "FunctionInfo | TpyFunction") -> str | None:
    """The callable role a record body or its FunctionInfo plays: "fget" /
    "fset" for a property's getter / setter (Python's names for the two
    callables), None for a method."""
    return "fget" if fn.is_property_getter else "fset" if fn.is_property_setter else None


def mark_overload_group(infos: list["FunctionInfo"]) -> None:
    """Stamp `FunctionInfo.overloaded` on every member of a group that binds
    more than one signature under one name."""
    if len(infos) > 1:
        for fi in infos:
            fi.root._overloaded = True


def _ident_part(text: str) -> str:
    return "".join(c if c.isascii() and c.isalnum() else "_" for c in text)


def overload_variant_cpp_name(base_name: str, params: 'Sequence') -> str:
    """The readable C++ name of one variant of an overload set: `base_name`
    plus a suffix spelled from the variant's declared parameters. A variant
    with a `Literal` parameter is named by its literal values
    (`Literal["age"]` -> `__lit_age`, `Literal[1, 2]` -> `__lit_1__2`,
    `Literal[-1]` -> `__lit_neg1`), any other by its parameter types
    (`(x: Dog)` -> `__Dog`, `(xs: list[int32], n: int)` -> `__list_int32__int`),
    each read without its own top-level access (`param_access_core`), so
    `(x: readonly[Dog])` is `__Dog` as under `@readonly`. Not injective
    (`"a-b"` and `"a_b"` both give `__lit_a_b`): a set's names are made
    unique by `name_overload_variants`. Accepts
    `(name, type)` tuples or ParamInfo objects."""
    types = [param_access_core(p[1] if isinstance(p, tuple) else p.type)
             for p in params]
    lit_parts: list[str] = []
    for ptype in types:
        if isinstance(ptype, LiteralType):
            for v in ptype.values:
                s = str(v.value)
                if s.startswith("-"):
                    s = "neg" + s[1:]
                lit_parts.append(_ident_part(s))
    if lit_parts:
        return f"{base_name}__lit_{'__'.join(lit_parts)}"
    type_parts = ["_".join(w for w in _ident_part(str(t)).split("_") if w)
                  for t in types]
    return f"{base_name}__{'__'.join(type_parts) if type_parts else 'noargs'}"


def unique_cpp_name(base: str, taken: 'set[str]') -> str:
    """`base`, suffixed with `_` until it is not in `taken`; the name
    returned is added to `taken`."""
    name = base
    while name in taken:
        name += "_"
    taken.add(name)
    return name


def name_overload_variants(variants: list['FunctionInfo'],
                           reserved: 'frozenset[str]' = frozenset()) -> None:
    """Give each variant of one overload set its own C++ name, so a call
    names the variant sema resolved instead of leaving C++ overload
    resolution to re-decide it. Readable where the readable names are
    distinct and not `reserved` (the module's other function names);
    the rest take their declaration index."""
    if len(variants) < 2:
        return
    bases = [overload_variant_cpp_name(fi.name, fi.params) for fi in variants]
    taken = set(reserved) | {b for b in bases
                             if bases.count(b) == 1 and b not in reserved}
    for idx, (fi, base) in enumerate(zip(variants, bases)):
        name = base
        if bases.count(base) > 1 or base in reserved:
            name = unique_cpp_name(f"{base}__v{idx}", taken)
        fi.root._variant_cpp_name = name


def variant_cpp_name_of(candidates: 'list[FunctionInfo] | None',
                        decl: 'TpyFunction') -> 'str | None':
    """The C++ name `name_overload_variants` gave the variant registered from
    `decl` (a `@dispatch` body or a `typing.overload` stub), or None when it
    is emitted under its source name."""
    for fi in candidates or ():
        if fi.root.variant_decl is decl:
            return fi.variant_cpp_name
    return None


class ElementEffect(Enum):
    """What a container method binding does with an argument naming its
    receiver's element, key or value (`args=` "stored" / "compared")."""
    # The arguments are values the container holds from then on: each is
    # a store into its cells (an inserting key widens the key).
    INSERT = "stored"
    # The arguments are only compared with what the container holds (a
    # lookup key): each must fit.
    LOOKUP = "compared"


class FunctionLinkage(Enum):
    """Linkage mode for functions."""
    DEFAULT = "default"
    NATIVE = "native"        # C++ import (stub, no body)
    NATIVE_C = "native_c"    # C import (stub, no body)
    EXPORT_C = "export_c"    # C export (has body)


@dataclass
class ParamInfo:
    """Function parameter with optional constraints.

    Tuple-compatible: unpacks as (name, type) for backward compat with
    existing ``for pname, ptype in func.params`` patterns.
    """
    name: str
    type: TpyType
    requires_mutable_lvalue: bool = False
    default_expr: 'Any | None' = None  # TpyExpr from parser; None = required param
    keyword_only: bool = False  # True for params after * separator
    is_variadic: bool = False  # True for *args param (type Span[T], or Span[readonly[T]] for readonly *args)
    positional_only: bool = False  # True for params before a '/' separator
    is_kwargs: bool = False  # True for the **kwargs param (type Unpack[TypedDict])
    # On a `typing.overload` copy: the argument type a call omitting this
    # parameter is ranked with -- the implementation's default typed as the
    # same expression written there, which the copy's type admits
    # (`TypeRegistrar._resolve_copy_default`). None ranks no argument there.
    omitted_arg: 'TpyType | None' = None

    @property
    def has_default(self) -> bool:
        return self.default_expr is not None

    def __iter__(self):
        yield self.name
        yield self.type


def is_binding_record(record: 'RecordInfo') -> bool:
    """A non-builtin `@native` class: a binding whose stub, not its C++
    type, says what its methods are."""
    return record.is_native and not record.builtin_type_key


def protocol_param_infos(params: 'list[tuple[str, TpyType]]',
                         param_defaults: 'list | None',
                         num_posonly: int = 0,
                         keyword_only_start: 'int | None' = None,
                         ) -> list[ParamInfo]:
    """A protocol method's parameters as `ParamInfo`, its `/` and `*`
    markers and defaults as declared (`MethodSignature` keeps them as
    parallel lists)."""
    defaults = param_defaults or ()
    return [ParamInfo(n, t, default_expr=defaults[i] if i < len(defaults) else None,
                      positional_only=i < num_posonly,
                      keyword_only=(keyword_only_start is not None
                                    and i >= keyword_only_start))
            for i, (n, t) in enumerate(params)]


@dataclass(frozen=True, eq=False)
class CallArgWrites:
    """What one committed call may write through each callee slot, decided
    once where the call is committed (`call_arg_writes`) so that its call
    edges and the argument contract (`call_param_written`) cannot
    disagree; `record_answers` says when it, rather than the callee's
    mutation facts, answers (`slot_written`).

    `by_signature` / `declared`: the signature is the callee's whole
    contract (a binding, a builtin sema handles itself, a bodyless
    `@readonly` / `@pure` declaration). `lent` / `itself`: slots whose
    parameter type, at the call's instantiation, writes the storage a lent
    argument reaches / the argument itself. `sealed`: slots whose parameter
    type no callee can write through -- at a protocol type, only a
    binding's, which no body answers. `twin_members`: per structural-
    protocol slot not spelled `readonly[...]`, the argument's own members
    a call through the protocol may run and that may write it, None when
    one does not resolve."""
    by_signature: bool = False
    declared: bool = False
    lent: frozenset[int] = frozenset()
    itself: frozenset[int] = frozenset()
    sealed: frozenset[int] = frozenset()
    twin_members: 'Mapping[int, tuple[FunctionInfo, ...] | None]' = field(
        default_factory=dict)


@dataclass
class MutationCallEdge:
    """Records parameter flow through a function call (for mutation propagation)."""
    callee_fi: 'FunctionInfo'
    param_map: dict[int, int]  # callee_param_idx -> caller_param_idx; caller -1 = self passed as arg
    # The caller param a receiver rooted at `self` is (`self.m()`,
    # `self.f.m()`, `super().m()`): -1 for a method's own receiver (folded
    # into self_mutated), the param's index where `self` is an ordinary param
    # (a generator expression's capture); None when the receiver is not
    # rooted at `self`.
    receiver_idx: int | None = None
    # Callee params bound through a call that LENDS the caller's storage (a
    # combinator, a borrow-returning call): only the callee's element
    # mutation of such a param reaches the caller's storage.
    lent: frozenset[int] = frozenset()
    # What the call writes through each callee slot, decided once at the
    # committed call (`CallArgWrites`); None for an edge no argument call
    # stands behind (a receiver credit), whose param slots are written.
    writes: 'CallArgWrites | None' = None
    # Callee slots (-1: the receiver) whose caller param is reached through
    # an ELEMENT step -- the argument is a loop binding over the param, or
    # borrows one -- so what the callee writes through the slot is a write
    # of the param's elements.
    elem_step: frozenset[int] = frozenset()
    # Callee slot (-1: the receiver) -> the loop / comprehension binding
    # sites the argument climbs through (`SemanticContext.write_reach`):
    # each is written when the callee writes through the slot. Parallel to
    # `param_map`, whose readers know nothing of bindings.
    bindings: dict[int, tuple[object, ...]] = field(default_factory=dict)
    # Callee protocol slots the argument fills with a caller parameter
    # whose own protocol statically conforms to the slot's: a write only
    # through the slot's protocol stays one through the caller's.
    forward_slots: frozenset[int] = frozenset()
    # The receiver is a caller parameter of a structural protocol type, or
    # a whole alias of one, and the callee one of that protocol's members:
    # the write is through the protocol only.
    protocol_receiver: bool = False


@dataclass(frozen=True)
class CallBinding:
    """How a per-call view of a callee (`FunctionInfo.call_binding`) binds
    its root's declaration: the view's parameters are the root's,
    substituted by `subst()` and then refined (`refine`). Written where
    the view is built (`bind_view`), never re-derived by a reader.

    `owner`: the record declaring the root, at this receiver / class /
    constructed type, as written (`readonly[U]`, `Own[X]` kept); None for
    a free function. `class_args` binds the declaring record's type
    parameters (a method type parameter the class shadows included),
    `fn_args` the root's own ones, keyed by the ROOT's names. `refined`:
    per-parameter types applied after the substitution, by parameter index
    -- an element-fed position received `Own[X]` (`fed_callable_params`,
    `own_fed_iterable_params`)."""
    owner: 'TpyType | None'
    class_args: Mapping[str, 'TpyType | int']
    fn_args: Mapping[str, 'TpyType | int']
    refined: tuple[tuple[int, 'TpyType'], ...] = ()

    def subst(self) -> dict[str, 'TpyType | int']:
        """The substitution of the root's type parameters."""
        return {**self.class_args, **self.fn_args}

    def refine(self, i: int, t: 'TpyType') -> 'TpyType':
        """Parameter `i`'s substituted type `t` as the call takes it."""
        for j, r in self.refined:
            if j == i:
                return r
        return t

    def with_refined(self, refined: Iterable[tuple[int, 'TpyType']]
                     ) -> 'CallBinding':
        """This binding with further refinements (later ones win)."""
        merged = dict(self.refined)
        merged.update(refined)
        return dc_replace(self, refined=tuple(sorted(merged.items())))

    def settled(self, settle: Callable[['TpyType'], 'TpyType']) -> 'CallBinding':
        """Every type argument and refinement passed through `settle` (a
        pending view's resolution)."""
        def each(m: Mapping[str, 'TpyType | int']) -> dict[str, 'TpyType | int']:
            return {k: settle(v) if isinstance(v, TpyType) else v
                    for k, v in m.items()}
        return dc_replace(self, owner=(settle(self.owner)
                                       if self.owner is not None else None),
                          class_args=each(self.class_args),
                          fn_args=each(self.fn_args),
                          refined=tuple((i, settle(t)) for i, t in self.refined))


def bind_view(view: 'FunctionInfo', root: 'FunctionInfo',
              owner: 'TpyType | None',
              class_args: Mapping[str, 'TpyType | int'],
              fn_args: Mapping[str, 'TpyType | int'],
              refined: tuple[tuple[int, 'TpyType'], ...] = ()) -> 'FunctionInfo':
    """Stamp `view`, a per-call view of `root` its builder just made, with
    the binding it was built by (`CallBinding`); returns `view`. The one
    writer of `call_binding`: every view builder calls it before the view
    escapes."""
    assert view.root is root, (
        f"Internal error: view of '{view.name}' bound to a foreign root")
    view.call_binding = CallBinding(owner, dict(class_args), dict(fn_args),
                                    refined)
    return view


def bind_like(view: 'FunctionInfo', source: 'FunctionInfo') -> 'FunctionInfo':
    """`bind_view` for `view`, a copy of view `source` at its parameters:
    `source`'s binding of their one root; returns `view`."""
    b = source.call_binding
    if b is None:
        return view
    return bind_view(view, source.root, b.owner, b.class_args, b.fn_args,
                     b.refined)


_NO_CONSTRUCTION_VALUE = object()


def _root_fact(name: str, construction: Any = _NO_CONSTRUCTION_VALUE
               ) -> property:
    """A FunctionInfo fact stored on the root's `_<name>` slot. A view
    (`canonical_fi` set) is a call site's copy of its root's signature
    and holds no facts of its own, so writing a mutation fact through it
    is a bug.

    A binding field (`linkage`, `native_name`, `native_function`, which
    pass `construction`) says how a call binds C++; the dataclass init
    sets it on a view too, where it is ignored, and it is never assigned
    through one. A construction binds its `__init__`'s C++ only where it
    binds the class's (`binds_init_cpp`); otherwise it reads
    `construction`."""
    slot = "_" + name
    binding_field = construction is not _NO_CONSTRUCTION_VALUE

    def get(self: 'FunctionInfo') -> Any:
        if binding_field and not self.binds_init_cpp:
            return construction
        return getattr(self.root, slot)

    def put(self: 'FunctionInfo', value: Any) -> None:
        assert self.canonical_fi is None, (
            f"Internal error: fact '{name}' written through a view of "
            f"'{self.name}'")
        setattr(self, slot, value)

    return property(get, put)


@dataclass
class FunctionInfo:
    """Information about a function.

    For generic functions like def first[T](items: list[T]) -> T:
    - type_params stores the type parameter names (e.g., ["T"])
    - type_param_bounds stores bounds for each type param (e.g., {"T": Comparable})

    For builtin methods:
    - cpp_template stores the C++ code template (e.g., "{self}.push_back({0})")

    For builtin global functions (len, chr, etc.):
    - is_builtin_function = True
    - special_handling = True if sema/codegen handle it specially (skip overload matching)
    """
    name: str
    params: list[ParamInfo]
    # Always carries a resolved TpyType at runtime.  The `Optional`
    # annotation is a type-checker concession for the parse -> sema
    # window where `TpyFunction.return_type` briefly holds `None`
    # (parser's "no annotation" sentinel).  All FunctionInfo
    # construction sites feed an already-resolved TpyType, so readers
    # may treat `return_type` as non-None.
    return_type: Optional[TpyType]
    is_noalloc: bool = False
    # The receiver (and, for a whole-callable cause, every parameter) is
    # readonly BY DECLARATION: set at registration / method expansion only,
    # never by inference, so it answers the same whatever the analysis order.
    declared_readonly: bool = False
    # Why the method is readonly by declaration (`ReadonlyCause`); empty for
    # a mutable one and for a FunctionInfo sema builds itself.
    readonly_causes: frozenset[ReadonlyCause] = frozenset()
    # The declared readonly is the receiver's alone: the const clone of an
    # `@auto_readonly` pair, or `self: readonly[Self]`, whose parameters
    # keep their own access. False: a declared readonly is the whole
    # callable's (every non-value parameter readonly too).
    auto_readonly_params_resolved: bool = False
    # `_hidden_from_operators=True` on a builtin's stub: the operator does not resolve to
    # this method, on the builtin or on a class deriving from it; an explicit
    # call and the operation's record do (`OperatorResolver.binop_steps`).
    hidden_from_operators: bool = False
    is_pure: bool = False
    # `transient=True` on the binding: the stub's C++ reads or writes only
    # its arguments, keeps only those `args=` calls "stored", and runs only
    # the Python code its signature shows (docs/NATIVE_INTEROP.md "Declaring
    # a transient binding"). @pure implies the promise without setting this
    # flag, so a reader of the promise checks both.
    is_transient: bool = False
    # Retention only: the callee keeps no argument past the call and its
    # result keeps none (`print`, whose FunctionInfo sema builds). Unlike
    # `is_transient` it says nothing about what code the call runs.
    keeps_no_argument: bool = False
    # `checks_signals=True` on the binding: the stub's C++ is a Ctrl-C
    # check point (it may raise KeyboardInterrupt), so a cleanup body
    # calling it is not inert (`may_interrupt`).
    checks_signals: bool = False
    is_consuming: bool = False
    is_method: bool = False
    is_staticmethod: bool = False
    # A @classmethod is also is_staticmethod; this distinguishes it (diagnostics
    # and the inherited-receiver check, which `cls`'s static binding requires).
    is_classmethod: bool = False
    is_async: bool = False  # `async def` -- factory returns a coroutine struct
    # async def only: the raw declared return (`C`, `Own[C]`, `T`, ...)
    # BEFORE the Cancellable[T] wrap. `return_type` carries the wrapped,
    # Own-normalized call-site type, which cannot distinguish a borrow
    # contract (`-> C`) from an ownership one (`-> Own[C]`); what an
    # `await` hands back (value_category.async_result_aliases) reads this
    # field.
    async_inner_return: Optional[TpyType] = None
    is_property_getter: bool = False
    is_property_setter: bool = False
    property_name: Optional[str] = None  # for setter: which property it belongs to
    # How a call binds C++ (`linkage`, `native_name`, `native_function`).
    _linkage: FunctionLinkage = FunctionLinkage.DEFAULT
    decorated_linkage: 'FunctionLinkage | None' = None
    _native_name: Optional[str] = None
    # @native("func", function=True) -> generates func(self, args)
    _native_function: bool = False
    # @native(args={"self": "writes"}): the method replaces elements in place and
    # moves none, so it invalidates no iterator or reference into the
    # receiver's structure. False on a mutating method: it may move or free
    # every element.
    native_mutates: bool = False
    # @native(args={...: "stored" | "compared"}): what the method does with
    # an argument naming its receiver's element, key or value -- holds it
    # from then on, or only compares it (`tpyc/sema/list_elem.py`). None:
    # neither is declared.
    native_element_effect: Optional[ElementEffect] = None
    # @native / @cpp_template(element_access=...) on a subscript dunder
    # variant: it performs the container's own operation on the slot the key
    # names and nothing else (docs/NATIVE_INTEROP.md). True: plain element
    # access; a string: also the name of the @cpp_template twin method that
    # does it without the bounds check, for an index proven in range. None:
    # the variant is an ordinary call.
    element_access: bool | str | None = None
    # The @cpp_template twin `element_access=<twin>` names, resolved once
    # at registration (`_validate_element_access`); on a winner sema
    # stamped at a subscript, substituted at the receiver with its
    # placeholders resolved, as the winner's own binding is.
    unchecked_twin: 'Optional[FunctionInfo]' = None
    # @native(cpp_return_type=T): C++ side returns a wider/different type
    # than the declared TPy return. Codegen wraps the call in
    # static_cast<DECLARED_TPY_RETURN>(...) so -Wsign-conversion /
    # -Wconversion don't fire at the use site. Carries the user-supplied
    # type-name string; today consumed only as a marker.
    native_cpp_return_type: Optional[str] = None
    type_params: list[str] = field(default_factory=list)
    # Protocol bound (capability) OR a class / type-param subtype bound (`U: Animal`, `U: T`).
    type_param_bounds: dict[str, 'TpyType'] = field(default_factory=dict)
    type_param_defaults: dict[str, str] = field(default_factory=dict)  # e.g. {"T": "tpy.extern.DefaultInt"}
    cpp_template: Optional[str] = None  # For builtins: "{self}.push_back({0})"
    value_ptr_coercion: bool = False  # @value_ptr_coercion: Ptr[T] params accept T values
    is_builtin_function: bool = False  # True for global builtins (len, chr, etc.)
    is_constructor: bool = False  # True for synthetic record-constructor FunctionInfo
    # (return_type is the record itself, the call is an rvalue; distinguishes
    # from a regular function declared to return that type which would emit T&).
    # A construction of an `@native` record: the call binds that C++ class.
    constructs_native: bool = False
    # Only a unique ordinary source declaration; overloads/redefinitions stay absent.
    declaration: TpyFunction | None = field(default=None, repr=False, compare=False)
    # The source body whose analysis facts (mutated params, return borrows,
    # the receiver write fact, ...) this FunctionInfo carries -- set for every
    # registered def, each `@dispatch` variant and each clone of a method
    # pair alike. Found back through `body_function_info` /
    # `body_method_info`, never by name.
    body: TpyFunction | None = field(default=None, repr=False, compare=False)
    special_handling: bool = False  # True if sema/codegen handle specially
    error_return_type: Optional[str] = None  # @error_return(E) exception type name
    builtin_decorator_key: Optional[str] = None  # e.g. "tpy.readonly" -- links .py function to decorator semantics
    qualified_name: str = ""  # Full dotted path, e.g. "builtins.print", "tpy.copy", "__main__.foo"
    # For methods: qname of the enclosing record, e.g. "builtins.float".
    # Populated by record-method registration (sema/registration.py) and
    # preserved across dataclass_replace. NOT uniformly set on ad-hoc
    # FunctionInfo constructions in sema/calls.py and sema/methods.py
    # (virtual calls, partial application, callable fields, protocol method
    # bindings, etc.). Readers using this for qname-based dispatch should
    # tolerate None (treat as "unknown / no qname-based match").
    owning_type_qname: str | None = None
    # The mutation facts below (the `_`-prefixed slots up to `_call_edges`)
    # are read through `root` by the public properties after the fields: a
    # view's slots are never read, so a fact a body or Phase 2 settles later
    # reaches every call site's copy of the callee.
    # Param indices proven mutated; None = unknown (conservative).
    _mutated_params: Optional[frozenset[int]] = field(default=None, compare=False)
    # Param indices whose address escapes into a mutable Ptr[T] field via
    # `self.FIELD = PARAM`. Used to suppress the `const T&` perf-default param
    # emission that would otherwise trigger `const T* -> T*` in the member
    # initializer list. Populated during body analysis; never propagated
    # transitively (escape is a per-body structural fact).
    addr_escapes_params: frozenset[int] = frozenset()
    # Param indices whose address the body stores into a `Ptr[readonly[T]]`
    # field: the callee keeps the argument past the call (retention), while
    # its `const T&` signature stands.
    readonly_addr_escapes_params: frozenset[int] = frozenset()
    # The indices of either set above whose address the body also stores
    # into a field of an object other than `self`.
    foreign_addr_escapes_params: frozenset[int] = frozenset()
    _structural_mutated_params: Optional[frozenset[int]] = field(default=None, compare=False)
    # Like mutated_params, but only structural mutations (append/insert/clear/del/etc.) that
    # invalidate element references. Excludes element-ref taking (a=items[0]) and field writes.
    # None = not yet analyzed; frozenset() = no structural mutation.
    _elem_mutated_params: Optional[frozenset[int]] = field(default=None, compare=False)
    # Like mutated_params, but only mutations THROUGH what the param lends --
    # a loop variable over it, an element or field borrow off it -- not of the
    # param itself (an advance of an iterator, an append). An argument bound
    # through a call that lends its result (`g(zip(xs, ys))`) carries only
    # this: advancing the combinator mutates nothing the caller passed.
    # Subset of mutated_params. None = not yet analyzed.
    _protocol_only_mutated_params: frozenset[int] = field(default=frozenset(), compare=False)
    # The part of mutated_params written ONLY through the parameter's
    # structural protocol (its iteration, a non-`@readonly` member call,
    # forwarding to such a parameter): a call writes the argument only where
    # the argument's own type implements a member that writes
    # (`CallArgWrites.twin_members`). Every other write is direct.
    _return_borrows_from: Optional[frozenset[int]] = field(default=None, compare=False)
    # Param indices whose storage the return value borrows from (8b).
    # -1 = self (methods only); 0, 1, ... = regular params.
    # None = not yet analyzed; frozenset() = no borrow (value/local return).
    # Whether the return value is SELF's own storage -- `return_borrows_from`
    # holding -1 minus what is reached through a `Ptr` / borrowing view the
    # receiver only holds, which a const receiver still lends writable.
    return_lends_self_storage: bool = False
    # `return_borrows_from` was DECLARED (`result=` "borrow" / "element") rather than
    # inferred: the result is one of those arguments or an element of one,
    # so its access is theirs at each call (`@readonly` on the stub says only
    # that the call itself mutates nothing), and a mutable result is a
    # mutable use of them (`CallAnalyzer._mark_borrow_result_operands_written`).
    borrow_declared: bool = False
    # The part of a DECLARED return_borrows_from the result is an ELEMENT of
    # (`result=` "element" on `@native` / `@cpp_template`): handed out by iterating the
    # argument, so only a container argument lends it.
    element_borrows_from: frozenset[int] = frozenset()
    # Declared `result=` "adopts": the result may take over a FRESH argument at
    # one of these parameters (an rvalue overload of the binding moves it in),
    # and the call then keeps nothing of its storage; a named one is lent as
    # declared. On a method only the receiver (-1).
    adopted_params: frozenset[int] = frozenset()
    held_whole_params: frozenset[int] = frozenset()
    # The part of return_borrows_from the result holds only as a reference to
    # the whole object: it neither iterates that storage nor hands out a
    # reference into it, so growing it leaves the result valid (a genexpr's
    # captures, read afresh at each pull).
    # Phase 1 local facts (set during sema, consumed by Phase 2 propagation)
    _direct_mutated_params: Optional[frozenset[int]] = field(default=None, compare=False)
    _direct_structural_mutated_params: Optional[frozenset[int]] = field(default=None, compare=False)
    _direct_elem_mutated_params: Optional[frozenset[int]] = field(default=None, compare=False)
    _direct_protocol_only_mutated_params: frozenset[int] = field(default=frozenset(), compare=False)
    _call_edges: Optional[list['MutationCallEdge']] = field(default=None, compare=False)
    # Method type-params whose `U: T` bound was used representationally in the
    # body (e.g. `Ptr[U] -> Ptr[T]` coercion). Codegen reads this at call sites
    # to decide adapter materialization for structural conformers.
    representational_type_params: frozenset[str] = frozenset()
    # Owning-slot copies in this body whose payload still names a type param,
    # and the generic callees this body instantiates with such a payload. An
    # instantiation discharges the first and composes through the second
    # (sema/own_copy.py).
    own_copy_obligations: tuple = ()
    own_copy_forwards: tuple = ()
    # This body's generic `T | None` results and locals, each refused per
    # instantiation where its trait form is not the twin's, by its
    # identity (`own_copy.OptTraitSlot.key`): the THIR validator finds
    # every trait-form slot the lowering builds in this set.
    opt_trait_slots: frozenset[OptTraitKey] = frozenset()
    # Self-mutation inference (Phase 1 + Phase 2, methods only)
    # None = not yet analyzed; True/False = Phase 1 direct fact; finalized by Phase 2.
    direct_self_mutated: Optional[bool] = None
    # The C++ member is emitted const: declared readonly (or a `ValueType`'s
    # member), never inferred from the body. An emission fact -- acceptance
    # never reads it. Read through `root` (`emits_const`).
    _emits_const: bool = field(default=False, compare=False)
    # A call leaves the receiver unwritten: declared readonly, or its body
    # writes nothing of self (`infer_method_const`). The write record's
    # answer, which sema's effect readers take; `_emits_const` is the C++
    # spelling. Read through `root` (`receiver_unwritten`).
    _receiver_unwritten: bool = field(default=False, compare=False)
    # A call needs a mutable receiver even when Phase 2 proves the body
    # writes nothing of self (a `@readonly(False)` opt-out, a `@dynamic`
    # protocol override); set before Phase 2.
    const_withheld: bool = False
    # Parameters the method's @dynamic protocol slot declares writable: a
    # call of the member dispatches through the slot, so it may write them
    # whatever this body does. Set before body analysis, which joins them
    # into the method's direct write facts.
    slot_written_params: frozenset[int] = frozenset()
    self_mutated: bool = True  # conservative default until Phase 2 resolves
    # Back-pointer to the canonical registry FunctionInfo. Set on a VIEW --
    # a call site's copy of the signature (type-param substitution,
    # cpp_template fill-in, a synthetic constructor) with the root's
    # parameter positions -- so its mutation facts are the root's (which
    # evolve through Phase 1 + Phase 2), never a stale snapshot.
    # compare/repr=False to keep dataclass equality and reprs unaffected.
    canonical_fi: Optional['FunctionInfo'] = field(default=None, compare=False, repr=False)
    # On a view: how its parameters bind the root's declaration
    # (`CallBinding`), stamped by its builder (`bind_view`). None on a root,
    # on a view whose parameters are the root's own, and on a FunctionInfo
    # sema synthesizes with no declaration behind it.
    call_binding: Optional[CallBinding] = field(default=None, compare=False, repr=False)
    # The receiver write fact skips the mutable clone of an @auto_readonly
    # pair (`receiver_follows_body`): the const sibling is the readonly half.
    is_auto_readonly_mutable_clone: bool = False
    # The components of the declared result whose access follows the
    # receiver (`auto_readonly_components`; RESULT_ROOT for the whole result):
    # stamped on both clones of an `@auto_readonly` pair from its markers.
    # Read through `root`.
    following_components: frozenset = frozenset()
    # One of SEVERAL callable signatures bound under one name (a @dispatch /
    # @overload group, a method's auto_readonly pair), set where the group
    # is formed. A `str` literal argument then has to be pinned to its view
    # slot, or the `const char[N]` conversions bind a competing overload --
    # a fact every call spelling reads here rather than re-finding the group
    # by name. Stored on the RAW fi and read through `root` (the `overloaded`
    # property), so a substituted / rebuilt fi cannot lose it.
    _overloaded: bool = field(default=False, compare=False)
    # TPy writes this callee's C++ declaration with its default arguments
    # (`emits_cpp_defaults` of the declaring def, set at registration). False
    # for a bodyless binding and an `extern "C"` export: every call fills
    # its omitted arguments (`materializes_defaults`). Stored on the RAW fi,
    # read through `root`.
    _emits_cpp_defaults: bool = field(default=True, compare=False)
    # Parameters of a synthesized root whose type here is not what a
    # declaration writes: a field constructor's, which are the fields, and a
    # protocol requirement's, known here only at the protocol's type
    # arguments. Read through `root` (`lends_optional`).
    _undeclared_params: frozenset[str] = field(default=frozenset(),
                                               compare=False)
    # The C++ name of this variant of an overload set with several emitted
    # variants -- a free set's, or a record's method / operator dunder set's
    # (`name_overload_variants`); None = emitted under its source name.
    # Every definition, declaration, re-export, call and function reference
    # spells it, so C++ never re-resolves sema's pick. Stored on the RAW fi,
    # read through `root` (`variant_cpp_name`).
    _variant_cpp_name: str | None = field(default=None, compare=False)
    # The frame name of the mutable member of a receiver pair -- a mutable
    # and a readonly method sharing one C++ name (an `@auto_readonly` clone
    # pair, an explicit `@readonly` twin): its frame captures `C&` where the
    # twin's captures `const C&`, so a resumable one needs a struct of its
    # own. Named with the variants, clear of every member name
    # (`name_record_method_variants`); None = the C++ name. Read through
    # `root`.
    _twin_frame_cpp_name: str | None = field(default=None, compare=False)
    # The frame names of every member of this method's clone family
    # (`frame_cpp_name` of each); () = only its own. Read through `root`.
    _family_frame_names: tuple[str, ...] = field(default=(), compare=False)
    # The `cpp_template` is not a binding's text but the compiler's
    # spelling of a user operator dunder: the C++ operator a single
    # definition is reached by (`({self}) + ({0})`), or the member call of
    # a named variant of a set (`({self}).__add____int({0})`). Set at
    # registration; read through `root`.
    _compiler_spelling: bool = field(default=False, compare=False)
    # The def a variant of an overload set was registered from (the
    # `@dispatch` body or the `typing.overload` stub; a method's own def):
    # how an emitter holding the def finds its FunctionInfo
    # (`variant_cpp_name_of`).
    variant_decl: TpyFunction | None = field(default=None, repr=False, compare=False)
    # Synthesized for a call through a callable VALUE (an Fn/Callable-typed
    # param, local or field): that value's type. The signature is the
    # callable type's, read as a body-less declaration's: its return as a
    # def's (`contract_return`), and the borrow a result may be as a
    # stub's, of its operands; an `Fn` value is reached by reference, so it
    # is an operand too. No body stands behind it, so no body fact
    # (mutation, recorded borrow sources) does either.
    callable_type: 'CallableType | None' = field(default=None, compare=False)
    kwarg_name: Optional[str] = None  # name of **kwargs param (TypedDict type)
    # Defining module name. Set when this FunctionInfo is registered
    # during the current module's signature finalization sub-phase,
    # so cross-module mutation propagation can tell apart "I own
    # this fi" from "I'm looking at a peer's signature". None on
    # opaque FIs (builtin / native / @builtin_function stubs and
    # ad-hoc FunctionInfos minted in sema for virtual calls / partial
    # application) -- readers must tolerate None as "unknown owner".
    originating_module: str | None = None
    # The module whose declaration a FunctionInfo sema builds for a
    # signature with no def behind it (a protocol method's) stands for, so
    # a diagnostic can tell a library declaration from the user's;
    # `originating_module` stays None for it.
    declaring_module: str | None = field(default=None, compare=False)
    # Send/Sync frame facts (docs/SEND_SYNC_DESIGN.md OQ3). frame_type is the
    # memoized own-slot classification, computed lazily by sema/frame_traits.py
    # from the raw materials below (lazy because awaited sub-frames may
    # belong to functions whose bodies are analyzed later).
    # - frame_locals: hoisted locals (mirror of the AST generator_locals)
    # - frame_loop_var_names: locals that codegen may lower to raw-pointer
    #   slots -- classified conservatively as non-Send
    # - frame_subframes: FunctionInfos of awaited/delegated coroutines;
    #   a None entry is an unclassifiable await (forces non-Send)
    # - frame_captures: (name, type, by_ref) capture list for nested defs
    # - frame_receiver_type: the receiver a consuming method's frame owns
    #   (moved in, by value); None when the frame borrows it
    frame_type: Optional['FrameType'] = None
    frame_locals: Optional[list[tuple[str, 'TpyType']]] = None
    frame_loop_var_names: frozenset = frozenset()
    frame_subframes: Optional[list] = None
    frame_captures: Optional[list[tuple[str, 'TpyType', bool]]] = None
    frame_receiver_type: Optional['TpyType'] = None
    # Decorator overrides for the frame answer: True from @unsafe_send /
    # @unsafe_sync, False from @nosend/@nosync, None = structural
    send_override: bool | None = None
    sync_override: bool | None = None
    # Close materials, stamped with the Send/Sync ones (generator / async
    # only): the body has a `finally` or `with` around a suspension point,
    # and the loop sources it holds across one.
    frame_cleanup_at_suspension: bool = False
    frame_loop_source_types: tuple['TpyType', ...] = ()

    @fact(Seal.EXPANDED, Kind.EXPANDED, forward_to_root=True)
    def returns_self_borrow(self) -> bool:  # type: ignore[empty-body]
        """`__enter__` only: can what this returns root at `self`? False
        means it lends storage that is NOT the receiver's, so a `with`
        target aliasing it does not force the manager to stay alive.
        Decided over the expanded body when its component closes; a
        bodyless `__enter__` publishes True."""

    @property
    def is_generator(self) -> bool:
        """A call builds a generator frame (an iterator borrowing the
        receiver and arguments). A callee with no TPy body (a synthesized
        member, a binding) or a type's initializer is none; any other answers
        from its def (`TpyFunction.body_yields`, published at the `expanded`
        seal, which every copy of this FunctionInfo shares) -- when its
        declared return admits a generator at all, which the seal checks
        through the same predicate. Only an `__iter__` method or a nested
        def may declare an `Iterator` without yielding; any other such def
        is one, so the declaration answers before the seal too."""
        root = self.root
        if not (self.runs_user_body
                and admits_generator_return(root.return_type)):
            return False
        if iterator_return_needs_no_yield(root.body, root.is_method):
            return root.body.is_generator
        return True

    @property
    def runs_user_body(self) -> bool:
        """The callee is a user function: a TPy body stands behind it, and
        it is neither a binding nor a type's initializer. A declaration
        fact, final at registration; what the body decides
        (`is_generator`) is asked of this kind only."""
        root = self.root
        decl = root.body
        return not (decl is None or not has_body(decl) or root.initializes_type
                    or is_binding(root))

    @fact(Seal.BODIES, Kind.BODY, forward_to_root=True)
    def may_interrupt(self) -> bool:  # type: ignore[empty-body]
        """Running the function's body may reach a Ctrl-C check point: false
        only for an inert body. Published for analyzed bodies only; a
        function with no body is answered from its declaration
        (`FunctionInfo.may_interrupt_answer`, the one accessor)."""

    @fact(Seal.BODIES, Kind.FIXPOINT, forward_to_root=True)
    def frame_close_runs_user_code(self) -> bool:  # type: ignore[empty-body]
        """Destroying a started frame of this generator / coroutine may run
        user code: the least fixed point over the import component's
        resumable bodies; true for a function whose body is never analyzed."""

    @property
    def initializes_type(self) -> bool:
        """The callee is a type: sema's synthetic record constructor, or a
        type's `__init__` overload."""
        return self.is_constructor or (self.is_method and self.name == "__init__")

    @property
    def is_callable_value(self) -> bool:
        """A call through a callable value (`callable_type`)."""
        return self.callable_type is not None

    def returns_open(self) -> bool:
        """THE question whether a call's return is DECLARED an open type
        parameter, substituted since or not, whoever the callee: a callable
        value's slot (`CallableType.returns_open`), else the declaration's
        (`is_open_type_param_return` of its `root`)."""
        if self.callable_type is not None:
            return self.callable_type.returns_open()
        return is_open_type_param_return(self.root.return_type)

    @property
    def root(self) -> 'FunctionInfo':
        return self.canonical_fi or self

    @property
    def is_module_scope_def(self) -> bool:
        """Whether the function is a `def` at module scope (registered as
        `<module>.<name>`), not a method or a nested def."""
        root = self.root
        return (root.originating_module is not None
                and root.qualified_name
                == f"{root.originating_module}.{root.name}")

    @property
    def binds_init_cpp(self) -> bool:
        """Whether a call to this binds the C++ its root declares: anything
        but a construction `R(...)` of a class TPy writes. A construction
        calls the class -- it binds C++ iff `R` is `@native`
        (`constructs_native`), whichever `__init__` it binds: a TPy subclass
        inheriting a native one calls the class TPy writes; its arguments
        still bind as that `__init__` declares (`is_binding`)."""
        return not self.is_constructor or self.constructs_native

    def may_interrupt_answer(self) -> bool:
        """Whether running the function may reach a Ctrl-C check point: the
        one accessor every reader of `may_interrupt` goes through. A body's
        analysis publishes the fact (sema/may_interrupt.py); a function with
        no body to analyze is answered from its declaration -- a def with
        no body (`has_body`) or a bodyless binding by what it declares
        (`checks_signals`), one with no source def at all (a synthesized
        member, a decorator marker, a field constructor) by the
        conservative yes. A source body read before its analysis stamped it
        raises FactNotFinal."""
        root = self.root
        if is_published(root, FunctionInfo.may_interrupt):
            return root.may_interrupt
        if root.body is not None:
            if not has_body(root.body):
                return root.body.checks_signals
            return root.may_interrupt
        if is_bodyless_binding(root):
            return root.checks_signals
        return True

    mutated_params = _root_fact("mutated_params")
    structural_mutated_params = _root_fact("structural_mutated_params")
    elem_mutated_params = _root_fact("elem_mutated_params")
    return_borrows_from = _root_fact("return_borrows_from")
    direct_mutated_params = _root_fact("direct_mutated_params")
    direct_structural_mutated_params = _root_fact("direct_structural_mutated_params")
    direct_elem_mutated_params = _root_fact("direct_elem_mutated_params")
    protocol_only_mutated_params = _root_fact("protocol_only_mutated_params")
    direct_protocol_only_mutated_params = _root_fact(
        "direct_protocol_only_mutated_params")
    call_edges = _root_fact("call_edges")
    linkage = _root_fact("linkage", FunctionLinkage.DEFAULT)
    native_name = _root_fact("native_name", None)
    native_function = _root_fact("native_function", False)
    emits_const = _root_fact("emits_const")
    receiver_unwritten = _root_fact("receiver_unwritten")

    def __post_init__(self) -> None:
        if self.declared_readonly:
            self._emits_const = True
            self._receiver_unwritten = True

    @property
    def callable_return_type(self) -> Optional[TpyType]:
        """What a call through a callable slot hands back: an async def
        returns a fresh frame by value, which a Callable slot adapts into
        the owned handle (`Own[Cancellable[T]]`), where `return_type` is
        the handle a direct call is typed as."""
        if (self.is_async
                and self.return_type is not None
                and not isinstance(self.return_type, OwnType)):
            return OwnType(self.return_type)
        return self.return_type

    @property
    def callable_signature(self) -> CallableType:
        """This function as a callable of its own signature: an `Fn`, whose
        return is the function's own form, not a std::function's held
        result."""
        assert self.callable_return_type is not None
        return make_fn_type(tuple(self.param_type_as_declared(i)
                                  for i in range(len(self.params))),
                            self.callable_return_type)

    def param_type_as_declared(self, i: int) -> TpyType:
        """Parameter `i`'s type as the body binds it (`param_as_declared`):
        under a whole-readonly declaration it reads as its spelled
        `readonly[...]` twin, so `@readonly def f(p: P)` and
        `def f(p: readonly[P])` read alike. A transient view; the stored
        type is unchanged. A callable parameter is never readonly
        (`declared_param`)."""
        return declared_param_view(self.params[i].type, self.declares_whole_readonly)

    @property
    def overloaded(self) -> bool:
        return self.root._overloaded

    @property
    def emits_cpp_defaults(self) -> bool:
        return self.root._emits_cpp_defaults

    @property
    def variant_cpp_name(self) -> str | None:
        return self.root._variant_cpp_name

    @property
    def frame_cpp_name(self) -> str:
        """The name a generator's or coroutine's frame struct and its
        identity (`ConcreteFrameType.frame_func_name`) are spelled from:
        the body's C++ name, a set variant's own (`variant_cpp_name`), the
        mutable member of a receiver pair its own (`_twin_frame_cpp_name`),
        since C++ tells the pair apart by the receiver but the two capture
        it differently."""
        root = self.root
        return (root._twin_frame_cpp_name or root.variant_cpp_name
                or root.name)

    @property
    def receiver_twin_frame_names(self) -> tuple[str, ...]:
        """The frame names of every member of this method's clone family,
        itself included. A site whose struct C++ deduces from the receiver
        it sees -- possibly readonly only after Phase 2 inference -- orders
        against all of them, so the edge does not depend on which member
        sema picked."""
        return self.root._family_frame_names or (self.frame_cpp_name,)

    @property
    def reresolved_by_cpp(self) -> bool:
        """Whether C++ picks among this variant's set again: it is one of an
        overload set (`overloaded`) whose variants share one C++ name -- the
        operator a single user dunder's spelling names, a binding's declared
        name, a native class's constructor -- whoever wrote the body (not
        generic, not a template, whose text TPy picks per variant). A
        TPy-bodied variant of a set has its own name (`variant_cpp_name`)."""
        return (self.overloaded and self.variant_cpp_name is None
                and not self.is_generic()
                and call_spelling(self).kind is not CallSpellingKind.TEMPLATE)

    @property
    def is_decorator_stub(self) -> bool:
        """True for @builtin_decorator stubs (no C++ code needed)."""
        return self.builtin_decorator_key is not None

    @property
    def is_extern_c(self) -> bool:
        return self.linkage == FunctionLinkage.EXPORT_C

    @property
    def is_export(self) -> bool:
        return self.linkage == FunctionLinkage.EXPORT_C

    @property
    def is_native_c(self) -> bool:
        return self.linkage == FunctionLinkage.NATIVE_C

    @property
    def is_native(self) -> bool:
        return self.linkage == FunctionLinkage.NATIVE

    @property
    def extern_name(self) -> Optional[str]:
        """Backward compat alias for native_name."""
        return self.native_name

    @property
    def declares_whole_readonly(self) -> bool:
        """Whether `@readonly` is declared for the whole callable, every
        operand readonly -- not the receiver alone, as `self:
        readonly[Self]` and an `@auto_readonly` clone promise
        (`auto_readonly_params_resolved`), whose parameters keep their own
        `readonly[...]`. `@pure` is whole in both halves of a pair."""
        root = self.root
        return whole_readonly_declared(
            self.declared_readonly or root.declared_readonly,
            root.auto_readonly_params_resolved, self.is_pure or root.is_pure)

    def declared_param(self, i: int) -> 'DeclaredParam':
        """Parameter `i` as the declaration states it (`DeclaredParam`):
        readonly by declaration when the callable is whole-readonly
        (`declares_whole_readonly`) or the parameter is spelled
        `readonly[...]`."""
        return declared_param(self.params[i].type, self.declares_whole_readonly)

    def param_unwritten_by_declaration(self, pname: str) -> bool:
        """Whether a readonly argument may land at parameter `pname` as at
        its spelled `readonly[...]` twin: the parameter is readonly by
        declaration (`declared_param`), or it is a `*args` pack spelled
        `*xs: readonly[T]` (`varargs_is_readonly`). Every argument check
        reads it through `ArgParam.unwritten`."""
        root = self.root
        i = next((i for i, p in enumerate(root.params) if p.name == pname),
                 None)
        if i is None:
            return False
        t = root.params[i].type
        return (declared_param(t, self.declares_whole_readonly).readonly
                or varargs_is_readonly(unwrap_ref_type(t)))

    def lends_optional(self, pname: str) -> bool:
        """Whether parameter `pname` is declared as an Optional that holds a
        class by pointer (`is_lent_optional`)."""
        root = self.root
        return pname not in root._undeclared_params and any(
            p.name == pname and is_lent_optional(p.type) for p in root.params)

    @property
    def declares_readonly_receiver(self) -> bool:
        """Whether the receiver is readonly by declaration (any cause,
        `@pure` included): the inferred C++ const of an undecorated method
        never counts."""
        root = self.root
        return (self.declared_readonly or root.declared_readonly
                or self.is_pure or root.is_pure)

    @property
    def params_readonly_as_declared(self) -> bool:
        """Whether every parameter already is what `@readonly` makes it
        (`param_readonly_as_declared`), read as declared (`declared_param`:
        `Send[readonly[T]]` is spelled readonly): a receiver-only declaration
        then promises what `@readonly` would."""
        return all(d.unwritten
                   for d in map(self.declared_param, range(len(self.params))))

    @property
    def whole_unwritten(self) -> bool:
        """`receiver_unwritten` for the whole callable: every parameter is
        unwritten with the receiver, not the receiver alone."""
        return self.receiver_unwritten and not self.root.auto_readonly_params_resolved

    @property
    def emits_whole_const(self) -> bool:
        """`declares_whole_readonly`'s emitted form: the C++ member is const
        (`emits_const`, declared or inferred) and its parameters are const
        with it, not the receiver alone."""
        return self.emits_const and not self.root.auto_readonly_params_resolved

    def is_generic(self) -> bool:
        """Return True if this is a generic function with type parameters."""
        return bool(self.type_params)

    @property
    def has_variadic(self) -> bool:
        """True if this function has a *args parameter."""
        return any(p.is_variadic for p in self.params)

    @property
    def has_keyword_only(self) -> bool:
        """True if this function has keyword-only parameters."""
        return any(p.keyword_only for p in self.params)

    @property
    def defaults_module(self) -> 'str | None':
        """The module whose declaration writes this callee's C++ default
        arguments: its root's, since a specialization of a generic (a
        generic class's method at its type arguments) has no owner of its
        own and is declared where its root is."""
        return self.root.originating_module

    def renders_default(self, default: 'TpyExpr') -> bool:
        """Whether `default` is a C++ default argument of this callee's
        declaration; a call omitting it otherwise fills it. A default no
        parameter of this signature holds (pruned from an overload copy) is
        rendered by none."""
        idx = next((i for i, p in enumerate(self.params)
                    if p.default_expr is default), None)
        return idx is not None and default_emittable_at(
            [(p.type, p.default_expr) for p in self.params], idx,
            self.is_method, self.emits_cpp_defaults,
            module=self.defaults_module, frame=self.builds_frame)

    @property
    def builds_frame(self) -> bool:
        """Whether a call builds a generator or coroutine frame, which keeps
        its arguments past the caller's statement."""
        return self.is_async or self.is_generator

    @property
    def materializes_defaults(self) -> bool:
        """True if a default here has no C++ default-argument spelling, so
        every call must fill its omitted arguments explicitly. Reads the same
        rule codegen's `default_emittable` does, so the two cannot disagree
        about which slots the caller owes.
        """
        return any_default_suppressed(
            ((p.type, p.default_expr) for p in self.params),
            self.is_method, self.emits_cpp_defaults,
            module=self.defaults_module, frame=self.builds_frame,
            per_call=not signature_only(self))

    @property
    def min_args(self) -> int:
        """Minimum number of required positional arguments (excludes keyword-only, variadic, **kwargs)."""
        return sum(1 for p in self.params
                   if not p.has_default and not p.keyword_only and not p.is_variadic
                   and not p.is_kwargs)

    @property
    def max_args(self) -> int:
        """Maximum number of total arguments (all params). Unlimited if variadic.

        Includes **kwargs param since call-site packing fills it as a positional arg.
        """
        if self.has_variadic:
            return 2**31
        return len(self.params)


def _body_info(func: 'TpyFunction', candidates: 'list[FunctionInfo] | None'
               ) -> 'FunctionInfo | None':
    if func.is_nested_def or not candidates:
        # A nested def is bound in its enclosing body's namespace only; a
        # same-named registry entry belongs to another callable.
        return None
    found = [fi for fi in candidates if fi.root.body is func]
    if len(found) > 1:
        raise AssertionError(
            f"Internal error: {len(found)} FunctionInfos carry the body of '{func.name}'")
    return found[0] if found else None


def body_function_info(registry: 'TypeRegistry', func: 'TpyFunction') -> 'FunctionInfo | None':
    """The FunctionInfo carrying the analysis facts of free function body
    `func` -- the one registered from it, whatever else shares its name."""
    return _body_info(func, registry.get_function(func.name))


def body_method_info(record: 'RecordInfo | None', method: 'TpyFunction'
                     ) -> 'FunctionInfo | None':
    """The FunctionInfo carrying the analysis facts of method body `method`
    of `record`: its own entry in the method's overload list, or a property
    accessor's in the property."""
    if record is None:
        return None
    if method.is_property_getter or method.is_property_setter:
        prop = record.properties.get(
            (method.property_name or method.name) if method.is_property_setter else method.name)
        return _body_info(method, prop.accessors if prop is not None else None,
)
    return _body_info(method, record.get_method_overloads(method.name))


def param_may_be_written(fi: 'FunctionInfo', idx: int, *,
                         symbol_bindings_only: bool = False) -> bool:
    """Whether a call to `fi` may write through its parameter `idx`, read
    off the callee's FINAL facts: its mutation set where its body was
    analyzed; otherwise a bodyless `@readonly` / `@pure` declaration writes
    nothing (the declaration is the whole contract), and anything else --
    a bodied callee whose facts are missing -- may. A BODIED `@readonly`
    method's flag speaks for its receiver only, so it is not read here.
    `symbol_bindings_only` as for `declares_no_writes`."""
    root = fi.root
    if root.mutated_params is not None:
        return idx in root.mutated_params
    return not declares_no_writes(
        fi, symbol_bindings_only=symbol_bindings_only)


def declaring_def(fi: 'FunctionInfo') -> 'TpyFunction | None':
    """The def `fi`'s root was registered from -- a unique free function,
    an overload or `@dispatch` variant, a method or one clone of a method
    pair, a stub's included (`FunctionInfo.body`; `declaration` is set
    only for a unique free function, `variant_decl` only for a variant);
    None for a signature no def declares (`signature_only`, a callable
    value, a synthesized constructor)."""
    root = fi.root
    return root.body or root.variant_decl or root.declaration


def signature_only(fi: 'FunctionInfo') -> bool:
    """A signature with no def behind it (a protocol method's call info):
    no binding's own C++ spelling stands behind its parameters."""
    return declaring_def(fi) is None and not fi.root.is_callable_value


def readonly_elements(typ: 'NominalType') -> bool:
    """A view whose element argument is readonly (`Span[readonly[T]]`):
    no write goes through it."""
    return any(isinstance(a, ReadonlyType) for a in typ.type_args)


class DeclaredParam(NamedTuple):
    """A parameter as its declaration states it: `core`, the spelled type
    with its own access peeled (`param_access_core`), and `readonly`, whether
    it is readonly by declaration -- its callable is whole-readonly or its
    type is spelled `readonly[...]`. `@readonly def f(p: P)` and
    `def f(p: readonly[P])` declare the same parameter."""
    core: 'TpyType'
    readonly: bool

    @property
    def unwritten(self) -> bool:
        """Whether nothing is written through the parameter by declaration:
        it is readonly by declaration, or already what `@readonly` makes it
        (`param_readonly_as_declared`: nothing writable in it, so readonly
        protects nothing there)."""
        return self.readonly or param_readonly_as_declared(self.core)

    @property
    def takes_ownership(self) -> bool:
        """Whether the parameter takes ownership of storage readonly
        protects (`param_takes_ownership`), not of a by-value scalar
        (`OwnType.is_plain`): `Own[P]`, `Own[P] | None`, a tuple with such an
        element -- never `Own[int32]`, which is the plain `int32`."""
        return any(not o.is_plain() for o in param_owned_parts(self.core))


def declared_param(t: 'TpyType', whole: bool) -> DeclaredParam:
    """Parameter type `t` of a callable whose whole-readonly flag is `whole`
    as a `DeclaredParam`. A `*args` pack spelled `*xs: readonly[T]` carries
    its access on its elements (`varargs_is_readonly`), as `Ptr[readonly[T]]`
    does on its pointee: the pack itself is readonly only by a whole
    declaration. Readonly protects nothing over a callable, so neither a
    whole declaration nor a spelled `readonly[...]` makes a `Callable` / `Fn`
    parameter readonly: it is its bare twin, since its const form would call
    a copy of a stateful callable."""
    core, spelled = _peel_param_access(t)
    callable_core = isinstance(unwrap_send_sync(core), CallableType)
    return DeclaredParam(core, (spelled or whole) and not callable_core)


def declared_params(types: 'Iterable[TpyType]', whole: bool) -> tuple[DeclaredParam, ...]:
    """`declared_param` of each of `types`."""
    return tuple(declared_param(t, whole) for t in types)


def declared_param_takes(param: DeclaredParam, source: DeclaredParam) -> bool:
    """Whether a parameter declared as `param` takes what a parameter or
    argument declared as `source` hands it, both as declared: the cores are
    left to the caller's type relation; this is the access half -- a readonly
    source lands only at a parameter readonly by declaration, or at one
    already what `@readonly` makes it (`DeclaredParam.unwritten`), and never
    by ownership transfer: a readonly source is not the caller's to give
    away, so it lands at a parameter taking ownership
    (`DeclaredParam.takes_ownership`) only from one that does too."""
    if not source.readonly:
        return True
    return param.unwritten and (not param.takes_ownership
                                or source.takes_ownership)


def requirement_whole_readonly(sig: 'MethodSignature', protocol_info: 'ProtocolInfo') -> bool:
    """Whether protocol requirement `sig` of `protocol_info` is whole-readonly:
    declared `@readonly`, or its protocol is, asked of the protocol the
    requirement is read through (an inherited requirement of a `@readonly`
    child protocol is readonly there)."""
    return sig.is_readonly or protocol_info.is_readonly


def requirement_declared_params(sig: 'MethodSignature',
                                protocol_info: 'ProtocolInfo') -> tuple[DeclaredParam, ...]:
    """`declared_param` of each parameter of requirement `sig` read through
    `protocol_info`."""
    return declared_params((t for _, t in sig.params),
                           requirement_whole_readonly(sig, protocol_info))


def _peel_param_access(t: 'TpyType') -> 'tuple[TpyType, bool]':
    """`t` without its own `readonly[...]` and whether it had one, at the
    level the type mapping renders the parameter's own const: under a `Ref`,
    a `Send` / `Sync` bound (`Send[readonly[T]]`) or an Optional's payload as
    at the top. The wrappers around it are kept."""
    if isinstance(t, RefType):
        core, ro = _peel_marked_access(t.wrapped, True)
        return (t if core is t.wrapped else t.with_inner_types((core,))), ro
    return _peel_marked_access(t, True)


def _peel_marked_access(t: 'TpyType', optional: bool) -> 'tuple[TpyType, bool]':
    if isinstance(t, _MarkerType):
        core, ro = _peel_marked_access(t.wrapped, optional)
        return (t if core is t.wrapped else t.with_inner_types((core,))), ro
    if isinstance(t, ReadonlyType):
        # `readonly[readonly[P] | None]` declares no more than `P | None`
        # readonly: the access under the outer one is the same access.
        return _peel_marked_access(t.wrapped, optional)[0], True
    if optional and isinstance(t, OptionalType):
        inner = t.inner
        if isinstance(inner, RefType):
            core, ro = _peel_marked_access(inner.wrapped, False)
            core = inner if core is inner.wrapped else inner.with_inner_types((core,))
        else:
            core, ro = _peel_marked_access(inner, False)
        return (t if core is inner else t.with_inner_types((core,))), ro
    return t, False


def param_access_core(t: 'TpyType') -> 'TpyType':
    """Parameter type `t` without its own top-level `readonly[...]`
    (`_peel_param_access`): the inverse of `make_readonly` at parameter
    level."""
    return _peel_param_access(t)[0]


def whole_readonly_declared(declared_readonly: bool, receiver_only: bool,
                            is_pure: bool) -> bool:
    """`declares_whole_readonly` of a declaration and of its FunctionInfo:
    `@readonly` not narrowed to the receiver (`receiver_only`: an
    `@auto_readonly` clone, `self: readonly[Self]`), or `@pure`."""
    return (declared_readonly and not receiver_only) or is_pure


def param_as_declared(t: 'TpyType', whole_readonly: bool) -> 'TpyType':
    """Parameter type `t` as the body binds it and the function's callable
    value spells it: no value-level `readonly[...]` that protects nothing
    (`canonical_readonly`; a parameter binds a copy of a value), and under
    a whole-readonly declaration (`@readonly`, `@pure`) readonly -- a
    `*args` pack by its elements (`varargs_as_const`), any other parameter
    as a whole (`make_readonly`)."""
    if is_varargs(t):
        return varargs_as_const(t) if whole_readonly else t
    t = canonical_readonly(t)
    return make_readonly(t) if whole_readonly else t


def declared_param_view(t: 'TpyType', whole: bool) -> 'TpyType':
    """Parameter type `t` of a callable whose whole-readonly flag is
    `whole` as the body binds it (`param_as_declared`), a `Ref` kept: under
    a whole-readonly declaration it reads as its spelled `readonly[...]`
    twin, but for a parameter that declaration leaves bare
    (`declared_param`: a callable)."""
    view = param_as_declared(unwrap_ref_type(t), whole and declared_param(t, whole).readonly)
    return make_ref(view) if isinstance(t, RefType) else view


def param_readonly_as_declared(
        t: 'TpyType',
        value_leaf: 'Callable[[TpyType], bool] | None' = None) -> bool:
    """Whether parameter type `t` already is what `@readonly` makes it
    (`make_readonly` over `canonical_readonly`, as registration normalizes a
    `@readonly` method's parameters): `readonly[...]`, or a type readonly
    protects nothing in (`readonly_protects`: a copy, or a handle -- readonly
    is shallow through `Ptr` / `Span`). A `*args` pack is judged by its
    element, a tuple, Optional or union by each element it holds
    (`tuple[int32, readonly[Box]]` holds nothing writable). A receiver-only
    member (`self: readonly[Self]`, an `@auto_readonly` const clone)
    promises what `@readonly` would exactly when every parameter is.
    `value_leaf`, when given, says of a part (the whole type, a pack's
    element, a tuple / Optional / union member) that it is a value by the
    caller's own rule, so readonly protects nothing in it."""
    from tpyc.type_def_registry import is_varargs
    bare = unwrap_ref_type(t)
    if is_varargs(bare):
        return (varargs_is_readonly(bare)
                or param_readonly_as_declared(bare.type_args[0], value_leaf))
    if (isinstance(bare, ReadonlyType) or not readonly_protects(bare)
            or (value_leaf is not None and value_leaf(bare))):
        return True
    if isinstance(bare, (TupleType, OptionalType, UnionType)):
        return all(param_readonly_as_declared(e, value_leaf)
                   for e in bare.inner_types())
    return False


def declares_no_writes(fi: 'FunctionInfo', *,
                       symbol_bindings_only: bool = False) -> bool:
    """Whether a call to `fi` writes nothing BY DECLARATION: a callee with no
    body sema analyzes, marked `@readonly` or `@pure`, where the
    declaration is the whole contract. No analyzed body: a builtin sema
    handles itself, a declaration-only callee (`is_declaration_only`), or
    a signature with no def behind it (a protocol method's call info). A
    callee with recorded mutation facts -- a bodied one, or a stub carrying
    its implementation's -- answers through them instead: a bodied
    callee's `receiver_unwritten` speaks for its receiver only, and so does a
    receiver-only declaration (`auto_readonly_params_resolved`), whose
    parameters keep their own `readonly[...]`.

    `symbol_bindings_only`: the declaration-only callees are
    `is_bodyless_declaration`'s, for the readers that do not yet take the
    call's write record (the loop-frame check, the borrowed-container and
    argument-copy warnings: TODO.md "one write record per executed
    call")."""
    root = fi.root
    bodyless = (is_bodyless_declaration(fi) if symbol_bindings_only
                else is_declaration_only(fi))
    return ((root.special_handling or signature_only(fi) or bodyless)
            and (fi.whole_unwritten or fi.is_pure or root.is_pure)
            and root.direct_mutated_params is None)


def type_parts_any(t: TpyType, pred: Callable[[TpyType], bool],
                   registry) -> bool:
    """Whether `pred` holds for `t` or any part a value of `t` holds: a
    type argument (a container's element, a `Box` / `Optional` payload), a
    union member, a tuple element or a record field (inherited and
    substituted), at any depth, qualifiers peeled."""
    seen: set[str] = set()

    def walk(x: TpyType) -> bool:
        x = repr_shape(x)
        if pred(x):
            return True
        if isinstance(x, PendingContainerType):
            x = x.spelled(x.parts())
        if any(walk(i) for i in x.inner_types()):
            return True
        if not (isinstance(x, NominalType) and x.is_user_record):
            return False
        key = str(x)
        record = registry.get_record_for_type(x)
        if key in seen or record is None:
            return False
        seen.add(key)
        subst = {p: a for p, a in zip(record.type_params, x.type_args)
                 if isinstance(a, TpyType)}
        return any(walk(substitute_type_params_simple(f.type, subst)
                        if subst else f.type)
                   for f in registry.get_all_fields(record))

    return walk(t)


def _open_type(x: TpyType) -> bool:
    return isinstance(x, (TypeParamRef, AnyType, UnknownElementType)
                      ) or is_protocol_type(x)


def _pending_like(a: TpyType, b: TpyType) -> bool:
    """A part not decided yet that may settle to `b`: a pending number to a
    number, a pending view to its family."""
    if isinstance(a, (IntLiteralType, PendingNumType, FloatLiteralType)):
        return (is_any_int_type(b) or is_any_float_type(b)
                or is_numeric_type(b))
    if isinstance(a, PendingViewType):
        return isinstance(b, PendingViewType) or a.family.is_any_member(b)
    return False


def _may_be_same(a: TpyType, b: TpyType) -> bool:
    a, b = repr_shape(a), repr_shape(b)
    if (a == b or _open_type(a) or _open_type(b) or _pending_like(a, b)
            or _pending_like(b, a)):
        return True
    if isinstance(a, PendingContainerType):
        a = a.spelled(a.parts())
    if isinstance(b, PendingContainerType):
        b = b.spelled(b.parts())
    if type(a) is not type(b) or a.qualified_name() != b.qualified_name():
        return False
    ai, bi = a.inner_types(), b.inner_types()
    return len(ai) == len(bi) and all(_may_be_same(x, y)
                                      for x, y in zip(ai, bi))


def holds_no_storage(t: TpyType) -> bool:
    """A value that holds no object another one could live in: a number,
    `bool`, `char`, an enum or None, any member of the str / bytes
    families (an owned string, a `String`, a read-only view -- a byte
    buffer, never an object), or an Optional / union / tuple of those."""
    t = repr_shape(t)
    if isinstance(t, (OptionalType, UnionType, TupleType)):
        return all(holds_no_storage(m) for m in t.inner_types())
    return (is_bufferless_scalar(t)
            or isinstance(t, (PendingNumType, PendingViewType))
            or any(f.is_any_member(t) for f in VIEW_TYPE_FAMILIES))


def type_may_hold(t: TpyType, part: TpyType, registry) -> bool:
    """Whether a value of type `t` may be, or hold, an object of type
    `part` (`type_parts_any`). A type not decided yet (an open type
    parameter, a protocol) may be anything; a pending number or view may be
    anything of its kind; a value holding no storage holds nothing."""
    if holds_no_storage(t):
        return False
    return type_parts_any(t, lambda x: _may_be_same(x, part), registry)


def is_declaration_only(fi: 'FunctionInfo') -> bool:
    """A callee the compiler sees no body for, so nothing user-written runs
    when it is called: a binding (`is_binding`). A callable value is not
    one."""
    root = fi.root
    decl = root.declaration
    if (decl is not None and decl.body) or root.is_callable_value:
        return False
    return is_binding(root)


def is_bodyless_declaration(fi: 'FunctionInfo') -> bool:
    """A callee with no body whose declaration speaks for it at the readers
    keyed on `is_bodyless_binding`: such a binding, or a method of a
    `native_module` (its `...` methods -- the builtin exception
    initializers -- bind C++ without a `@native` each). A callable value
    is not one."""
    root = fi.root
    decl = root.declaration
    if (decl is not None and decl.body) or root.is_callable_value:
        return False
    if is_bodyless_binding(root):
        return True
    compiler = get_current_compiler()
    mod = (compiler.module_info(root.originating_module)
           if compiler is not None and root.originating_module else None)
    return mod is not None and mod.is_native_module


def analyzes_body(func: 'TpyFunction | None') -> bool:
    """Whether sema's body passes analyze `func` for the facts its
    FunctionInfo carries (`body_function_info` / `body_method_info`): a def
    with a body, not a generator expression's (analyzed where the expression is written). The passes
    skip every other def, and a call reads its callee's facts as pending
    exactly while such a body is unanalyzed (`return_borrow_fact_pending`)."""
    return func is not None and not func.is_stub and not func.is_genexpr


def emits_cpp_defaults(fn: 'TpyFunction') -> bool:
    """Whether TPy writes the C++ declaration a call to def `fn` resolves to
    with default arguments. A bodyless binding's declaration is its
    target's own; an `@export(binding="C")` function's is the `extern "C"`
    line, written without any."""
    if fn.is_export:
        return False
    return has_body(fn)


def is_binding(fn) -> bool:
    """The program does not write this callable's C++: it binds a C or C++
    symbol or template -- a `@native` / `@native_c` declaration or a
    `@cpp_template` one. A `FunctionInfo` and the `TpyFunction` it was
    registered from answer alike. Whether a body stands behind a callable
    is `has_body`; how a call spells it is `call_spelling`. A call site's
    view answers as its root (`_root_fact`)."""
    if (isinstance(fn, FunctionInfo) and fn.is_constructor
            and fn.canonical_fi is not None and fn.canonical_fi is not fn):
        # A construction bound to a binding's `__init__` -- a native class's
        # own, or the one a builtin's subclass inherits -- runs that type's
        # C++ constructors, which take the arguments as they declare them.
        return is_binding(fn.canonical_fi)
    if fn.linkage in (FunctionLinkage.NATIVE, FunctionLinkage.NATIVE_C):
        return True
    if fn.is_export:
        # An `@export(binding="C")` function's `native_name` is the C symbol
        # it exports; its body is TPy's.
        return False
    if fn.native_function or fn.native_name is not None:
        return True
    if fn.cpp_template is None:
        return False
    return not (isinstance(fn, FunctionInfo) and fn.root._compiler_spelling)


def binds_runtime_symbol(fn) -> bool:
    """A call-site dispatch to a runtime symbol or template -- a named or
    free-function `@native`, a `@cpp_template`, or a user operator dunder's
    compiler spelling. The answer the narrowing reader keys on: a membership
    test through such a `__contains__` keeps its narrowings."""
    if fn.is_export:
        # An `@export(binding="C")` function carries a `native_name` for the
        # exported C symbol but has a real body the function driver emits.
        return False
    if (isinstance(fn, FunctionInfo) and fn.is_constructor
            and fn.canonical_fi is not None and fn.canonical_fi is not fn):
        return binds_runtime_symbol(fn.canonical_fi)
    return bool(fn.native_function or fn.native_name is not None
                or fn.cpp_template is not None)


def is_bodyless_binding(fn) -> bool:
    """A binding whose call runs no user code by the readers' reckoning
    (dead-arm folding, loop frames): a runtime-symbol dispatch
    (`binds_runtime_symbol`), or a free function declared `@native` with no
    name, or a bare `@native` method. A user operator dunder is none (its
    `cpp_template` is the compiler's spelling of its call). Every method of a
    `@native` class binds C++, so `linkage` cannot tell a bare `@native`
    method from an undecorated one; `decorated_linkage` keeps what the
    decorator said, as master's `is_stub` did. A construction `R(...)` is
    none unless its `__init__` binds a runtime symbol: master's construction
    kept a linkage of its own, never a stub's. Temporary: it goes with the
    one-write-record unit (TODO.md)."""
    if isinstance(fn, FunctionInfo) and fn.root._compiler_spelling:
        return False
    if isinstance(fn, FunctionInfo) and fn.is_constructor:
        return binds_runtime_symbol(fn)
    root = fn.root if isinstance(fn, FunctionInfo) else fn
    linkage = (root.decorated_linkage if root.decorated_linkage is not None
               else fn.linkage)
    stub = linkage in (FunctionLinkage.NATIVE, FunctionLinkage.NATIVE_C)
    return binds_runtime_symbol(fn) or (stub and not fn.is_export)


def has_body(fn: 'TpyFunction') -> bool:
    """Whether def `fn` has a body the compiler lowers and emits: False for
    a binding (`is_binding`) and for every other `...` declaration -- a
    protocol method, an overload stub, a compiler intrinsic (`cast`)."""
    return not fn.is_stub


class CallSpellingKind(Enum):
    MEMBER = "member"        # `recv.name(args)` / `Cls::name(args)`
    FREE = "free"            # `name(recv, args)` (`function=True`)
    TEMPLATE = "template"    # the binding's own C++ template text
    OPERATOR = "operator"    # the C++ operator of an operator dunder


@dataclass(frozen=True)
class CallSpelling:
    kind: CallSpellingKind
    # The member or free-function name, the template text; None for an
    # OPERATOR, whose spelling is the operator table's.
    text: str | None


def call_spelling(fn) -> CallSpelling:
    """How a call to `fn` is spelled in C++, whoever wrote its body. An
    unnamed free-function binding is its own declared name."""
    if fn.native_function:
        return CallSpelling(CallSpellingKind.FREE, fn.native_name or fn.name)
    if fn.cpp_template is not None:
        if isinstance(fn, FunctionInfo) and fn.root._compiler_spelling:
            return CallSpelling(CallSpellingKind.OPERATOR, None)
        return CallSpelling(CallSpellingKind.TEMPLATE, fn.cpp_template)
    return CallSpelling(CallSpellingKind.MEMBER, fn.native_name or fn.name)


def recorded_return_borrow_sources(fi: FunctionInfo) -> frozenset[int]:
    """Recorded source indices; missing facts are not proof of an owning result.

    Like every mutation fact, `return_borrows_from` reads through the ROOT
    fi: a call site's `resolved_function_info` can be a view synthesized
    before the callee's body facts landed, and its root carries the fact
    once known. A None here means "not analyzed yet" only for a root sema
    analyzes a body for (`return_borrow_fact_pending`), asked through the
    root for the same reason.
    """
    return fi.root.return_borrows_from or frozenset()


def return_borrow_fact_pending(fi: FunctionInfo) -> bool:
    """Whether it is still unknown if `fi`'s result borrows an argument:
    sema analyzes a body for its facts and that body has not been analyzed
    yet (a later body of the import component, or any body while module
    statements are analyzed, which runs before every body of the layer).
    The body sema analyzes for a root's facts is the def it was registered
    from. Asked through the root, which carries the fact for a call site's
    view (a substituted generic, a constructor info)."""
    root = fi.root
    return root.return_borrows_from is None and analyzes_body(root.body)


def held_whole_borrow_sources(fi: FunctionInfo) -> frozenset[int]:
    """The recorded sources the result keeps a whole-object reference to
    and nothing more (see `FunctionInfo.held_whole_params`); root-read like
    `recorded_return_borrow_sources`."""
    return fi.root.held_whole_params


def declared_result_readonly(fi: FunctionInfo | None) -> bool:
    """Whether a call's result is readonly by its callee's DECLARED return:
    `-> readonly[T]` (spelled, or the const clone of an `@auto_readonly`
    pair) or an inherently const view. The return type is the contract;
    nothing about the receiver or the body projects it. Read off the root:
    a call site's specialization can predate the facts."""
    if fi is None:
        return False
    rt = fi.root.return_type
    return rt is not None and (is_readonly_result_type(rt) or view_is_inherently_const(rt))


def is_readonly_result_type(t: 'TpyType') -> bool:
    """Whether a declared result type is `readonly[...]` (under its `Ref`
    and Send/Sync markers): the type-level half of
    `declared_result_readonly`, for a reader holding the type itself."""
    return isinstance(unwrap_ref_type(unwrap_send_sync(t)), ReadonlyType)


def declares_whole_result_following(decl: 'FunctionInfo | Any') -> bool:
    """Whether a declaration -- a `TpyFunction`, or a root `FunctionInfo` --
    marks its whole result as following its receiver (`RESULT_ROOT` among
    its declared `following_components`), at any instantiation: the flag an
    access-twin pair publishes its one result by
    (`receiver_neutral_return`)."""
    return RESULT_ROOT in decl.following_components


def receiver_neutral_return(t: 'TpyType', follows_receiver: bool) -> 'TpyType':
    """The one result an `@auto_readonly` pair whose whole result follows the
    receiver (`follows_receiver`, `declares_whole_result_following`)
    publishes for both clones: the declared
    return without the readonly the const clone's receiver gives it (each
    call binds it at its own receiver's access). Any other result is its
    declared type."""
    bare = unwrap_ref_type(t)
    if follows_receiver and isinstance(bare, ReadonlyType):
        return make_ref(bare.wrapped)
    return t


def _through_handle(t: 'TpyType', component: ComponentPath) -> bool:
    """Whether `component` of a result of type `t` lies past a handle -- a
    `Ptr`'s pointee, a type argument (a view's element, an `Rc`'s payload):
    a referent every copy of the result reaches, never inert."""
    return any(isinstance(component_node(type_component(t, component[:k])),
                          (PtrType, NominalType))
               for k in range(len(component)))


def following_components(fi: FunctionInfo | None) -> frozenset:
    """The components of `fi`'s declared result (at its specialization)
    whose access the declaration gives as the receiver's
    (`FunctionInfo.following_components`): every marker except one on a
    part that holds no reference -- a copy (`auto_readonly[T]` at
    `T = int32`) follows nothing. A handle's referent always counts."""
    if fi is None or not fi.root.following_components:
        return frozenset()
    t = fi.return_type
    return frozenset(
        c for c in fi.root.following_components
        if (part := type_component(t, c)) is None or _through_handle(t, c)
        or readonly_protects(part))


def receiver_lends_handle(fi: FunctionInfo | None) -> bool:
    """Whether a call of `fi` lends a writable handle's referent of its
    receiver: a following component (`following_components`) past a handle
    that this clone's result does not make readonly. A lent handle is
    aliased by every copy of the result and nothing tracks it, so the call
    itself demotes its receiver (a lent reference is a loan of the receiver
    on whatever binds it instead)."""
    for c in following_components(fi):
        assert fi is not None
        part = type_component(fi.return_type, c)
        if part is not None and isinstance(unwrap_ref_type(part), ReadonlyType):
            continue
        if _through_handle(fi.return_type, c):
            return True
    return False


def readonly_receiver_may_run(fi: FunctionInfo, *,
                              handle_climbs: bool = False) -> bool:
    """Whether a readonly receiver may run `fi`, by its declaration alone:
    declared readonly (any cause), `@pure`, or the mutable clone of an
    `@auto_readonly` pair (a readonly receiver runs its const half), and
    lending no writable handle into the receiver (`handle_climbs` as for
    `call_mutates_receiver`). The inferred C++ const never admits a call: it
    is an optimization, and it differs between one module and several. A
    static or class method takes no receiver: nothing to declare."""
    root = fi.root
    if root.is_staticmethod or root.is_classmethod:
        return True
    if receiver_lends_handle(fi) and not handle_climbs:
        return False
    return fi.declares_readonly_receiver or fi.is_auto_readonly_mutable_clone


def result_follows_receiver_root(fi: FunctionInfo | None) -> bool:
    """Whether the callee declares its whole result's access as its
    receiver's (an `@auto_readonly` pair's `auto_readonly[T]`, a property
    getter): C++ picks the clone by the receiver's constness."""
    return RESULT_ROOT in following_components(fi)


@dataclass
class ResolvedBinop:
    """Result of binary operator resolution in sema.

    Stores all info needed by codegen to generate the operation.
    """
    method: FunctionInfo
    left_wrapper: str   # cpp template for left, e.g., "::tpy::BigInt({expr})" or "{expr}"
    right_wrapper: str  # cpp template for right
    is_reverse: bool = False  # True if using reverse operator (swap {self} and {0})
    receiver_type: 'TpyType | None' = None  # Type of the receiver ({self})
    # The `__int__` that converts one operand into the operator owner's type
    # when resolution promoted it -- decided here, since an untemplated
    # promotion renders the same wrapper as no conversion at all.
    promotion: 'FunctionInfo | None' = None
    # A wrapper casts a narrower fixed-int operand up to the other's width
    # (the mixed-width step of the resolution); a promotion is certified
    # separately, by the `__int__` it names.
    widens_operand: bool = False
    # The call passes the receiver const so C++ runs the readonly variant
    # sema ranked (`pins_const_receiver`).
    const_receiver: bool = False
    # An int literal operand that fits neither the other (fixed-width)
    # operand nor the default int, so the operation computes in `int`:
    # decided where the operator is (`decide_operator` warns).
    wide_literal: 'IntLiteralType | None' = None

    def receiver_of[E](self, left: E, right: E) -> E:
        """The one of an operator's (left, right) operands -- a binary
        operator's, or an augmented assignment's target and value -- the
        dunder runs on: the left one, the right one of a reflected dunder.
        The other is its argument."""
        return right if self.is_reverse else left

    def operand_slot(self, receiver: bool) -> 'TpyType | None':
        """The type an operand takes in the method: the receiver's, or
        the parameter's; None where the parameter is a type parameter of
        the method's own (the operand keeps its own type)."""
        if receiver:
            return self.receiver_type
        if not self.method.params:
            return None
        # As the pick substituted it; a type parameter of the method's own
        # left open binds the operand's own type.
        param = self.method.params[0].type
        open_ = unwrap_ref_type(param)
        if (isinstance(open_, TypeParamRef)
                and open_.name in self.method.root.type_params):
            return None
        return param

    @property
    def result_ignores_operand(self) -> bool:
        """The result's type does not depend on the operand's ({0}): the
        parameter is a type param of the method's own that its return does
        not name (a shift count)."""
        fi = self.method.root
        if len(fi.params) != 1:
            return False
        param = unwrap_ref_type(fi.params[0].type)
        return (isinstance(param, TypeParamRef) and param.name in fi.type_params
                and not contains_type_param(fi.return_type, {param.name}))


class CompareHow(Enum):
    """How a comparison or a membership test finds its answer."""
    # `call.method` runs on `call`'s receiver (`ResolvedBinop.receiver_of`).
    # Two numbers both convert to the receiver's type. The needle of an `in`
    # enters at the parameter's type, and the container compares it with its
    # elements by value, whatever their type.
    METHOD = auto()
    # Two numbers no one type compares exactly: refused, except as members
    # of a union, which the runtime compares by value.
    NUMBERS = auto()
    # Two of the str or the bytes family, a class derived from one
    # included, that no declared method compares: by value.
    TEXT = auto()
    # Identity: a plain Enum's members, a type without `__eq__` inside a
    # tuple or a union.
    SAME_OBJECT = auto()
    # A tuple, element by element (`parts`); `in` over a tuple literal.
    ELEMENTS = auto()
    # `==` or `!=` with an Optional: None first, then `parts[0]`.
    OPTIONAL = auto()
    # A union, by the members the two values hold: `parts` has every left
    # member with each right one in turn, a side that is no union being its
    # one member. Empty for a recursive alias inside itself, whose parts are
    # the enclosing union's again.
    UNION = auto()
    # By the operands' concrete types: a type parameter, a static protocol,
    # an Any.
    BY_VALUE = auto()
    # `in`: each value the haystack iterates, by `parts[0]`.
    ITERATE = auto()
    # A TypedDict's key.
    FIELD = auto()
    # An ordering of two sets, a subset test.
    SUBSET = auto()
    # Accepted by sema, rendered by no lowering.
    NO_RULE = auto()


class LoopHow(Enum):
    """What a loop steps."""
    # What `__iter__` returns.
    CALL_ITER = auto()
    # The source itself: its `__iter__` hands back the object, or it has
    # only `__next__`.
    STEP_SOURCE = auto()
    # A range, a generator object, a lazy `[x] * n`, an enum class, a
    # `SpanIter`: the runtime steps it and no method of a class runs.
    INTRINSIC = auto()
    # By the source's concrete type: a type parameter, a protocol.
    BY_VALUE = auto()


@dataclass(frozen=True)
class LoopSteps:
    """Which functions a loop runs (`SemanticContext.loop`)."""
    how: LoopHow
    # The `__iter__` (`__aiter__`) that runs, as declared.
    iter_fi: 'FunctionInfo | None' = None
    # The `__next__` (`__anext__`) of what is stepped, None where that is a
    # protocol's.
    next_fi: 'FunctionInfo | None' = None
    # `iter_fi` takes the source over.
    consumes: bool = False

    @property
    def steps_by_own_next(self) -> bool:
        """The source is an iterator of its own whose `__next__` reports the
        end by its StopIteration error return."""
        nx = self.next_fi
        return (self.how is LoopHow.STEP_SOURCE and nx is not None
                and not nx.params
                and nx.error_return_type == qnames.STOP_ITERATION)


@dataclass(frozen=True)
class Comparison:
    """Which function a comparison or a membership test runs
    (`SemanticContext.operation`)."""
    how: CompareHow
    # METHOD. A membership test's receiver is its right operand.
    call: 'ResolvedBinop | None' = None
    # The answer is the opposite of what runs: `!=` through `__eq__`,
    # `not in`. A tuple's `!=` negates the whole, over `==` parts; an
    # Optional's or a union's does not, its parts being `!=` themselves.
    negated: bool = False
    # The comparisons it is made of. A membership test's have the element
    # on the left and the needle on the right.
    parts: 'tuple[Comparison, ...]' = ()
    # METHOD, where the declared class of the right operand is a strict
    # subclass of the left's: `call` asks the right operand, this one the
    # left. Python asks the right one first exactly where the right object's
    # class is a strict subclass of the left object's, which only the running
    # program knows. None for two operands declared of one class, and where
    # the left's declared class has no such method.
    left_first: 'Comparison | None' = None
    # ELEMENTS under an ordering: how the first two elements that differ by
    # `parts` are ordered. `parts` is empty where an element has no `__eq__`
    # and the runtime orders both ways instead.
    order_parts: 'tuple[Comparison, ...]' = ()
    # ITERATE: how the haystack is stepped.
    steps: 'LoopSteps | None' = None


@dataclass
class ResolvedUnaryop:
    """Result of unary operator resolution in sema."""
    method: FunctionInfo
    # The type the operand takes as the method's receiver.
    receiver_type: 'TpyType | None' = None
    # As `ResolvedBinop.const_receiver`.
    const_receiver: bool = False


# Dunders implicitly declared readonly for the *single-overload* case.
# IMPLICIT_AUTO_READONLY_METHODS members appear here too, by design: when
# their return type is value-typed they take the single-overload path (no
# cloning, declared readonly via this set); when reference-typed they
# go through the dual-overload synthesis in method_expansion and the
# `mutable_clone_ids` check at registration.py keeps this set from
# clobbering the mutable clone. Keep the two sets in sync if either is
# updated.
IMPLICIT_READONLY_METHODS = frozenset({
    "__bool__", "__len__", "__index__", "__getitem__", "__contains__", "__str__", "__repr__", "__hash__", "__eq__", "__ne__",
    "__lt__", "__le__", "__gt__", "__ge__",
    "__add__", "__sub__", "__mul__", "__truediv__", "__floordiv__", "__mod__", "__pow__",
    "__and__", "__or__", "__xor__", "__lshift__", "__rshift__",
    "__radd__", "__rsub__", "__rmul__", "__rtruediv__", "__rfloordiv__", "__rmod__", "__rpow__",
    "__neg__", "__pos__", "__invert__",
    "__copy__", "__deref__", "__span__",
})

# Reference-returning dunders that, when their return type is a reference
# type, need dual mutable/const overloads rather than a single const overload.
# method_expansion treats these as if the user wrote `@auto_readonly` and
# wraps the return with `AutoReadonlyType`, so the cloner produces both
# variants. Value-typed returns stay on the IMPLICIT_READONLY_METHODS path
# (single const overload is correct -- there's no aliasing to mutate).
#
# Without this, a class with `def __deref__(self) -> SomeRecord:` would be
# const-only and mutation through the wrapper (`box.x = v`) silently
# miscompiles as "assignment of member in read-only object". Users wanting a
# strict const-only contract can still write `@readonly` explicitly to opt
# out of the implicit dual-overload behavior.
#
# Strict subset of IMPLICIT_READONLY_METHODS; see the comment on that set.
IMPLICIT_AUTO_READONLY_METHODS = frozenset({
    "__deref__", "__getitem__", "__span__",
})

# Methods that mutate self but should take const params (params are read-only).
# Keep in sync with AUGOP_TO_IMETHOD in modules/defs.py.
CONST_PARAMS_METHODS = frozenset({
    "__iadd__", "__isub__", "__imul__", "__itruediv__", "__ifloordiv__", "__imod__",
    "__iand__", "__ior__", "__ixor__", "__ilshift__", "__irshift__",
})


@dataclass
class MethodSignature:
    """Method signature required by a protocol.

    Between parse and the post-parse `resolve_refs` pass,
    `params` and `return_type` may hold `TypeRefNode` in place of
    `TpyType`.  All readers post-pre-pass see TpyType.  `return_type`
    may also be None when no annotation was provided -- sema
    substitutes VOID during the pre-pass.

    `param_defaults`, when non-empty, holds a parallel list with one
    entry per param (None for required params, a TpyExpr for those
    with defaults). Empty list means no param carries a default --
    the common case for marker / dunder protocols. Used by protocol
    method dispatch to populate `ParamInfo.default_expr` so that
    `def f(fp: Seekable): fp.seek(0)` can drop the trailing
    `whence=0` default like a direct method call would.
    """
    name: str
    params: list[tuple[str, 'TpyType | TypeRefNode']]
    return_type: 'TpyType | TypeRefNode | None'
    is_readonly: bool = False
    readonly_opt_out: bool = False
    cpp_template: str | None = None
    param_defaults: list = field(default_factory=list)  # list[TpyExpr | None]
    num_posonly_params: int = 0  # leading params before a '/' separator (self excluded)
    keyword_only_start: int | None = None  # index into params where keyword-only begins
    # The annotation spelled on `self`: a readonly or `Own` one, resolved,
    # is kept from `resolve_refs` for registration to refuse.
    self_annotation: 'TpyType | TypeRefNode | None' = None
    # The requirement's `def`, where a refusal of it points.
    loc: 'SourceLocation | None' = None

    def param_infos(self, subst: 'Callable[[TpyType], TpyType] | None' = None,
                    ) -> list[ParamInfo]:
        """The parameters as `ParamInfo` (`protocol_param_infos`), each
        type through `subst`."""
        params = (self.params if subst is None
                  else [(n, subst(t)) for n, t in self.params])
        return protocol_param_infos(params, self.param_defaults,
                                    self.num_posonly_params, self.keyword_only_start)


@dataclass
class ProtocolInfo:
    """Information about a protocol definition.

    For generic protocols like Sequence[T]:
    - type_params stores the type parameter names (e.g., ["T"])

    For builtin protocols:
    - cpp_concept stores the C++ concept name (e.g., "tpy::Sized", auto-qualified to "::tpy::Sized")
    - is_marker indicates protocols with no methods (require explicit extends)

    For protocol inheritance:
    - parent_protocols stores resolved NominalType references to parent
      protocols this protocol extends. Generic parents like `Iterable[T]`
      carry their type args in NominalType.type_args (referencing the
      child protocol's own type parameters).
    """
    name: str
    methods: list[MethodSignature]
    fields: list[tuple[str, TpyType]] = field(default_factory=list)
    type_params: list[str] = field(default_factory=list)
    # Parallel with type_params, as on RecordInfo.
    type_param_kinds: list[TypeParamKind] = field(default_factory=list)
    # The declared bound of each bounded type param, resolved by sema.
    type_param_bounds: dict[str, TpyType] = field(default_factory=dict)
    parent_protocols: list['NominalType'] = field(default_factory=list)
    cpp_concept: str | None = None  # C++ concept name for builtin protocols
    is_marker: bool = False  # Marker protocols require explicit extends
    is_readonly: bool = False  # All methods are read-only (safe for readonly[T] args)
    is_dynamic: bool = False  # Supports runtime dispatch via base/adapter
    # Declared @runtime_checkable on this protocol itself; an ancestor's
    # declaration also counts (see sema.protocols.is_runtime_checkable).
    is_runtime_checkable: bool = False
    module: str = ""  # Module that defines this protocol (e.g. "typing", "tpy")
    # Qualified names of every protocol reachable via repeated
    # parent_protocols walks (self excluded). Populated once by sema after
    # all protocols in the module are registered; never mutated afterward.
    # The single source of truth for nominal protocol-to-protocol subtyping
    # queries; see tpyc.type_def_registry.is_subtype.
    transitive_supertypes: frozenset[str] = field(default_factory=frozenset)

    def qualified_name(self) -> str:
        """Stable qname, the protocol's TypeDef key."""
        return declared_qname(self.module, self.name)


@dataclass
class ModuleVarInfo:
    """Information about a module-level variable."""
    name: str
    type: TpyType
    # A re-export's entry carries its definer's `is_pointer` and
    # `native_cpp_name`, so every read renders from the entry it finds.
    is_pointer: bool = False  # True for non-value-type module globals (stored as T* in C++)
    # For native_global variables: the absolute-qualified C++ name to emit at
    # use sites (e.g. "::engine::score" or "::DG_FrameCount") instead of the
    # defining module's qualified name. None for regular globals.
    native_cpp_name: str | None = None
    # True if the variable was declared Final[T] in its source module. The
    # FinalType wrapper is stripped during registration, so this flag is how
    # downstream modules recover "this reference is a compile-time constant".
    is_final: bool = False
    # A Final whose initializer is no C++ constant expression (sema's
    # `final_is_runtime`): `inline const`, and a Final reading it is too.
    runtime_final: bool = False

    @fact(Seal.SIGNATURES, Kind.DERIVED)
    def final_value(self) -> 'object':  # type: ignore[empty-body]
        """A compile-time Final's folded value (int, float, bool, str,
        bytes or None), which a default in an importing module narrowing it
        or constructing a number from it reads. Published with the module's
        exports for a Final that folds to one."""


@dataclass
class TypeAliasInfo:
    """Per-alias metadata for a `type X[...] = ...` declaration.

    `body` is the alias's RHS as a fully resolved TpyType (post
    `parse.resolve_refs`).  `type_params` / `type_param_kinds` describe the
    alias's generic parameters; both empty for non-generic aliases.
    `is_recursive` is True when the alias self-references through an
    indirecting container and codegen must emit a wrapper struct (see
    `recursive_union_names`).

    See `docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md` for the broader design;
    fields beyond v1's needs (bounds, defining_module) will land alongside
    the commits that consume them.
    """
    body: 'TpyType'
    type_params: list[str] = field(default_factory=list)
    type_param_kinds: list[TypeParamKind] = field(default_factory=list)
    loc: Optional[Any] = None  # SourceLocation from parse.py (avoid circular import)
    is_recursive: bool = False

    @fact(Seal.TYPES, Kind.DERIVED)
    def is_type_statement(self) -> bool:  # type: ignore[empty-body]
        """A `type X = ...` statement (a runtime TypeAliasType), not an
        assignment alias (`X = ...`, which binds the aliased object
        itself); published with the declaration."""

    @fact(Seal.TYPES, Kind.DERIVED)
    def decl_module(self) -> str:  # type: ignore[empty-body]
        """The declaring module as sema names it (`__main__` for the entry
        point, else the compiled module's name, never the public name a
        private `tpy` stub declares), published with the declaration
        before any body resolves."""

    @fact(Seal.TYPES, Kind.DERIVED)
    def decl_name(self) -> str:  # type: ignore[empty-body]
        """The alias's name in its declaring module; with `decl_module`, the
        declaration's identity."""

    __hash__ = object.__hash__

    def __eq__(self, other: object) -> bool:
        return self is other

    # A declaration is an identity: a copied type keeps naming it.
    def __copy__(self) -> 'TypeAliasInfo':
        return self

    def __deepcopy__(self, memo: dict) -> 'TypeAliasInfo':
        return self


class _PendingAliasBody(TpyType):
    """The body of an alias declaration published before its body is
    resolved. Never reaches a reader: a reference to a pending declaration
    is an `AliasRef` carrying it."""

    def to_cpp(self) -> str:
        raise AssertionError("pending alias body rendered")

    def __str__(self) -> str:
        return "<pending>"


PENDING_ALIAS_BODY = _PendingAliasBody()


def cell_alias_decl(cell: 'Any') -> 'TypeAliasInfo | None':
    """The alias declaration an attribute cell binds (a TYPE_ALIAS cell's
    `TypeAliasInfo`), or None for no cell or another kind."""
    return binding_alias_decl(cell.binding) if cell is not None else None


def alias_declared_in_tpy(alias_info: 'TypeAliasInfo') -> bool:
    """`alias_info` is one the `tpy` package declares (`float64`), which
    keeps its class's behavior (BUGS.md#tpy-float64-alias-callable)."""
    return (is_published(alias_info, TypeAliasInfo.decl_module)
            and alias_info.decl_module == "tpy")


def binding_alias_decl(binding: 'Any') -> 'TypeAliasInfo | None':
    """The alias declaration a TYPE_ALIAS binding names, or None."""
    if binding is None or binding.kind is not SymbolKind.TYPE_ALIAS:
        return None
    info = binding.info
    return info if isinstance(info, TypeAliasInfo) else None


def reexported_alias(binding: 'Any') -> 'TypeAliasInfo | None':
    """The alias a module's binding holds only because the module imported
    it (`from q import A` in a relay), or None. A named or dotted import
    through such a binding is refused, and a star import through it binds
    a generic recursive alias to a refusal, until re-exports are admitted
    (BUGS.md#alias-reexport-not-found)."""
    decl = binding_alias_decl(binding)
    return decl if decl is not None and binding.defining_module is not None else None


@dataclass
class ModuleInfo:
    """Information about a module (builtin or user-defined)."""
    name: str
    is_builtin: bool = True  # True for hardcoded builtin modules (e.g. sys), False for user/.py modules
    is_native_module: bool = False  # True for a "mod": "native" module (no .hpp; a generated .cpp holding only its init when its imports do work)
    generates_header: bool = True  # False for native_modules, which emit no header
    includes: list[tuple[str, str | None]] = field(default_factory=list)  # `__tpy__` "includes" (path, platform_filter)
    functions: dict[str, list[FunctionInfo]] = field(default_factory=dict)  # func_name -> overloads
    variables: dict[str, ModuleVarInfo] = field(default_factory=dict)  # var_name -> ModuleVarInfo
    records: dict[str, RecordInfo] = field(default_factory=dict)  # type_name -> RecordInfo (exported types)
    protocols: dict[str, ProtocolInfo] = field(default_factory=dict)  # protocol_name -> ProtocolInfo
    type_aliases: dict[str, TypeAliasInfo] = field(default_factory=dict)  # alias_name -> resolved info
    recursive_union_names: set[str] = field(default_factory=set)  # subset of type_aliases that are recursive union aliases
    enums: dict[str, 'NominalType'] = field(default_factory=dict)  # enum_name -> NominalType (enum-kind)
    # Defining modules whose symbols this module's generated code references.
    # Computed by sema.reach_analysis. Used by codegen to propagate native-
    # module `__tpy__` "includes" transitively across native-to-
    # native chains (which have no .hpp to chain through).
    reached: set[str] = field(default_factory=set)
    # Per-module attribute table reference (Phase 2). Aliases the dict
    # owned by `CompiledModule.module_attributes`, so cross-module
    # sema readers can look names up via `module_info.lookup_attribute`.
    # None for builtin/synthetic ModuleInfo objects that have no
    # CompiledModule (e.g. the `sys` module, ad-hoc test fixtures).
    module_attributes: 'dict | None' = None
    # The module's top-level `TpyImport`s in source order, after
    # discovery's rewrites (`from pkg import sub` -> `pkg.sub`).
    top_level_imports: 'tuple[TpyImport, ...]' = ()

    # Decided together by `Compiler._decide_init_work`: a call to an init that
    # does nothing is not emitted, and a hardcoded builtin (sys, etc.) has none.

    @fact(Seal.WORKSPACE, Kind.WORKSPACE)
    def has_runtime_init(self) -> bool:  # type: ignore[empty-body]
        """Running the module's init does something: one of its own top-level
        statements runs code, or an import it runs does."""

    @fact(Seal.WORKSPACE, Kind.WORKSPACE)
    def init_calls(self) -> 'tuple[tuple[TpyImport, tuple[str, ...]], ...]':  # type: ignore[empty-body]
        """Each top-level import with the module inits it runs, in order;
        decided with has_runtime_init."""

    def init_does_work(self) -> bool:
        return self.has_runtime_init

    def init_callees(self) -> list[str]:
        """The modules this module's init runs, in order."""
        return [target for _, targets in self.init_calls for target in targets]

    def lookup_attribute(self, name: str) -> 'object | None':
        """Return the `BindingCell` for `name` or None if not bound.

        Phase 2 reader entry point. Returns the cell, not the binding,
        so cycle PLACEHOLDER cells (Phase 5) are visible to callers
        that want to follow the chain.
        """
        if self.module_attributes is None:
            return None
        return self.module_attributes.get(name)



def method_definer_in_mro(
    record: RecordInfo, method: str,
    resolve: 'Callable[[TpyType], RecordInfo | None]', *, own: bool = True,
) -> 'tuple[TpyType | None, RecordInfo] | None':
    """`TypeRegistry.mro_method_definer`, each MRO entry resolved to its
    record by `resolve`: for a caller holding no registry."""
    if own and record.get_method_overloads(method):
        return None, record
    for anc_type in record.mro_ancestors:
        anc = resolve(anc_type)
        if anc is not None and anc.get_method_overloads(method):
            return anc_type, anc
    return None


class TypeRegistry:
    """Registry of all known types and symbols."""

    def __init__(self, shared_modules: 'dict[str, ModuleInfo] | None' = None):
        self.records: dict[str, RecordInfo] = {}
        # Qname -> RecordInfo indexes, split so builtin consumers
        # (`get_builtin_record` and its callers) don't accidentally
        # match user records that happen to share a qname namespace.
        self._qname_index: dict[str, RecordInfo] = {}       # builtins only
        self._user_qname_index: dict[str, RecordInfo] = {}  # user records only
        self.functions: dict[str, list[FunctionInfo]] = {}  # User-defined functions (single or @overload group)
        # Module-local short-name -> ProtocolInfo. Keyed by the name under
        # which the protocol is *visible in the current module* (its own
        # short name or an import alias). Read exclusively through
        # `scan_by_short_name`; qname-keyed reads go through
        # `type_def_registry.protocol_info_of(typ)` / `TypeDef.protocol`,
        # which is the authoritative payload store.
        self._protocols_by_local_name: dict[str, ProtocolInfo] = {}
        # `shared_modules` (when provided) is the workspace-wide
        # ModuleInfo dict owned by the Compiler. Every analyzer in the
        # same compilation aliases the same dict so qname-keyed cross-
        # module reads (`get_record_for_type`, recursive-union
        # detection, builder-trace type rendering) see every peer
        # module's records / type_aliases. Default = fresh per-registry
        # dict for the legacy per-analyzer mode.
        self.modules: dict[str, ModuleInfo] = (
            shared_modules if shared_modules is not None else {}
        )
        self.enums: dict[str, 'NominalType'] = {}  # enum_name -> NominalType (enum-kind)
        # Fundamental types not in module system (pointer wrappers)
        self._fundamental_types = {"Own"}

    def register_record(self, info: RecordInfo, name: str | None = None) -> None:
        """Register a record type.

        Args:
            info: The record info to register.
            name: Optional name to register under (defaults to info.name).
                  Used for imported records that may have a local alias.
        """
        key = name or info.name
        self.records[key] = info
        if info.builtin_type_key:
            self._qname_index[info.builtin_type_key] = info
        else:
            # Index user records by fully-qualified name so cross-module
            # lookups (`get_record_for_type`, `is_subclass_of`) can
            # disambiguate shadowed short names.  Kept separate from
            # `_qname_index` so `get_builtin_record` consumers don't
            # accidentally match user records.
            qname = info.qualified_name()
            if qname:
                self._user_qname_index[qname] = info

    def register_builtin_record(self, qname: str, info: RecordInfo) -> None:
        """Register a builtin type's RecordInfo by its qualified name."""
        self._qname_index[qname] = info

    def get_builtin_type_key(self, name: str) -> str | None:
        """Get the @builtin_type key for a locally-registered record, if any."""
        record = self.records.get(name)
        return record.builtin_type_key if record else None

    def get_builtin_decorator_key(self, name: str) -> str | None:
        """Get the @builtin_decorator key for a locally-registered function, if any."""
        funcs = self.functions.get(name)
        if funcs and len(funcs) == 1 and funcs[0].builtin_decorator_key:
            return funcs[0].builtin_decorator_key
        return None

    def register_function(self, info: FunctionInfo, name: str | None = None) -> None:
        """Register a single function (wraps in a list)."""
        self.functions[name or info.name] = [info]

    def register_function_group(self, name: str, infos: list[FunctionInfo]) -> None:
        """Register a function group (single or @overload)."""
        mark_overload_group(infos)
        self.functions[name] = infos

    def get_function(self, name: str) -> list[FunctionInfo] | None:
        """Get function(s) by name, or None if not found."""
        return self.functions.get(name)

    def register_protocol(self, info: ProtocolInfo, name: str | None = None) -> None:
        """Register a protocol's local-name binding in this analyzer's
        registry.

        The authoritative qname-keyed ProtocolInfo payload lives on the
        `TypeDef.protocol` entry attached by
        `sema.registration.register_protocol` via `attach_dynamic_type_def`;
        this registration only maintains the module-local name -> info
        table consulted by `scan_by_short_name`.

        Args:
            info: The protocol info to register.
            name: Optional name to register under (defaults to info.name).
                  Used for imported protocols that may have a local alias
                  (e.g. `from typing import Sized as MySized`).
        """
        self._protocols_by_local_name[name or info.name] = info
        if info.module:
            register_protocol_module(info.name, info.module)

    def register_enum(self, info: 'NominalType', name: str | None = None) -> None:
        """Register an enum type.

        Args:
            info: The enum NominalType to register. Behavior payload
                  (members, underlying type, is_int_enum) lives on the
                  per-qname TypeDef.enum entry populated alongside this
                  registration in sema/registration.py.
            name: Optional name to register under (defaults to info.name).
                  Used for imported enums that may have a local alias.
        """
        self.enums[name or info.name] = info

    def register_enum_placeholder(self, name: str, module: str) -> None:
        """Register a parse-time enum placeholder by name.

        Parser calls this to mark a name as an enum so same-file type-
        ref resolution can treat it as a known enum.  Sema re-registers
        later with the fully-populated NominalType + TypeDef.enum
        payload.  Keeping typesys value construction out of the parser
        preserves parser purity.

        `module` is the module that identifies the declaring file's types
        (`"__main__"` for the entry-point module, matching sema's
        `ctx.module_name` convention).  The placeholder is minted with
        `_module_qname = f"{module}.{name}"` so parser-side and sema-
        side registrations agree on the qname, letting the resolver
        mint authoritative `_module_qname` values on the first pass.
        """
        qname = f"{module}.{name}"
        self.enums[name] = NominalType(name=name, _module_qname=qname)

    def resolve_alias_ref(self, ref: 'AliasRef') -> 'TpyType | None':
        """Resolve a recursive-union `AliasRef`'s body by its defining module.

        Canonical entry point: every recursive-union `AliasRef` resolution
        (coercion, codegen elem-target, match dispatch, narrowing) must route
        here, not a module's own name table, which misses a cross-module
        alias used without importing it (e.g. `json.dumps([...])`).
        Defining-module-first (the `AliasRef` carries it) is collision-proof
        across same-short-named aliases -- matching `_alias_lookup_for_finalize`.
        Returns the alias body, or None if not a known alias."""
        if ref.decl is not None and ref.decl.body is not PENDING_ALIAS_BODY:
            return ref.decl.body
        if ref.module is not None:
            mi = self.modules.get(ref.module)
            info = mi.type_aliases.get(ref.name) if mi is not None else None
            if info is not None:
                return info.body
        return None

    def resolve_recursive_refs(self, typ: 'TpyType') -> 'TpyType':
        """`typ` with every recursive-union `AliasRef` placeholder -- bare
        or nested inside a container -- replaced by its union, so the
        placeholder and the resolved union compare equal. A recursive union
        (and a generic alias instance) is opaque: its own self-references
        stay placeholders, which keeps the expansion finite."""
        if isinstance(typ, AliasRef):
            alias = self.resolve_alias_ref(typ)
            return alias if alias is not None else typ
        if isinstance(typ, RecursiveAliasInstanceType):
            return typ
        if isinstance(typ, UnionType) and typ.needs_wrapper():
            return typ
        inner = typ.inner_types()
        if not inner:
            return typ
        new_inner = tuple(self.resolve_recursive_refs(t) for t in inner)
        if all(new is old for new, old in zip(new_inner, inner)):
            return typ
        return typ.with_inner_types(new_inner)

    def imported_record_qualification(
        self, name: str, current_module: str
    ) -> tuple[str, str] | None:
        """For a user-imported record: return (defining_module, canonical_name), else None.

        Short-name lookup in the current module's registry -- use this when the
        caller is iterating `registry.records` or knows the record was imported
        into the current module by name. For a lookup that also resolves records
        only reachable through an inferred cross-module type (e.g. the return
        type of `import mod; p = mod.f()`), use
        `imported_record_qualification_for_type`.

        Reads `RecordInfo.defining_module` -- the module of the file the class
        is written in. Both codegen (which qualifies C++ namespace
        via `_namespace_map` / `cpp_namespace` directives) and compiler.py's
        re-export logic (which looks up `ModuleInfo.records[original_name]`)
        want this form. It differs from `module` only for a private stub of the
        compiler's own package, like `tpy._builtins._bytes`, whose `module` is
        the public `builtins`.
        """
        return self._record_qualification(self.records.get(name), current_module)

    def imported_record_qualification_for_type(
        self, typ: 'NominalType', current_module: str
    ) -> tuple[str, str] | None:
        """Qname-aware variant of `imported_record_qualification`.

        Resolves the record via `get_record_for_type` (which consults the
        cross-module qname index), so a NominalType whose record lives in a
        module the caller only imported as `import mod` (no `from mod import X`)
        still qualifies correctly.
        """
        return self._record_qualification(self.get_record_for_type(typ), current_module)

    def record_qualification(
        self, record_info: 'RecordInfo', current_module: str
    ) -> tuple[str, str] | None:
        """RecordInfo-aware variant of `imported_record_qualification`.

        Use when the caller already holds the `RecordInfo` (e.g. resolved via
        an MRO walk, where the declaring ancestor may not be in the current
        module's short-name registry). Bypasses the registry lookup entirely.
        """
        return self._record_qualification(record_info, current_module)

    def _record_qualification(
        self, record_info: 'RecordInfo | None', current_module: str
    ) -> tuple[str, str] | None:
        if record_info is None or record_info.defining_module is None:
            return None
        source_module = record_info.defining_module
        if source_module == current_module:
            return None
        module_info = self.modules.get(source_module)
        if module_info is not None and module_info.is_builtin:
            return None
        return (source_module, record_info.name)

    def imported_protocol_qualification(
        self, name: str, current_module: str
    ) -> tuple[str, str] | None:
        """For a @dynamic protocol imported into the current module:
        return `(defining_module, canonical_name)`, else None.

        Mirrors `imported_record_qualification` for the protocol side --
        @dynamic protocols carry a runtime vtable, so cross-module
        references need the qualified C++ name (the same machinery that
        registers user records into `RenderEnv.native_cpp_names` per emit-module).
        Static protocols are skipped: they monomorphize at use sites and
        never appear as runtime types.
        """
        info = self._protocols_by_local_name.get(name)
        if info is None or not info.is_dynamic or not info.module:
            return None
        if info.module == current_module:
            return None
        module_info = self.modules.get(info.module)
        if module_info is not None and module_info.is_builtin:
            return None
        return (info.module, info.name)

    def imported_enum_qualification(
        self, name: str, current_module: str
    ) -> tuple[str, str] | None:
        """For a user-imported enum: return (declaring_module, canonical_name), else None.

        Reads `EnumInfo.module_name` (attached via `attach_dynamic_type_def` in
        sema/registration.py::register_enum) and the enum NominalType's `.name`
        field (which always holds the canonical declaration name, even when
        registered under a local alias). Entry-point `__main__` enums have
        EnumInfo.module_name == None and are correctly treated as local.
        """
        enum_type = self.enums.get(name)
        if enum_type is None:
            return None
        from .type_def_registry import enum_info_of
        einfo = enum_info_of(enum_type)
        if einfo is None or einfo.module_name is None:
            return None
        if einfo.module_name == current_module:
            return None
        module_info = self.modules.get(einfo.module_name)
        if module_info is not None and module_info.is_builtin:
            return None
        return (einfo.module_name, enum_type.name)

    def register_module(self, info: ModuleInfo) -> None:
        """Register a module by name and index its records' qnames so
        cross-module `get_record_for_type` / `is_subclass_of` lookups
        find them even when the user never imported them by short name
        (short-name lookup would otherwise pick a local shadow).
        """
        self.modules[info.name] = info
        for rec in info.records.values():
            if rec.builtin_type_key:
                self._qname_index.setdefault(rec.builtin_type_key, rec)
            else:
                qname = rec.qualified_name()
                if qname:
                    self._user_qname_index.setdefault(qname, rec)

    def get_module(self, name: str) -> Optional[ModuleInfo]:
        """Get a module by name."""
        return self.modules.get(name)

    def module_variable(self, module: str,
                        name: str) -> Optional['ModuleVarInfo']:
        """`module`'s registered variable `name`, or None."""
        info = self.modules.get(module)
        return info.variables.get(name) if info is not None else None

    def get_record(self, name: str) -> Optional[RecordInfo]:
        return self.records.get(name)

    def find_record(self, name: str) -> Optional[RecordInfo]:
        """Find a record by name, searching local records and registered modules."""
        result = self.records.get(name)
        if result is not None:
            return result
        for mod in self.modules.values():
            if name in mod.records:
                return mod.records[name]
        return None

    def find_module_record(self, module_name: str, name: str) -> Optional[RecordInfo]:
        """Find a record in a specific module."""
        mod = self.modules.get(module_name)
        if mod and name in mod.records:
            return mod.records[name]
        return None

    @staticmethod
    def is_struct_base(record: RecordInfo, ancestor: RecordInfo) -> bool:
        """True when `ancestor` is a base of `record`'s C++ struct. A return
        exception names the thrown `Exception` classes among its Python bases
        (CPython only raises BaseException subclasses) but its struct derives
        from the empty value base instead, so their fields, constructors and
        by-reference dispatch are not part of it."""
        return not (record.is_return_exception and ancestor.implements_throwable)

    def iter_field_ancestors(self, record: RecordInfo,
                             reverse: bool = False) -> Iterator[RecordInfo]:
        """The ancestors whose fields `record` really has (see `is_struct_base`)."""
        for _, anc_rec in self.iter_mro_entries(record, reverse=reverse,
                                                fields_only=True):
            yield anc_rec

    def get_all_fields(self, record: RecordInfo) -> list[FieldInfo]:
        """Get all fields for a record including inherited, in base-first order.

        Post-registration (mro_ancestors populated) walks the MRO so multi-base
        records contribute all parents' fields -- required by sema/match.py
        callers that bind pattern fields to ancestry slots.

        Before the MRO is computed (class macros, where `parents` holds the
        provisional first parent `register_record` sets, and the declaration
        shape step's `__init__`-field inference) it walks `parents` instead
        (`ancestors_before_mro`), through the same `is_struct_base` filter.
        """
        result: list[FieldInfo] = []
        ancestors = (self.iter_field_ancestors(record, reverse=True)
                     if record.mro_ancestors
                     else (a for a in self.ancestors_before_mro(record)
                           if self.is_struct_base(record, a)))
        for anc_rec in ancestors:
            result.extend(anc_rec.fields)
        result.extend(record.fields)
        return result

    def ancestors_before_mro(self, record: RecordInfo) -> list[RecordInfo]:
        """`record`'s ancestor records (`record` excluded) reached through
        its `parents`, each once, root first -- for a hierarchy without a
        diamond the reversed MRO. For the time before the MRO is computed
        (class macros, the declaration shape step); later readers walk the
        MRO (`iter_mro_entries`)."""
        seen: set[int] = {id(record)}
        out: list[RecordInfo] = []

        def visit(info: RecordInfo) -> None:
            for p in reversed(info.parents):
                anc = (self.get_record_for_type(p)
                       if isinstance(p, NominalType) else None)
                if anc is None or id(anc) in seen:
                    continue
                seen.add(id(anc))
                visit(anc)
                out.append(anc)
        visit(record)
        return out

    def declaring_record(self, record: RecordInfo, name: str, *,
                         start: RecordInfo | None = None) -> tuple[RecordInfo, FieldInfo] | None:
        """The record that declares field `name` as seen from `record`, with
        the declaration: `start` (default `record`) first, then `start`'s
        struct-base ancestors in MRO order -- bare `self.name` from `record`,
        or the explicit `Start.name`, which resolves through the named
        ancestor's own ancestry. `start` must be `record` or one of its
        struct-base ancestors, else None. No generic substitution: the
        declared field type is returned as written."""
        ancestors = list(self.iter_field_ancestors(record))
        if start is None:
            start = record
        elif not any(a is start for a in ancestors):
            return None
        for owner in (start, *self.iter_field_ancestors(start)):
            if owner is not start and not any(a is owner for a in ancestors):
                continue
            member = next((f for f in owner.fields if f.name == name), None)
            if member is not None:
                return owner, member
        return None

    def construction_order_fields(self, record: RecordInfo) -> list[tuple[RecordInfo, FieldInfo]]:
        """`record_construction_fields`, each base resolved through this
        registry."""
        return record_construction_fields(record, self.get_record_for_type)

    def user_declared_fields(self, record: RecordInfo) -> list[FieldInfo]:
        """Fields declared on a record and its NON-native ancestor records,
        base-first. Unlike get_all_fields, this skips native-base fields -- for a
        user exception the native BaseException carries a `message` field that is
        the what()/str() source, not a data attribute, so it must not be treated
        as one. Used for the CPython-interop exception data-field crossing, which
        marshals only user-declared data fields (own + inherited from user bases).
        Post-registration only (walks mro_ancestors); every current caller
        (sema validation + codegen) runs after registration.
        """
        result: list[FieldInfo] = []
        for anc in self.iter_ancestor_records(record, reverse=True):
            if not anc.is_native:
                result.extend(anc.fields)
        result.extend(record.fields)
        return result

    def find_record_by_qname(self, qname: str) -> Optional[RecordInfo]:
        """Find a record by qualified name (e.g. 'builtins.Exception')."""
        # Check @builtin_type index first
        result = self._qname_index.get(qname)
        if result is not None:
            return result
        # User record qname index (records added via register_record /
        # register_module since Phase 1's workspace-shared modules dict
        # populates this for cross-module lookups).
        result = self._user_qname_index.get(qname)
        if result is not None:
            return result
        # Fall back to the module's records, then its attribute table
        # (a re-export: `utils.int32` is `tpy.int32`), then this registry's
        # own records -- the entry point never has its own ModuleInfo
        # registered during its own analyze. A short-name entry counts only
        # when it is the class the qname names.
        if "." in qname:
            # Every split: a nested class is keyed `Outer.Inner` in its module.
            splits = [(qname[:i], qname[i + 1:])
                      for i in range(len(qname) - 1, 0, -1) if qname[i] == "."]
            for module_name, rest in splits:
                result = self.find_module_record(module_name, rest)
                if result is not None:
                    return result
                hit = walk_attribute_chain(self, module_name, rest,
                                           is_kind(SymbolKind.RECORD))
                if hit is not None:
                    return hit[2].info
            for _, rest in splits:
                result = self.records.get(rest)
                if result is not None and result.qualified_name() == qname:
                    return result
            return None
        return self.find_record(qname)

    def get_builtin_record(self, qname: str) -> Optional[RecordInfo]:
        """Get a builtin record by qualified name."""
        return self._qname_index.get(qname)

    def get_native_builtin_records(self, modules: Collection[str]) -> list[RecordInfo]:
        """Return the native records of `modules` that need C++ name
        registration.

        Used by codegen to register C++ name mappings for types that don't
        have dedicated type classes (e.g. TextIO -> tpy::TextFile,
        ValueError -> tpy::ValueError).
        """
        seen: set[str] = set()
        result: list[RecordInfo] = []

        def wanted(r: RecordInfo) -> bool:
            # Filtered before the short-name de-dup, so a record outside
            # `modules` cannot hide a same-named one inside.
            return (r.is_native and bool(r.native_name) and not r.type_factory
                    and r.module in modules)

        for r in self._qname_index.values():
            if wanted(r):
                result.append(r)
                seen.add(r.name)
        for mod in self.modules.values():
            for r in mod.records.values():
                if r.name not in seen and wanted(r):
                    result.append(r)
                    seen.add(r.name)
        return result

    def class_member_names(self, record: RecordInfo,
                           nested_types: 'dict[str, set[str]] | None' = None) -> set[str]:
        """The attribute names `record` reaches through itself and its
        ancestors: methods, fields, properties, class constants, and -- when
        the caller maps record qnames to them -- nested type names."""
        names: set[str] = set()
        for ri in (record, *self.iter_ancestor_records(record)):
            names.update(self.own_member_names(ri))
            if nested_types is not None:
                names.update(nested_types.get(ri.qualified_name(), ()))
        return names

    def own_member_names(self, record: RecordInfo) -> set[str]:
        """The methods, fields, properties and class constants `record`
        declares itself (not its ancestors')."""
        names = set(record.methods) | set(record.properties)
        names.update(record.class_constants)
        names.update(f.name for f in record.fields)
        return names

    def declares_nested_type(self, record: RecordInfo, name: str) -> bool:
        """Whether `record` declares a nested class or enum called `name`."""
        dotted = f"{record.name}.{name}"
        decl_module = record.defining_module or record.module
        mod = self.modules.get(decl_module) if decl_module else None
        # The module being analyzed is not in `modules` yet; its own
        # declarations hold the bare (dotted) slots. Either table may also
        # hold an imported class of the same dotted name, so the entry must
        # be declared in the owner's module.
        records = mod.records if mod is not None else self.records
        enums = mod.enums if mod is not None else self.enums
        rec = records.get(dotted)
        if rec is not None and (rec.defining_module or rec.module) == decl_module:
            return True
        enum = enums.get(dotted)
        # An enum's qname names the public module of a private `tpy` stub, which
        # several stubs share; its EnumInfo keeps the defining one.
        einfo = _enum_info_of(enum) if enum is not None else None
        return einfo is not None and (einfo.module_name or "__main__") == decl_module

    def iter_ancestor_records(self, record: RecordInfo, *, reverse: bool = False) -> Iterator[RecordInfo]:
        """The RecordInfo of each entry of `record`'s MRO (`iter_mro_entries`)."""
        for _, rec in self.iter_mro_entries(record, reverse=reverse):
            yield rec

    def has_finalizer(self, record: RecordInfo) -> bool:
        """Whether `record` or an ancestor of it defines `__del__`."""
        return record.has_del or any(
            anc.has_del for anc in self.iter_ancestor_records(record))

    def iter_dynamic_protocols(
        self, record: RecordInfo,
    ) -> Iterator[tuple['NominalType', 'ProtocolInfo']]:
        """Yield ``(proto, proto_info)`` for every ``@dynamic`` protocol
        ``record`` or its MRO ancestor records declare in
        ``implemented_protocols``. No dedupe. Diamond inheritance is rejected at sema
        so a protocol reachable via multiple MRO paths is rare.
        """
        from .type_def_registry import protocol_info_of
        for owner in (record, *self.iter_ancestor_records(record)):
            for proto in owner.implemented_protocols:
                proto_info = protocol_info_of(proto)
                if proto_info is not None and proto_info.is_dynamic:
                    yield proto, proto_info

    def find_class_constant_owner(self, record: RecordInfo, field_name: str) -> 'RecordInfo | None':
        """Return the record that declares `field_name` as a class constant,
        starting from `record` and walking its MRO ancestors. None if not
        declared on `record` or any ancestor.
        """
        if field_name in record.class_constants:
            return record
        for ancestor in self.iter_ancestor_records(record):
            if field_name in ancestor.class_constants:
                return ancestor
        return None

    def compute_mro_ancestors(
        self, record: RecordInfo,
        compose: Callable[['TpyType', RecordInfo, list['TpyType']], list['TpyType']],
    ) -> list['TpyType']:
        """Compute C3 linearization of a record's ancestors (self excluded),
        each entry spelled in `record`'s own type parameters.

        Pre-resolved parents in `record.parents` are fed to c3_linearize along
        with each parent's already-computed mro_ancestors, restated through
        the parent edge by `compose(parent_type, parent_info, entries)`:
        `H[W](G[list[W]])` stores `G[list[W]]`, so `K(H[int32])` stores
        `G[list[int32]]`. A builtin base (`dict`) is a base like any other.

        Callers are responsible for storing the result on record_info.mro_ancestors
        and for surfacing C3LinearizationError as a user-facing diagnostic.
        """
        def ancestors_of(p: TpyType) -> list[TpyType]:
            parent_info = self.get_record_for_type(p) if isinstance(p, NominalType) else None
            return ([] if parent_info is None
                    else compose(p, parent_info, list(parent_info.mro_ancestors)))
        return c3_over_parents(record.parents, ancestors_of)

    def detect_diamond(self, record: RecordInfo) -> Optional[tuple[str, str, str]]:
        """Return (shared_ancestor_name, first_parent_name, second_parent_name) if a
        diamond is present in record's base hierarchy, else None.

        A diamond exists when some type is reachable from more than one of record's
        direct parents. Non-virtual C++ MI would duplicate the shared subobject, so
        D22 rejects diamonds and directs users to @dynamic for runtime polymorphism.
        """
        if len(record.parents) < 2:
            return None
        ancestries: list[list[TpyType]] = []
        for p in record.parents:
            ancestry: list[TpyType] = [p]
            p_info = self.get_record_for_type(p) if isinstance(p, NominalType) else None
            if p_info is not None:
                ancestry.extend(p_info.mro_ancestors)
            ancestries.append(ancestry)

        def _type_label(t: TpyType) -> str:
            return t.name if isinstance(t, NominalType) else str(t)

        for i in range(len(ancestries)):
            for j in range(i + 1, len(ancestries)):
                for anc in ancestries[i]:
                    for other in ancestries[j]:
                        if same_base_type(anc, other):
                            return (
                                _type_label(anc),
                                _type_label(record.parents[i]),
                                _type_label(record.parents[j]),
                            )
        return None

    def ancestor_entry(self, record: RecordInfo, target: 'TpyType'
                       ) -> 'tuple[int, TpyType] | None':
        """Where `target`'s class sits in `record`'s MRO: its distance (0 for
        `record` itself, 1 for the first ancestor) and its entry spelled in
        `record`'s own type parameters. Every class counts, a builtin base
        (`dict`) or a user record alike. None when `record` is no
        `target`."""
        if not isinstance(target, NominalType) or target.is_protocol:
            return None
        owner = record_owner(record)
        if same_class(owner, target):
            return 0, owner
        for i, (anc_type, _) in enumerate(self.iter_mro_entries(record)):
            # Parent references recorded pre-qname-mint may be bare; `target`
            # may be qname-bearing (see `same_class`).
            if same_class(anc_type, target):
                return i + 1, anc_type
        return None

    def _ancestor_hit(self, child: 'TpyType', target: 'TpyType'
                      ) -> 'tuple[int, NominalType] | None':
        if isinstance(child, LiteralType):
            # A Literal's values are instances of its base's class.
            child = child.base_type
        if not isinstance(child, NominalType) or child.is_protocol:
            return None
        if not isinstance(target, NominalType) or target.is_protocol:
            return None
        if same_class(child, target):
            return 0, child
        record = self.get_record_for_type(child)
        if record is None:
            return None
        hit = self.ancestor_entry(record, target)
        if hit is None:
            return None
        distance, entry = hit
        if record.type_params and child.type_args:
            entry = substitute_type_params_structural(
                entry, dict(zip(record.type_params, child.type_args)))
        assert isinstance(entry, NominalType)
        return distance, entry

    def ancestor_instance(self, child: 'TpyType', target: 'TpyType'
                          ) -> 'NominalType | None':
        """The instantiation of `target`'s class among `child`'s ancestors
        (`child` included), `child`'s type arguments substituted in:
        `Sub[str, int32]` under `class Sub[K, V](dict[K, V])` answers
        `dict[str, int32]` for `dict`. None when `child` is no `target`.
        The one is-a relation: subclassing, isinstance and class patterns
        read it."""
        hit = self._ancestor_hit(child, target)
        return hit[1] if hit is not None else None

    def _instance_distance(self, child: 'TpyType', target: 'TpyType') -> int | None:
        # A bare `target` names its class at any type arguments.
        hit = self._ancestor_hit(child, target)
        if hit is None:
            return None
        distance, inst = hit
        assert isinstance(target, NominalType)
        if target.type_args and inst.type_args != target.type_args:
            return None
        return distance

    def is_subclass_of(self, child: 'TpyType', parent: 'TpyType') -> bool:
        """Check if child is a strict subclass of parent (`ancestor_instance`).
        Returns False for child == parent; use `is_subclass_of_or_equal`
        when same-type should count.
        """
        return self.subclass_distance(child, parent) is not None

    def subclass_distance(self, child: 'TpyType', parent: 'TpyType') -> int | None:
        """How far `parent` is from `child` in `child`'s MRO (1 for the
        first ancestor), or None when `child` is no strict subclass of it."""
        distance = self._instance_distance(child, parent)
        return distance if distance else None

    def is_subclass_of_or_equal(self, child: 'TpyType', parent: 'TpyType') -> bool:
        """True if child is parent or a subclass of parent. Mirrors Python's
        `isinstance(x, type(x)) is True` and `issubclass(T, T) is True`."""
        return child == parent or self._instance_distance(child, parent) is not None

    def is_subclass_of_record(self, child: RecordInfo, parent: RecordInfo) -> bool:
        """Check if child record inherits from parent (by record identity)."""
        for rec in self.iter_ancestor_records(child):
            if rec is parent:
                return True
        return False

    def init_owner(self, record: RecordInfo) -> RecordInfo | None:
        """The nearest class in `record`'s MRO, `record` included, that
        defines `__init__` itself -- the initializer Python runs for
        `record(...)` and for a `super().__init__(...)` that names `record`."""
        for anc in (record, *self.iter_ancestor_records(record)):
            if anc.defines_own_init:
                return anc
        return None

    def inherits_template_init(self, record: RecordInfo) -> bool:
        """Whether `record` runs an ancestor's `@cpp_template` `__init__` (a
        builtin base's: `class A(list[int32])` with no `__init__`), which
        builds the base VALUE rather than running a C++ constructor."""
        owner = self.init_owner(record)
        return (owner is not None and owner is not record
                and any(fi.cpp_template
                        for fi in owner.get_method_overloads("__init__")))

    def base_init_duty(self, child: RecordInfo, base: TpyType) -> BaseInitDuty:
        """What `child`'s `__init__` (a hand-written one, or one a macro
        synthesized) owes direct base `base` when it does not call the
        base's initializer -- one rule for single- and multi-base classes."""
        if not isinstance(base, NominalType) or base.is_protocol:
            return BaseInitDuty.NONE
        rec = self.get_record_for_type(base)
        if rec is None:
            return BaseInitDuty.NONE
        if not self.is_struct_base(child, rec):
            # A return exception's `Exception` base builds no C++ subobject,
            # but its `__init__` owes the call like any exception subclass's:
            # the call is what sets the message (`base_init_sets_message`).
            return BaseInitDuty.CALL
        # Skipping a builtin container's initializer is no divergence: CPython
        # has already built the empty container in `__new__`, as C++ does.
        if rec.builtin_type_key is not None:
            return BaseInitDuty.NONE
        if self.init_owner(rec) is not None:
            return BaseInitDuty.CALL
        return BaseInitDuty.DEFAULT

    def base_init_sets_message(self, child: RecordInfo,
                               base: 'TpyType | None') -> bool:
        """Whether a parent-initializer call from `child` that initializes
        direct base `base` builds no C++ base and instead initializes the
        class's own `message` field from its argument: a return exception's
        call to `Exception.__init__` (see `is_struct_base`)."""
        if base is None:
            return False
        rec = self.get_record_for_type(base)
        return rec is not None and not self.is_struct_base(child, rec)

    def base_init_message_arg(self, child: RecordInfo,
                              call: 'TpyMethodCall') -> 'TpyExpr | None':
        """The argument an analyzed parent-initializer `call` from `child`
        initializes the class's own `message` field from
        (`base_init_sets_message`), or None when the call builds a C++ base
        or passes nothing, leaving the field to its default. A keyword or
        `**` argument counts as the message, so a caller that cannot render
        one rejects it rather than dropping it."""
        return self.parent_init_message_arg(
            child, call.base_init_direct_base, call.args, call.kwargs,
            call.double_star_unpack)

    def parent_init_message_arg(self, child: RecordInfo,
                                base: 'TpyType | None',
                                args: 'Sequence[TpyExpr]',
                                kwargs: 'dict[str, TpyExpr]',
                                double_star: 'TpyExpr | None'
                                ) -> 'TpyExpr | None':
        """`base_init_message_arg` for a call initializing direct base
        `base` with these arguments (the receiver not among them)."""
        if not self.base_init_sets_message(child, base):
            return None
        if args:
            return args[0]
        if kwargs:
            return next(iter(kwargs.values()))
        return double_star

    def init_overloads(self, record: RecordInfo) -> list['FunctionInfo']:
        """The overloads of `init_owner(record)`'s `__init__`; empty when no
        class in `record`'s MRO defines one."""
        owner = self.init_owner(record)
        return owner.get_method_overloads("__init__") if owner is not None else []

    def mro_method_definer(self, record: RecordInfo, method: str, *,
                           own: bool = True
                           ) -> 'tuple[TpyType | None, RecordInfo] | None':
        """The class whose own method table defines `method` for a call
        naming `record`: `record` itself (its type None) unless `own` is
        off, else the first ancestor in its MRO, with its MRO entry --
        inherited methods do not count, matching Python's `__dict__` walk.
        None when no class does."""
        return method_definer_in_mro(record, method,
                                     self.get_record_for_type, own=own)

    def truth_definer(self, record: RecordInfo
                      ) -> 'tuple[str, RecordInfo, NominalType] | None':
        """The dunder Python's truth test of a `record` value calls
        (`__bool__` anywhere in the MRO, else `__len__`), the class
        defining it and that class's MRO entry, spelled in `record`'s own
        type parameters; None when no class defines either. A class
        defines the name as CPython's type lookup sees it: a method, a
        property or a class-level value (a non-callable one raises when
        tested); an instance field annotated without a value is not
        one."""
        def defines(r: RecordInfo, name: str) -> bool:
            return (bool(r.get_method_overloads(name)) or name in r.properties
                    or name in r.class_constants
                    or any(f.name == name and f.default_expr is not None
                           for f in r.fields))

        for method in ("__bool__", "__len__"):
            found: 'tuple[TpyType | None, RecordInfo] | None' = (
                (None, record) if defines(record, method) else next(
                    ((t, a) for t, a in self.iter_mro_entries(record)
                     if defines(a, method)), None))
            if found is not None:
                anc_type, definer = found
                if anc_type is None:
                    anc_type = record_self_type(record)
                assert isinstance(anc_type, NominalType)
                return method, definer, anc_type
        return None

    def mro_holds_binding(self, record: RecordInfo) -> bool:
        return any(is_binding_record(r) for r in (
            record, *(a for _, a in self.iter_mro_entries(record))))

    def answers_str_or_repr(self, record: RecordInfo) -> bool:
        """Whether the `__str__` or `__repr__` the MRO resolves for `record`
        is one its C++ answers as a member (what `::tpy::__str__` calls):
        its own, a TPy ancestor's, or a native base's `__repr__` free
        function, which the record forwards to. A native member such as
        BaseException's `__str__` is not one."""
        if record.declares_str_or_repr():
            return True
        for name in ("__str__", "__repr__"):
            found = self.mro_method_definer(record, name)
            if found is None:
                continue
            anc = found[1]
            if not anc.is_native or (name == "__repr__" and any(
                    fi.native_function
                    for fi in anc.get_method_overloads(name))):
                return True
        return False

    def method_owner(self, record: RecordInfo, method: str) -> RecordInfo:
        """The class whose own table defines `method` for a call naming
        `record` (`mro_method_definer`), `record` itself when none does."""
        found = self.mro_method_definer(record, method)
        return found[1] if found is not None else record

    def inherited_variants(self, record: RecordInfo,
                           ) -> dict[str, tuple[RecordInfo, 'FunctionInfo']]:
        """The variants of a set `record` inherits, by C++ name, with the
        class declaring each, where a call through `record` still reaches
        them: a set `record` or a class between redefines is hidden whole,
        so its names are free again."""
        return {
            fi.variant_cpp_name: (owner, fi)
            for owner in self.iter_ancestor_records(record)
            for name, infos in owner.methods.items()
            if self.method_owner(record, name) is owner
            for fi in infos if fi.variant_cpp_name is not None}

    def iter_mro_entries(self, record: RecordInfo, *, reverse: bool = False,
                         fields_only: bool = False,
                         ) -> Iterator[tuple['TpyType', RecordInfo]]:
        """Each entry of `record`'s MRO (`record` excluded) that resolves to
        a record -- builtin bases included -- spelled in `record`'s own type
        parameters, with its RecordInfo: nearest first, or root first with
        `reverse` (a base-first field layout). `fields_only`: only the
        ancestors whose fields `record` has (`is_struct_base`)."""
        seq = reversed(record.mro_ancestors) if reverse else record.mro_ancestors
        for anc_type in seq:
            anc = self.get_record_for_type(anc_type)
            if anc is not None and (not fields_only
                                    or self.is_struct_base(record, anc)):
                yield anc_type, anc

    def init_direct_base(self, child: RecordInfo, target: RecordInfo) -> 'TpyType | None':
        """The direct base of `child`, as `child` spells it, whose constructor
        runs the initializer a parent-initializer call naming `target` runs:
        `target` itself, or the first base above it whose nearest `__init__`
        is `target`'s -- C++ cannot construct a non-direct base, and such a
        base inherits that constructor. None when no direct base does."""
        owner = self.init_owner(target)
        for parent in child.parents:
            if not isinstance(parent, NominalType):
                continue
            rec = self.get_record_for_type(parent)
            if (rec is not None
                    and (rec is target or self.is_subclass_of_record(rec, target))
                    and self.init_owner(rec) is owner):
                return parent
        return None

    def super_target(self, child: RecordInfo, method: str) -> 'TpyType | None':
        """The class `super().<method>()` in `child` dispatches to: the sole
        parent of a single-base class, else the first MRO ancestor whose own
        method table defines `method` (`mro_method_definer`). None when there
        is no such class."""
        if len(child.parents) < 2:
            return child.parents[0] if child.parents else None
        found = self.mro_method_definer(child, method, own=False)
        return found[0] if found is not None else None

    def super_init_direct_base(self, child: RecordInfo) -> 'TpyType | None':
        """The direct base a `super().__init__(...)` in `child` initializes."""
        target_type = self.super_target(child, "__init__")
        target = (self.get_record_for_type(target_type)
                  if target_type is not None else None)
        return self.init_direct_base(child, target) if target is not None else None

    def ctor_overloads(self, record: RecordInfo) -> list['FunctionInfo']:
        """The `__init__` overloads `record(...)` constructs against: its own,
        else -- when it inherits its initializer -- the owner's full group.
        The inherited `init_params` copy mirrors only the owner's FIRST
        overload, while the emitted struct's `using Base::Base` inherits every
        base ctor, so construction resolves against the whole group."""
        own = record.get_method_overloads("__init__")
        if own or record.inherits_init_from is None:
            return own
        return self.init_overloads(record)

    def get_method_overloads_with_parents(
        self, record: RecordInfo, method_name: str,
    ) -> list['FunctionInfo']:
        """Look up method overloads on a record, walking the MRO.

        Returns the first match found (own methods take precedence over inherited).
        Does NOT apply type substitution for generic parents -- callers that need
        substitution should use ProtocolChecker.lookup_record_method_overloads.
        """
        return (self.method_owner(record, method_name)
                .get_method_overloads(method_name))

    def get_record_for_type(self, tpy_type: 'TpyType') -> Optional[RecordInfo]:
        """Unified lookup for any type's RecordInfo.

        Qname-first when the NominalType carries one, so cross-module
        references never collide with a locally-shadowed short name.
        Falls back to short-name lookup if the qname misses -- bare
        placeholder NominalTypes (no qname) and records registered only
        under a short alias still resolve.
        """
        if isinstance(tpy_type, NominalType) and tpy_type.is_record:
            qname = tpy_type._module_qname
            if qname:
                result = self._user_qname_index.get(qname) or self._qname_index.get(qname)
                if result is not None:
                    return result
                # Not indexed yet (registration order): the short-name entry
                # counts only when it is that class.
                result = self.records.get(tpy_type.name)
                return result if result is not None and result.qualified_name() == qname else None
            return self.records.get(tpy_type.name)
        qname = tpy_type.qualified_name()
        if qname:
            return self._qname_index.get(qname)
        return None

    def is_instance_of(self, tpy_type: 'TpyType', record: RecordInfo) -> bool:
        """`tpy_type` is a `record` instance at any type arguments
        (`Box[str]` under `Box`), a subclass's included -- by the record's
        identity (`ancestor_instance`), never by its short name."""
        return self.ancestor_instance(tpy_type, record_owner(record)) is not None

    def receiver_record(self, tpy_type: 'TpyType') -> Optional[RecordInfo]:
        """The record whose methods and properties a receiver of `tpy_type`
        resolves against: `get_record_for_type`, except that an enum answers
        its companion record. Only method / property lookup reads it -- an
        enum is never a record to the storage and lowering gates."""
        einfo = _enum_info_of(tpy_type)
        if einfo is not None:
            return einfo.companion
        return self.get_record_for_type(tpy_type)

    def protocol_for_type(self, tpy_type: 'TpyType') -> Optional[ProtocolInfo]:
        """The protocol a NominalType names, by its qualified name; a parser
        placeholder without one resolves through this module's binding (the
        protocol twin of `get_record_for_type`)."""
        if not isinstance(tpy_type, NominalType):
            return None
        if tpy_type._module_qname:
            return _protocol_info_of(tpy_type)
        return self.scan_by_short_name(tpy_type.name)

    def scan_by_short_name(self, name: str) -> Optional[ProtocolInfo]:
        """Resolve a module-local short name (or import alias) to a
        ProtocolInfo.

        Intended for callers that only have a bare string (parent-protocol
        names in `TpyProtocol.parent_protocols`, `except`-clause exception
        types, `isinstance(x, T)` second-arg TpyName, compile-time
        protocol-name lookups in codegen). Callers that already have a
        `NominalType` should go through `protocol_info_of(typ)` instead,
        which is qname-keyed via the TypeDef registry.

        The authoritative payload store is `TypeDef.protocol`; this table
        only exists to translate names that haven't yet been resolved
        against the current module's imports.
        """
        return self._protocols_by_local_name.get(name)

    def get_enum(self, name: str) -> Optional['NominalType']:
        return self.enums.get(name)

    def find_enum_by_qname(self, qname: str) -> Optional['NominalType']:
        """Find an enum NominalType by qualified name (e.g. 'colors.Color').

        Routes through the declaring module's own `ModuleInfo.enums` dict so a
        cross-module reference resolves even when the bare-name `self.enums`
        slot holds an unrelated local enum of the same canonical name; mirrors
        `find_record_by_qname`'s module-dict + short-name fallback tail. No
        dedicated qname index is needed -- a local enum always wins its own
        bare slot, so the short-name fallback answers current-module refs
        (whose `ModuleInfo` isn't in `self.modules` yet), and only with the
        enum whose qname this is.
        """
        if "." in qname:
            module_name, short = qname.rsplit(".", 1)
            mod = self.modules.get(module_name)
            if mod is not None and short in mod.enums:
                return mod.enums[short]
            # Only the enum that IS this qname: a dotted path (`Outer.Kind`)
            # must not land on an unrelated enum sharing the short name.
            local = self.enums.get(short)
            if local is not None and local.qualified_name() == qname:
                return local
            return None
        return self.enums.get(qname)

    def is_known_type(self, name: str) -> bool:
        """Check if a name refers to a known type."""
        if name in self._fundamental_types:
            return True
        if name in self.records or name in self._protocols_by_local_name or name in self.enums:
            return True
        # Check the TypeDef registry for builtin types defined in .py stubs.
        # `td.type_factory is not None` matches the old factory-table membership
        # check: only factory-registered qnames count as "known" here.
        from tpyc.type_def_registry import get_type_def
        for module_name in ("builtins", "tpy"):
            td = get_type_def(f"{module_name}.{name}")
            if td is not None and td.type_factory is not None:
                return True
        return False


def record_owner(info: RecordInfo) -> NominalType:
    """The one spelling of a record's type in an identity (a field's
    declaring owner, a base, a callee's receiver, a body's `self`), so the
    facts a base's own bodies publish and the ones a subclass publishes for
    the same member compare equal."""
    return NominalType(info.name, _module_qname=info.qualified_name())



def record_self_type(info: RecordInfo) -> NominalType:
    """`record_owner` at the record's own type parameters: the type a
    value of the record has inside its own class (`Box[T]`)."""
    if not info.type_params:
        return record_owner(info)
    kinds = info.type_param_kinds
    return NominalType(info.name, type_args=tuple(
        TypeParamRef(name=p, kind=kinds[i] if i < len(kinds)
                     else TypeParamKind.TYPE)
        for i, p in enumerate(info.type_params)),
        _module_qname=info.qualified_name())


def record_construction_fields(record: RecordInfo, resolve: Callable[[NominalType], RecordInfo | None]
                               ) -> list[tuple[RecordInfo, FieldInfo]]:
    """Every field `record`'s C++ struct contains, with its declaring
    record, in the order C++ constructs them: each struct base in
    `parents` order (recursively, each resolved by `resolve`), then the
    record's own fields in emitted member order. The enumeration behind
    THIR's record layouts (MIR reads the same fields of a hierarchy it
    models, nearest record first: `scalar_leaves.chain_fields`); it takes
    the base resolution as an input. Differs from
    `get_all_fields` for a multi-base record, whose reversed-MRO walk lists
    the last base's fields first."""
    result: list[tuple[RecordInfo, FieldInfo]] = []
    for parent in record.parents:
        if not isinstance(parent, NominalType):
            continue
        base = resolve(parent)
        if base is not None and TypeRegistry.is_struct_base(record, base):
            result.extend(record_construction_fields(base, resolve))
    result.extend((record, f) for f in record.emitted_fields())
    return result


def protocol_getitem_key(protocol: 'NominalType') -> 'tuple[str, TpyType] | None':
    """The name and type (at `protocol`'s type args) of the key parameter of
    `protocol`'s one-key `__getitem__` (any further parameter defaulted);
    None when it declares none."""
    found = _protocol_getitem(protocol)
    if found is None or not found[0].params:
        return None
    sig, info = found
    defaults = sig.param_defaults
    if len(sig.params) > 1 and (
            not defaults or any(d is None for d in defaults[1:])):
        return None
    name, key = sig.params[0][0], sig.params[0][1]
    if info.type_params and protocol.type_args:
        key = settled_substitution(key, substitute_types_unsettled(
            key, dict(zip(info.type_params, protocol.type_args))))
    return name, key
