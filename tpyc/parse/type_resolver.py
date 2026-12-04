"""
TypeResolver -- name-to-TpyType resolution for parser-emitted TypeRefNodes.

Lives under `parse/` because it is a parser-internal concern: it binds
the names the walker emits to concrete `TpyType` values, using live
parser state (registry, imports, local_defs, ...) via a back-reference
to its owning `Parser`.  Parse-time callers (@builtin_decorator stubs,
nested defs, type-param bounds, macro fragments) invoke `resolve()`
directly.  The module-level walker `parse.resolve_refs.resolve_refs`
calls it once per annotation site after the parser finishes.

The 9 attributes and 2 methods read off the back-reference are
documented in the `TypeResolver` class docstring -- that coupling stays
intra-package (parser + resolver evolve together) and does not surface
in sema.
"""
from __future__ import annotations
import ast
from contextlib import contextmanager
from typing import TYPE_CHECKING, Callable, Iterator

from ..typesys import (
    TpyType, NominalType, AliasRef, PtrType, OwnType, ReadonlyType, AutoReadonlyType,
    AutoOwnType, InteriorMutableType, FinalType, ClassVarType, OptionalType, VoidType, NoneType, UnionType, TupleType,
    CallableType, make_union, make_fn_type,
    SendType, SyncType, make_send_marker, make_sync_marker, MarkerAssertionError,
    TypeParamRef, TypeParamKind, TypeHole, LiteralType, LiteralTag,
    contains_hole, hole_needs_value_message,
    INT32, VOID, NONE, STR, STRING, STRVIEW, CHAR, BYTES, BYTEARRAY, BYTESVIEW,
    BOOL, FLOAT, FLOAT32, BIGINT, SELF, BASIC_SLICE, SLICE, ANY, AnyType,
    ALL_FIXED_INTS,
    substitute_type_params_structural, TypeAliasInfo,
)
from .. import qnames
from ..compilation_context import get_current_compiler
from ..facts import FactError
from ..type_def_registry import (
    TypeDef, get_type_def, find_factory_by_simple_name, find_factory_in_module,
)
from .nodes import (
    ParseError, ResolutionFailure, SourceLocation,
    TpyTypeRef, TpyUnionRef, TpyCallableRef, TpyLiteralRef, ResolverInputNode,
    TpyResolvedRef, WrittenAnnotation,
)
from .imports import _IMPLICIT_MODULES, EvalKind, ReexportStop
from ..symbol_binding import ModuleTables, SymbolKind, resolve_type_path

if TYPE_CHECKING:
    from .parser import Parser
    from ..typesys import ProtocolInfo
    from ..import_order import ReaderView


# Map of fixed-int type names to their singleton instances.  Used by
# the resolver for bare-name lookup and by sema's field-default inferrer
# (`analyzer._infer_field_type_from_default`).  Parser-side callers that
# only need name membership use a local `_FIXED_INT_NAMES` frozenset
# instead of pulling in the singleton values.
_FIXED_INT_MAP: dict[str, TpyType] = {str(t): t for t in ALL_FIXED_INTS}

# The argument the walker gives a bare `Final` / `ClassVar`: the hole its
# value fills. The `:` keeps it apart from any name the source can spell,
# a user's `class _` included.
BARE_WRAPPER_HOLE = "typing:_"


def _compilation_default_int() -> TpyType:
    """The annotation `DefaultInt`: this compilation's `--default-int`. A parse
    outside a compilation (unit tests) reads the CLI default."""
    compiler = get_current_compiler()
    return compiler.default_int_type if compiler is not None else INT32


def _refloat_markers(
    inner: TpyType, build: Callable[[TpyType], TpyType], loc: SourceLocation,
) -> TpyType:
    """Build a readonly/Own wrapper over `inner`, floating any Send/Sync
    markers back outside it (canonical order: markers outermost), e.g.
    readonly[Send[T]] -> Send[readonly[T]]."""
    has_send = has_sync = False
    base = inner
    while isinstance(base, (SendType, SyncType)):
        has_send = has_send or isinstance(base, SendType)
        has_sync = has_sync or isinstance(base, SyncType)
        base = base.wrapped
    result = build(base)
    try:
        if has_sync:
            result = make_sync_marker(result)
        if has_send:
            result = make_send_marker(result)
    except MarkerAssertionError as e:
        raise ParseError(str(e), loc=loc)
    return result


def _is_ptr_shaped(t: TpyType) -> bool:
    """True when `t` already lowers to `T*` -- a `Ptr[T]` or a readonly-wrapped
    `Ptr[T]`. Wrapping such a type in `Optional[...]` / `| None` is redundant
    because `Ptr[T]` is already nullable. Used by the resolver to warn at the
    user's spelling site, before `OptionalType.__new__` collapses the wrapper.
    """
    if isinstance(t, PtrType):
        return True
    if isinstance(t, ReadonlyType) and isinstance(t.wrapped, PtrType):
        return True
    return False


class TypeResolver:
    """Resolves TypeRefNode -> TpyType using live parser state.

    Holds a back-reference to its owning `Parser` and reads ten
    parser attributes each call so container growth during parse --
    and per-parse re-assignment of mutable containers at the top of
    each `parse()` -- stays visible:

        registry, _imports, _type_param_scope, _module_class_names,
        _module_type_alias_names, _live_type_aliases,
        _reverse_module_aliases, _nested_type_scope, _local_defs,
        _bare_module_imports

    Plus two parser-owned helpers that FragmentParser can override
    for lenient macro-fragment parsing:

        _resolve_type_name(name)
        _raise_unresolved_import_error(name, node=None, *, loc=None)

    The coupling is intra-package (parser + resolver evolve together);
    no sema code reaches through here.
    """

    def __init__(self, parser: 'Parser'):
        self._parser = parser
        # Active alias-body context: set by sema's alias pass while resolving
        # the RHS of `type X = ...`; consulted by `_resolve_registered_type`
        # so same-body self-references (e.g. `list[X]` inside X's RHS)
        # produce a NominalType(name) placeholder rather than an "Unknown
        # type" error.  Recursive calls inside resolve() inherit this naturally.
        self._pending_alias: str | None = None
        # Aliases an assignment alias being resolved cannot see yet: CPython
        # evaluates its body at once, before the aliases declared after it.
        self._hidden_aliases: frozenset[str] = frozenset()
        # The aliases the module being resolved declares (`resolve_refs`).
        self.local_alias_names: frozenset[str] = frozenset()
        # Set by `attach_module_tables`.
        self._module_tables = None
        # Set by `canonicalize_import_table`: where an imported name's
        # chain ends, for a dotted module member no import entry holds.
        self._defining_lookup: 'Callable[[str, str], tuple[str, str] | ReexportStop | None] | None' = None
        self._current_module: str | None = None
        # Set by `attach_import_order`: the peers still being imported
        # while this module runs. `_eval_kind` is when CPython evaluates
        # the position being resolved (`evaluated`).
        self._import_view: ReaderView | None = None
        self._eval_kind = EvalKind.LAZY
        # The wrappers whose argument may be a hole, set by `admit_holes`
        # for a declaration whose value fills it.
        self._holes_admitted: frozenset[str] = frozenset()
        # Whether a `_` anywhere in the annotation is a hole its
        # declaration's value fills (`admit_holes`), and the position a
        # `_` is refused at otherwise (`hole_position`).
        self._free_holes = False
        self._hole_position = "this position"
        self._next_hole_id = 0
        # While a declaration's annotation is resolved (`resolve_declared`):
        # each `_` it holds with its hole, and the warnings it gives, kept
        # back for the resolve once its value fills it.
        self._hole_sites: list[tuple[TpyTypeRef, TypeHole]] | None = None
        self._warning_sink: list[tuple[str, SourceLocation | None]] | None = None
        # Whether a Send / Sync assertion is taken as holding, for a
        # filled annotation resolved before the records are solved.
        self._assume_markers = False

    @property
    def registry(self):
        """Expose the parser's TypeRegistry so sema can register resolved
        aliases / read bookkeeping without reaching through `_parser`."""
        return self._parser.registry

    def canonicalize_import_table(
        self,
        lookup: 'Callable[[str, str], tuple[str, str] | ReexportStop | None]',
    ) -> None:
        """Canonicalize the parser's import table to (defining_module, name).

        Called by the compiler between parse and sema so subsequent
        `resolve()` calls see defining-module tuples for re-exported
        symbols and can mint authoritative `_module_qname` on the first
        pass.
        """
        self._defining_lookup = lookup
        self._parser._imports.canonicalize_name_index(lookup)

    def refresh_module_aliases(self) -> None:
        """Rebuild the reverse-alias cache from the current module_aliases.

        Called by the compiler after promoting `from pkg import submod` to
        a full submodule import (which appends to ``ast.module_aliases``);
        the parser builds the reverse map once at parse time, so post-parse
        promotions need an explicit refresh to stay visible to qualified-name
        lookup.
        """
        self._parser._reverse_module_aliases = {
            alias: canonical
            for canonical, alias in self._parser._module_aliases.items()
        }

    def index_imported_name(
        self, local_name: str, source_module: str, original_name: str,
    ) -> None:
        """Add a `(source_module, original_name)` entry to the parser's
        name index for `local_name` if not already present.

        Called by `Compiler._expand_star_imports_for_module` after
        compile-time star-import expansion so the parser-level
        `resolve_refs` pass sees star-imported names when resolving
        type annotations.
        """
        self._parser._imports.index_imported_name(
            local_name, source_module, original_name)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def parse_type_ref(self, type_string: str) -> ResolverInputNode:
        """Parse a type-expression string into a resolver input node, ready
        for `resolve()`. Wraps the parser's annotation walker so callers (e.g.
        the `--explain-send` CLI) don't reach into parser internals."""
        node = ast.parse(type_string, mode="eval").body
        return self._parser._parse_type_ref(node, type_param_scope={})

    def resolve(
        self, ref: ResolverInputNode,
        type_param_scope: dict[str, TypeParamKind] | None = None,
        *, pending_alias: str | None = None,
        is_type_arg: bool = False,
    ) -> TpyType:
        """Resolve a parser-walker-emitted type reference to a TpyType.

        Accepts `ResolverInputNode` (the four walker outputs: TpyTypeRef,
        TpyUnionRef, TpyCallableRef, TpyLiteralRef).  `TpyInferFromDefaultRef`
        is deliberately *not* a valid input -- it's a field-storage marker
        that sema catches explicitly in its field loop and never routes
        through the resolver.

        `pending_alias`, when set (typically by sema's alias pass), enables
        same-body self-ref placeholder behaviour for recursive aliases like
        `type JsonValue = str | list[JsonValue]`.  It is saved on the
        resolver for the duration of this call so recursive re-entries
        inherit the context, and restored on exit.

        `is_type_arg=True` flips bare `None` resolution from `VoidType`
        (the function-return-shape singleton) to `NoneType` (the value-
        carrying unit type, lowered to `std::monostate`). True at every
        annotation slot except the function-return slot (resolved via
        `resolve_refs._resolve_return_slot`); union members and Optional/
        Final/ClassVar inners also stay False so VoidType-marker semantics
        (Union/Optional collapse, redundant `Any | None`) survive. The
        flag name is historical and worth renaming to `is_value_position`
        if/when this materializes as a THIR-level mark.
        """
        if pending_alias is not None:
            prev = self._pending_alias
            self._pending_alias = pending_alias
            try:
                return self._resolve_ref(ref, type_param_scope, is_type_arg=is_type_arg)
            finally:
                self._pending_alias = prev
        return self._resolve_ref(ref, type_param_scope, is_type_arg=is_type_arg)

    def resolve_lenient(
        self, ref: ResolverInputNode,
        type_param_scope: dict[str, TypeParamKind] | None = None,
        *, is_type_arg: bool = False,
    ) -> TpyType:
        """Resolve like `resolve()` but, on a name-resolution failure for a
        bare `TpyTypeRef`, construct a `NominalType(name, args)` placeholder
        instead of raising. Used by FragmentParser so macro fragments can
        reference symbols not visible to the fragment-level resolver --
        sema re-resolves them in the final context.

        Failure identification is structural via the `ResolutionFailure`
        subclass (raised only at the three bare/dotted/generic
        unknown-name sites). Structural errors (Own-in-union, Callable
        arity, etc.) surface as plain `ParseError` and still propagate.
        Non-`TpyTypeRef` inputs are not leniency targets -- they delegate
        to `resolve()` unchanged; a `TpyResolvedRef` is a type already and
        never fails.
        """
        try:
            return self.resolve(ref, type_param_scope, is_type_arg=is_type_arg)
        except ResolutionFailure:
            if not isinstance(ref, TpyTypeRef):
                raise
            resolved_args: tuple = tuple(
                a if isinstance(a, int)
                else self.resolve_lenient(a, type_param_scope, is_type_arg=True)
                for a in ref.args
            )
            return NominalType(ref.name, resolved_args)

    def _resolve_ref(
        self, ref: ResolverInputNode,
        type_param_scope: dict[str, TypeParamKind] | None,
        *, is_type_arg: bool = False,
    ) -> TpyType:
        """Internal resolver.  Recursive calls to `self.resolve(...)` without
        `pending_alias` re-enter the public method, which skips the
        save/restore and forwards straight here.

        `is_type_arg` see `resolve()` docstring -- forwarded into the
        bare-`None` branch and into `_resolve_primitive_type`.
        """
        if isinstance(ref, TpyResolvedRef):
            # The type a filled `_` stands as, read as its spelling would be
            # in this slot: `None` in a return slot is no value.
            if isinstance(ref.type, NoneType) and not is_type_arg:
                return VOID
            return ref.type
        if self._holes_admitted and not (
                isinstance(ref, TpyTypeRef) and ref.args
                and ref.name in ("typing:Final", "typing:ClassVar")):
            # A hole is admitted only as a `Final` / `ClassVar` argument.
            admitted, self._holes_admitted = self._holes_admitted, frozenset()
            try:
                return self._resolve_ref(ref, type_param_scope,
                                         is_type_arg=is_type_arg)
            finally:
                self._holes_admitted = admitted
        parser = self._parser
        if type_param_scope is None:
            type_param_scope = parser._type_param_scope

        # Union
        if isinstance(ref, TpyUnionRef):
            # Union members keep VoidType marker semantics (collapse to
            # Optional, redundant-Any check, Ptr-already-nullable warning).
            # If the outer context is a type-arg slot, the union as a whole
            # is still the type at that slot, not each member individually.
            parsed = [self.resolve(m, type_param_scope) for m in ref.members]
            non_none = [t for t in parsed if not isinstance(t, VoidType)]
            # Any is the universal supertype -- combining it with None or
            # any other type is redundant.
            for t in parsed:
                if isinstance(t, AnyType):
                    has_none = any(isinstance(p, VoidType) for p in parsed)
                    if has_none:
                        raise ParseError(
                            "Any | None is redundant -- Any already accepts None",
                            loc=ref.loc,
                        )
                    if len(parsed) > 1:
                        raise ParseError(
                            "Any | T is redundant -- Any is the universal supertype",
                            loc=ref.loc,
                        )
            if len(non_none) > 1:
                for t in non_none:
                    if isinstance(t, OwnType):
                        unwrapped = [
                            p.wrapped if isinstance(p, OwnType) else p for p in non_none
                        ]
                        raise ParseError(
                            f"Own[{t.wrapped}] cannot be a union member. "
                            f"Use Own[...] around the whole union instead: "
                            f"Own[{' | '.join(str(u) for u in unwrapped)}]",
                            loc=ref.loc,
                        )
            readonly_count = sum(1 for t in parsed if isinstance(t, ReadonlyType))
            non_none_count = sum(1 for t in parsed if not isinstance(t, VoidType))
            if readonly_count > 0 and readonly_count < non_none_count:
                raise ParseError(
                    "Cannot mix readonly and non-readonly types in a union",
                    loc=ref.loc,
                )
            # Redundant `Ptr[T] | None` (upstream #17). `Ptr[T]` is already
            # nullable and the collapse rule erases the wrapper; warn at the
            # user's spelling site so the redundant form doesn't drift back in.
            if non_none_count == 1 and any(isinstance(t, VoidType) for t in parsed):
                non_none = next(t for t in parsed if not isinstance(t, VoidType))
                if _is_ptr_shaped(non_none):
                    self._warn(
                        f"`{non_none} | None` is redundant -- `{non_none}` is "
                        f"already nullable; drop the `| None`",
                        ref.loc,
                    )
            if readonly_count > 0:
                unwrapped = [
                    t.wrapped if isinstance(t, ReadonlyType) else t for t in parsed
                ]
                return ReadonlyType(make_union(*unwrapped))
            # Readonly sits on a union as a whole, so the marker that applies
            # it does too: `auto_readonly[V] | None` is `auto_readonly[V | None]`.
            if non_none_count and all(isinstance(t, (AutoReadonlyType, VoidType))
                                      for t in parsed):
                return AutoReadonlyType(make_union(*(
                    t.wrapped if isinstance(t, AutoReadonlyType) else t
                    for t in parsed)))
            return make_union(*parsed)

        # Callable / Fn
        if isinstance(ref, TpyCallableRef):
            param_types = tuple(
                self.resolve(p, type_param_scope, is_type_arg=True) for p in ref.params
            )
            return_type = self.resolve(ref.return_type, type_param_scope)
            if ref.kind == "Fn":
                return make_fn_type(param_types, return_type)
            return CallableType(param_types, return_type)

        # Literal
        if isinstance(ref, TpyLiteralRef):
            tag = ref.values[0].tag
            base_type = {
                LiteralTag.STR: STR, LiteralTag.INT: INT32, LiteralTag.BOOL: BOOL,
            }[tag]
            return LiteralType(base_type, ref.values)

        # TpyTypeRef
        assert isinstance(ref, TpyTypeRef), f"Unknown ref kind: {type(ref).__name__}"
        name = ref.name
        if "." in name and self._import_view is not None:
            self._note_import_time_read(name, ref)

        # "None" (void) -- emitted by walker for ast.Constant(None)
        if name == "None" and not ref.args:
            return NONE if is_type_arg else VOID

        # Structural wrappers (canonical `mod:Name` names set by the walker
        # only when the source name actually resolved to the expected module).
        # The `:` separator avoids any collision with raw user-source names
        # (including dotted forms like "typing.Optional" written without
        # `import typing`), so raw-name TpyTypeRefs fall through to the
        # generic path where the resolver's unresolved-name error fires.
        if ref.args and name in (
            "tpy:Ptr", "tpy:Own", "tpy:readonly", "tpy:auto_readonly",
            "tpy:auto_own", "tpy:unsafe_interior_mutable", "tpy:Send", "tpy:Sync",
            "typing:Optional", "typing:Final", "typing:ClassVar",
        ):
            inner_arg = ref.args[0]
            assert not isinstance(inner_arg, int), \
                f"structural wrapper {name} cannot take int arg"
            # Own/Ptr/readonly/auto_*/Send/Sync are value-bearing slots
            # (Own[None] etc. must produce NoneType). Optional/Final/ClassVar
            # keep the outer context: Optional preserves the union-marker
            # semantics, Final/ClassVar are annotation modifiers at whatever
            # depth they appear.
            inner_is_type_arg = name in (
                "tpy:Ptr", "tpy:Own", "tpy:readonly",
                "tpy:auto_readonly", "tpy:auto_own", "tpy:unsafe_interior_mutable",
                "tpy:Send", "tpy:Sync",
            ) or is_type_arg
            if name in ("typing:Final", "typing:ClassVar"):
                inner = self._constant_wrapper_inner(
                    name, inner_arg, ref.loc, type_param_scope,
                    inner_is_type_arg)
            else:
                inner = self.resolve(
                    inner_arg, type_param_scope, is_type_arg=inner_is_type_arg,
                )
            if name in ("tpy:Send", "tpy:Sync"):
                try:
                    if name == "tpy:Send":
                        return make_send_marker(
                            inner, assume_holds=self._assume_markers)
                    return make_sync_marker(
                        inner, assume_holds=self._assume_markers)
                except MarkerAssertionError as e:
                    raise ParseError(str(e), loc=ref.loc)
            if name == "tpy:Ptr":
                if isinstance(inner, ReadonlyType):
                    return PtrType(inner.wrapped, is_readonly=True)
                return PtrType(inner)
            if name == "tpy:Own":
                if isinstance(inner, AnyType):
                    raise ParseError(
                        "Own[Any] is redundant -- Any is already owning",
                        loc=ref.loc,
                    )
                return _refloat_markers(inner, OwnType, ref.loc)
            if name == "tpy:readonly":
                return _refloat_markers(inner, ReadonlyType, ref.loc)
            if name == "tpy:auto_readonly":
                return AutoReadonlyType(inner)
            if name == "tpy:auto_own":
                return AutoOwnType(inner)
            if name == "tpy:unsafe_interior_mutable":
                return InteriorMutableType(inner)
            if name == "typing:Optional":
                if isinstance(inner, AnyType):
                    raise ParseError(
                        "Optional[Any] is redundant -- Any already accepts None",
                        loc=ref.loc,
                    )
                if _is_ptr_shaped(inner):
                    self._warn(
                        f"`Optional[{inner}]` is redundant -- `{inner}` is "
                        f"already nullable; use `{inner}` directly",
                        ref.loc,
                    )
                # As for `auto_readonly[X] | None`: the marker sits on the
                # Optional as a whole.
                if isinstance(inner, AutoReadonlyType):
                    return AutoReadonlyType(OptionalType(inner.wrapped))
                return OptionalType(inner)
            if name == "typing:Final":
                return FinalType(inner)
            if name == "typing:ClassVar":
                return ClassVarType(inner)

        # tuple
        if name == "builtins:tuple" and ref.args:
            elements = tuple(
                self.resolve(a, type_param_scope, is_type_arg=True)
                for a in ref.args if not isinstance(a, int)
            )
            return TupleType(elements)

        # Bare name (no args)
        if not ref.args:
            # Type param scope
            if type_param_scope and name in type_param_scope:
                kind = type_param_scope[name]
                return TypeParamRef(name, kind=kind)

            # Dotted: a module member (`m.X`, `pkg.sub.mod.X`) or a type
            # path through classes (`m.Outer.Inner`, `Outer.Kind`).
            if "." in name:
                resolved_q = self._module_member(name)
                if resolved_q:
                    primitive = self._resolve_primitive_type(
                        *resolved_q, loc=ref.loc, is_type_arg=is_type_arg)
                    if primitive is not None:
                        return primitive
                path_type = self.type_path(name, ref, type_param_scope)
                if path_type is not None:
                    return path_type
                if resolved_q:
                    self._refuse_value_import(name, resolved_q, ref)
                    registered = self._resolve_registered_type(
                        resolved_q[1], loc=ref.loc, resolved=resolved_q,
                        spelled=name)
                    if registered is not None:
                        return self._upgrade_from_type_def(
                            registered, resolved_q, loc=ref.loc)
                # Helpful error for unimported implicit module
                self._raise_unresolved_qualified_error_str(name, ref.loc)
                raise ResolutionFailure(
                    f"Unsupported qualified type: {name}", loc=ref.loc,
                )

            # Bare name resolution
            resolved = parser._resolve_type_name(name)
            self._refuse_value_import(name, resolved, ref)
            if resolved:
                primitive = self._resolve_primitive_type(
                    *resolved, loc=ref.loc, is_type_arg=is_type_arg)
                if primitive is not None:
                    return primitive
            resolved_name = resolved[1] if resolved else name
            registered = self._resolve_registered_type(
                resolved_name, loc=ref.loc, resolved=resolved, spelled=name)
            if (name == "_" and resolved is not None
                    and not self._imports_type(name, *resolved)
                    and registered == NominalType(resolved_name)):
                # An imported `_` that binds no type: the annotation spells
                # `_`, which the source name would not tell the reader.
                raise ResolutionFailure("Unknown type: _", loc=ref.loc)
            if registered is not None:
                # Mint _module_qname for cross-module user refs.  The
                # builtin path handles type-factory-backed names (list,
                # Array, ...); the canonical-import path covers user
                # records / protocols / enums imported from other
                # modules -- `canonicalize_import_table` has already
                # rewritten the tuple to point at the defining module,
                # so `{module}.{original}` is the authoritative qname.
                # For canonical protocols we also upgrade is_protocol /
                # is_dynamic_protocol from `TypeDef.protocol` (the dep
                # module's sema has already attached it).
                if (resolved and isinstance(registered, NominalType)
                        and not registered._module_qname):
                    module, original = resolved
                    candidate_qname = f"{module}.{original}"
                    candidate_td = get_type_def(candidate_qname)
                    is_builtin = (
                        parser.registry.get_builtin_type_key(registered.name) is not None
                        or (candidate_td is not None and candidate_td.type_factory is not None)
                    )
                    if is_builtin or parser._imports.is_canonical(name):
                        is_protocol = registered.is_protocol
                        is_dynamic_protocol = registered.is_dynamic_protocol
                        if candidate_td is not None and candidate_td.protocol is not None:
                            proto = candidate_td.protocol
                            if proto.type_params:
                                # Match sema block-3's original error class so
                                # diag.txt formats as `file:line: error: ...`
                                # (ParseError would go through the `Parse
                                # error: ...` CLI path instead).
                                from ..diagnostics import SemanticError
                                raise SemanticError(
                                    f"Generic protocol '{registered.name}' requires type arguments: "
                                    f"{registered.name}[{', '.join(proto.type_params)}]",
                                    loc=ref.loc,
                                )
                            is_protocol = True
                            is_dynamic_protocol = proto.is_dynamic
                        registered = NominalType(
                            registered.name, registered.type_args,
                            is_protocol, candidate_qname, is_dynamic_protocol,
                        )
                return registered
            if self.spells_hole(name):
                return self._hole(ref)
            raise ResolutionFailure(f"Unknown type: {name}", loc=ref.loc)

        # Generic form (name + args) -- bare or dotted

        # Self-reference inside the body of the alias currently being
        # resolved (`type Tree[T] = T | list[Tree[T]]` -- the inner
        # `Tree[T]`).  The alias isn't yet registered, so the normal
        # lookup path would fail.  Emit an `AliasRef` placeholder so
        # `_contains_self_reference` detects it and tags the alias
        # recursive.  Resolve and carry the `[...]` args (restoring the
        # "Unknown type" diagnostic for malformed args like
        # `list[Tree[Undefined]]`) and arity-check against the alias's
        # declared params; the same-args identity rule is enforced later
        # by the recursive-union validator.
        if self._pending_alias is not None and name == self._pending_alias:
            expected = len(type_param_scope) if type_param_scope else 0
            actual = len(ref.args)
            if actual != expected:
                raise ResolutionFailure(
                    f"Recursive alias '{name}' self-reference takes "
                    f"{expected} type argument{'s' if expected != 1 else ''}, "
                    f"got {actual}",
                    loc=ref.loc,
                )
            resolved_args = tuple(
                a if isinstance(a, int)
                else self.resolve(a, type_param_scope, is_type_arg=True)
                for a in ref.args
            )
            return AliasRef(
                name, module=parser._public_module(), args=resolved_args)

        if "." in name:
            resolved = self._module_member(name)
        else:
            resolved = parser._resolve_type_name(name)
        self._refuse_value_import(name, resolved, ref)

        resolved_container = resolved[1] if resolved else name

        # Reject naming a user_spellable=False builtin (e.g. the *args view
        # tpy.varargs) in an annotation. Its own @builtin_type stub is exempt:
        # there the type's local class is what resolves to the builtin qname, so
        # `name in _module_class_names` identifies the defining stub (a user's
        # own same-named class resolves to itself, never to the builtin qname).
        if resolved is not None:
            _resolved_td = get_type_def(f"{resolved[0]}.{resolved[1]}")
            if (_resolved_td is not None and not _resolved_td.user_spellable
                    and resolved[1] not in parser._module_class_names):
                raise ResolutionFailure(
                    f"'{resolved[1]}' is a compiler-internal type and cannot be "
                    f"used in annotations", loc=ref.loc)

        # Module-defined generic types (list, Array, Span, ...)
        if resolved_container and (td := find_factory_by_simple_name(resolved_container)):
            if not resolved and td.qname.startswith("tpy."):
                parser._raise_unresolved_import_error(name, loc=ref.loc)
            return self._resolve_generic_type_from_ref(
                ref, resolved_container, td, type_param_scope)

        # Imported generic from a module
        if resolved:
            source_module, original_name = resolved
            if td := find_factory_in_module(original_name, source_module):
                return self._resolve_generic_type_from_ref(
                    ref, resolved_container, td, type_param_scope)
        elif "." not in name and name:
            if import_source := parser._imports.get_import_source(name):
                source_module, original_name = import_source
                if td := find_factory_in_module(original_name, source_module):
                    return self._resolve_generic_type_from_ref(
                        ref, resolved_container, td, type_param_scope)

        # Qualified name with missing module import -- only for dotted subscripts
        # where qualified resolution failed.
        if "." in name and resolved is None:
            self._raise_unresolved_qualified_error_str(name, ref.loc)

        # User-defined generic protocols
        if user_protocol := self._named_protocol(resolved_container, resolved):
            if user_protocol.type_params:
                expected = len(user_protocol.type_params)
                if len(ref.args) != expected:
                    raise ParseError(
                        f"{resolved_container} requires exactly {expected} type parameters",
                        loc=ref.loc,
                    )
                type_args = tuple(
                    a if isinstance(a, int)
                    else self.resolve(a, type_param_scope, is_type_arg=True)
                    for a in ref.args
                )
                qname = (f"{user_protocol.module}.{resolved_container}"
                         if user_protocol.module else None)
                return NominalType(
                    resolved_container, type_args, is_protocol=True,
                    _module_qname=qname,
                    is_dynamic_protocol=user_protocol.is_dynamic,
                )

        # Generic type alias use site (`Pair[int]`).  Phase 1 of generic
        # recursive aliases (see docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md):
        # substitute non-recursive generic aliases at use sites; recursive
        # ones stay rejected for Phase 2.  Handle local, short-name-imported,
        # and dotted-qualified forms via one helper.
        alias_info = self._lookup_generic_alias_info(name, resolved_container, resolved)
        if alias_info is not None and alias_info.type_params:
            return self._resolve_generic_alias_use(
                ref, name, alias_info, type_param_scope, resolved,
            )

        # Unresolved bare (non-dotted) name -- helpful import hint
        if not resolved and "." not in name and name:
            parser._raise_unresolved_import_error(name, loc=ref.loc)
        if "." in name:
            path_type = self.type_path(name, ref, type_param_scope)
            if path_type is not None:
                return path_type
        if (resolved or parser.registry.get_record(resolved_container) is not None
                or resolved_container in parser._module_class_names):
            type_args = self._resolve_record_type_args_from_ref(
                ref, resolved_container, type_param_scope)
            canonical = "." not in name and parser._imports.is_canonical(name)
            qname = self._user_record_qname(
                resolved_container, resolved, canonical=canonical)
            # Upgrade is_protocol / is_dynamic_protocol for cross-module
            # canonical protocol refs via TypeDef.protocol (replaces the
            # old sema block-3 substitution).
            is_protocol = False
            is_dynamic_protocol = False
            if canonical and qname:
                td = get_type_def(qname)
                if td is not None and td.protocol is not None:
                    is_protocol = True
                    is_dynamic_protocol = td.protocol.is_dynamic
            return NominalType(
                resolved_container, type_args, is_protocol,
                qname, is_dynamic_protocol,
            )

        raise ResolutionFailure(f"Unknown generic type: {name}", loc=ref.loc)

    def _lookup_generic_alias_info(
        self, name: str, resolved_container: str,
        resolved: 'tuple[str, str] | None',
    ) -> TypeAliasInfo | None:
        """Find a generic alias's TypeAliasInfo across local + imported forms.

        Handles:
        - Local: `type Pair[T] = ...` in the current module.
        - Imported short name: `from lib_a import Pair` then `Pair[int]`.
        - Dotted qualified: `lib_a.Pair[int]` (resolved is the
          (source_module, original_name) tuple).

        Returns None if the name isn't a registered alias anywhere; the
        caller then continues with the record / unknown-name fallback.
        """
        parser = self._parser
        # Cross-module: the source module's ModuleInfo holds the
        # original-named alias, for both short-name imports
        # (`resolved == (source_module, original_name)`) and dotted
        # qualification; a local alias of the same short name is not it.
        if resolved is not None:
            source_module, original_name = resolved
            mod_info = parser.registry.modules.get(source_module)
            if mod_info is not None and mod_info.type_aliases:
                return mod_info.type_aliases.get(original_name)
            return None
        if name in self._hidden_aliases:
            return None
        return parser.registry.get_type_alias_info(name)

    def _resolve_generic_alias_use(
        self, ref: 'TpyTypeRef', use_name: str, alias_info: 'TypeAliasInfo',
        type_param_scope: 'dict[str, TypeParamKind] | None',
        resolved: 'tuple[str, str] | None',
    ) -> TpyType:
        """Expand a use of a generic type alias at the use site.

        Two outcomes:
        - Non-recursive aliases (`type Pair[T] = tuple[T, T]`): build
          `{T_i: arg_i}` and apply structural substitution to the body.
          The alias name disappears from the type tree downstream.
        - Recursive aliases (`type Tree[T] = T | list[Tree[T]]`): emit an
          `AliasRef(name, args)` placeholder (parse-resolve runs against a
          separate registry and cannot mint the semantic
          `RecursiveAliasInstanceType`). Sema's finalize pass converts it
          using the sema-registry alias_info. See
          docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md.

        `use_name` is the use-site spelling (`"T2"`, `"Tree"`, or dotted
        `"treelib.Tree"`); `resolved` is the `(source_module, original_name)`
        of a cross-module reference (None for a local alias). The emitted
        `AliasRef` carries the *local* short spelling -- the key that
        `imported_type_alias_info` / `native_cpp_names` are registered under in
        sema -- so an aliased import (`from m import Tree as T2`) resolves under
        `T2`, not the original `Tree`."""
        local_name = use_name.rsplit(".", 1)[-1] if "." in use_name else use_name
        expected = len(alias_info.type_params)
        actual = len(ref.args)
        if actual != expected:
            raise ResolutionFailure(
                f"Type alias '{local_name}' takes {expected} type "
                f"argument{'s' if expected != 1 else ''}, got {actual}",
                loc=ref.loc,
            )
        # Resolve each type arg.  int args (Array's N slot) shouldn't
        # appear here -- v1 aliases reject int-kind type params at parse
        # time -- but pass them through unchanged for forward compatibility.
        resolved_args: list[TpyType | int] = []
        for arg in ref.args:
            if isinstance(arg, int):
                resolved_args.append(arg)
            else:
                resolved_args.append(
                    self.resolve(arg, type_param_scope, is_type_arg=True)
                )
        if alias_info.is_recursive:
            # A qualified reference (`treelib.Tree[int]`) stamps the *defining*
            # module so sema's finalize resolves it against that module's alias
            # table directly -- collision-proof when the current module also has
            # a local/imported alias of the same short name. Bare references
            # (local, `from m import Tree`, `... as T2`) keep the current module
            # and resolve through `imported_type_alias_info` / the local
            # registry, both keyed by `local_name`.
            defining_module = (
                resolved[0] if ("." in use_name and resolved is not None)
                else self._parser._public_module()
            )
            return AliasRef(
                local_name, module=defining_module,
                args=tuple(resolved_args),
            )
        subst: dict[str, TpyType] = {}
        for tp_name, arg in zip(alias_info.type_params, resolved_args):
            if isinstance(arg, TpyType):
                subst[tp_name] = arg
        return substitute_type_params_structural(alias_info.body, subst)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _upgrade_from_type_def(
        self, registered: TpyType, resolved: tuple[str, str],
        *, loc: SourceLocation | None = None,
    ) -> TpyType:
        """Mint `_module_qname` / upgrade protocol flags on a qualified
        (`typing.Sized`) or canonical bare-name resolution using the
        resolved `(module, name)` tuple's `TypeDef`.

        Only NominalTypes without a qname are upgraded.  For TypeDefs
        carrying a ProtocolInfo payload, `is_protocol` /
        `is_dynamic_protocol` are also upgraded, and a bare generic
        protocol raises `SemanticError` (with `loc` attached so the
        diagnostic formats as `file:line: error: ...`).  Enum-registered
        NominalTypes come back from `_resolve_registered_type` already
        qname-bearing and fall through unchanged.
        """
        if not isinstance(registered, NominalType) or registered._module_qname:
            return registered
        module, original = resolved
        candidate_qname = f"{module}.{original}"
        td = get_type_def(candidate_qname)
        if td is None:
            return registered
        if td.protocol is None and td.record is None and td.enum is None \
                and td.type_factory is None:
            return registered
        is_protocol = registered.is_protocol
        is_dynamic_protocol = registered.is_dynamic_protocol
        if td.protocol is not None:
            if td.protocol.type_params and not registered.type_args:
                from ..diagnostics import SemanticError
                raise SemanticError(
                    f"Generic protocol '{registered.name}' requires type arguments: "
                    f"{registered.name}[{', '.join(td.protocol.type_params)}]",
                    loc=loc,
                )
            is_protocol = True
            is_dynamic_protocol = td.protocol.is_dynamic
        return NominalType(
            registered.name, registered.type_args,
            is_protocol, candidate_qname, is_dynamic_protocol,
        )

    def _user_record_qname(
        self, container: str, resolved: tuple[str, str] | None,
        *, canonical: bool = False,
    ) -> str | None:
        """Mint `_module_qname` for a user-record reference.

        Cross-module refs use the canonicalized import tuple when
        `canonical=True`; same-module refs pull from
        `parser.registry.get_record().module`.  Returns None when
        neither source supplies a module (bare placeholders that later
        passes will resolve) or the tuple is not canonicalized.
        """
        rinfo = self._parser.registry.get_record(container)
        # @builtin_type-with-body records (no factory entry, e.g.
        # asyncio._executor.Task with @builtin_type("tpy.Task")) carry
        # their canonical qname in `builtin_type_key`. It wins over both
        # the canonical-import tuple and the defining-module form so
        # the resulting NominalType's _module_qname matches the static
        # TypeDef key regardless of how the type was imported.
        # `RecordInfo.qualified_name()` short-circuits on builtin_type_key.
        if rinfo is not None and rinfo.builtin_type_key:
            return rinfo.qualified_name()
        if resolved is not None and canonical:
            return f"{resolved[0]}.{resolved[1]}"
        if rinfo is not None and rinfo.module:
            return f"{rinfo.module}.{container}"
        return None

    def _resolve_primitive_type(
        self, module: str, original: str,
        node: ast.expr | None = None, *, loc: SourceLocation | None = None,
        is_type_arg: bool = False,
    ) -> TpyType | None:
        """Resolve a (module, original_name) pair to a primitive type.

        Returns the type if it's a directly-mapped primitive (int -> BIGINT, etc.),
        or None if it should fall through to registry lookups.
        Raises ParseError for names that can't be used as types (Protocol).
        Either `node` (ast-based) or `loc` (ref-based) may be passed for
        error reporting.
        """
        # The library's `DefaultInt`, not a user class of the same name.
        if (self._parser.registry.get_builtin_type_key(original)
                == qnames.DEFAULT_INT and module.split(".")[0] == "tpy"):
            return _compilation_default_int()
        if module == "builtins":
            if original == "int": return BIGINT
            elif original == "float": return FLOAT
            elif original == "bool": return BOOL
            elif original == "str": return STR
            elif original == "bytes": return BYTES
            elif original == "bytearray": return BYTEARRAY
            elif original == "basic_slice": return BASIC_SLICE
            elif original == "slice": return SLICE
            elif original == "None": return NONE if is_type_arg else VOID
            elif original == "type": return NominalType("type", _module_qname=qnames.TYPE)
            elif original == "tuple":
                raise ParseError("tuple requires type arguments: tuple[T1, T2, ...]", node, loc=loc)
        elif module == "tpy":
            if (fixed_int := _FIXED_INT_MAP.get(original)) is not None:
                return fixed_int
            elif original == "char":
                return CHAR
            elif original == "float32":
                return FLOAT32
            elif original == "String":
                return STRING
            elif original == "StrView":
                return STRVIEW
            elif original == "BytesView":
                return BYTESVIEW
            elif original == "basic_slice":
                return BASIC_SLICE
            elif original == "slice":
                return SLICE
        elif module == "typing":
            if original == "Self":
                return SELF
            elif original == "Any":
                return ANY
            elif original == "Protocol":
                raise ParseError("'Protocol' cannot be used as a type annotation", node, loc=loc)
        return None

    def _resolve_registered_type(
        self, name: str, node: ast.expr | None = None,
        *, resolved: tuple[str, str] | None = None,
        loc: SourceLocation | None = None,
        spelled: str | None = None,
    ) -> TpyType | None:
        """Look up a name in the type registry (protocols, aliases, records).

        Raises SemanticError for generic protocols used without type arguments
        (matches the cross-module canonical path in `_resolve_ref` so diag
        output is uniform), or ParseError for completely unknown names.
        Either `node` or `loc` may be passed for error reporting.
        """
        parser = self._parser
        # Self-reference in a recursive type alias (e.g. list[JsonValue] inside
        # the definition of JsonValue). Return an AliasRef placeholder that
        # survives inside container types and is detected by an
        # `isinstance(typ, AliasRef)` check rather than a name-set lookup.
        if self._pending_alias is not None and name == self._pending_alias:
            return AliasRef(name, module=parser._public_module())
        # Resolve short nested type names: Kind -> Message.Kind
        if name in parser._nested_type_scope:
            dotted = parser._nested_type_scope[name]
            if (enum_type := parser.registry.get_enum(dotted)) is not None:
                return enum_type
            if parser.registry.get_record(dotted) is not None:
                qname = self._user_record_qname(dotted, None)
                return NominalType(dotted, _module_qname=qname)
        if resolved is not None:
            # An import names what its defining module binds: a local
            # alias, enum or protocol sharing the short name is not it.
            imported = self._imported_type(name, resolved, loc=loc)
            if imported is not None:
                return imported
        elif (user_protocol := self._named_protocol(name, None)) is not None:
            if user_protocol.type_params:
                from ..diagnostics import SemanticError
                raise SemanticError(
                    f"Generic protocol '{name}' requires type arguments: "
                    f"{name}[{', '.join(user_protocol.type_params)}]",
                    loc=loc,
                )
            qname = f"{user_protocol.module}.{name}" if user_protocol.module else None
            return NominalType(
                name, is_protocol=True, _module_qname=qname,
                is_dynamic_protocol=user_protocol.is_dynamic,
            )
        elif (enum_type := parser.registry.get_enum(name)) is not None:
            return enum_type
        elif (alias_info := self._visible_alias(name, resolved, spelled)) is not None:
            if alias_info.type_params:
                # Bare reference to a generic alias -- mirror the protocol
                # arm above: require type arguments at the use site rather
                # than letting the body's TypeParamRefs leak into the
                # annotation.  See docs/GENERIC_RECURSIVE_ALIASES_DESIGN.md.
                from ..diagnostics import SemanticError
                raise SemanticError(
                    f"Generic type alias '{name}' requires type arguments: "
                    f"{name}[{', '.join(alias_info.type_params)}]",
                    loc=loc,
                )
            return alias_info.body
        else:
            parser._raise_unresolved_import_error(name, node, loc=loc)
        if (resolved or parser.registry.is_known_type(name)
                or name in parser._module_class_names
                or name in parser._module_type_alias_names):
            # Mint qname for user records. When the name came from a
            # canonicalized import tuple, that module is authoritative:
            # `get_record(name)` is keyed by short name, so two records
            # sharing a short name across modules collide and would mint the
            # same (wrong) qname for both. Same-module refs (no import tuple)
            # fall back to `rinfo.module`. Builtin-type stubs carry their
            # qname in `builtin_type_key`; leave them bare so the downstream
            # builtin-path minting (is_builtin gate) stays authoritative.
            info = (parser.registry.get_module(resolved[0])
                    if resolved is not None else None)
            rinfo = (info.records.get(resolved[1]) if info is not None
                     else parser.registry.get_record(name))
            if rinfo is not None and rinfo.module and not rinfo.builtin_type_key:
                module = resolved[0] if resolved is not None else rinfo.module
                return NominalType(name, _module_qname=f"{module}.{name}")
            return NominalType(name)
        return None

    def _visible_alias(
        self, name: str, resolved: tuple[str, str] | None,
        spelled: str | None = None,
    ) -> TypeAliasInfo | None:
        """The alias `name` denotes here. The registry's alias table is keyed
        by short name, so an alias this module declares must not answer for
        a name spelled through another module under a different name
        (`Item as Foreign`, `m.Item`): the import's module is authoritative,
        as for an enum or a record. An alias `hiding_aliases` hides is not
        declared yet."""
        if name in self._hidden_aliases:
            return None
        if (resolved is not None and resolved[0] != self._current_module
                and spelled is not None and spelled != resolved[1]
                and name in self.local_alias_names):
            return None
        return self._parser.registry.get_type_alias_info(name)

    def _imported_type(
        self, name: str, resolved: tuple[str, str],
        *, loc: SourceLocation | None,
    ) -> TpyType | None:
        """The `type` alias, protocol or enum `resolved`'s module binds
        `name` to, or None (a class, a recursive alias, or a name that
        module's tables do not hold yet), which the caller mints from
        `resolved` alone."""
        module, original = resolved
        info = self._parser.registry.get_module(module)
        # A recursive alias is expanded by sema through the import's own
        # table (`_resolve_imported_aliases`), not from its body here.
        if (info is not None and original in info.type_aliases
                and original not in info.recursive_union_names
                and not info.type_aliases[original].is_recursive):
            alias_info = info.type_aliases[original]
            if alias_info.type_params:
                from ..diagnostics import SemanticError
                raise SemanticError(
                    f"Generic type alias '{name}' requires type arguments: "
                    f"{name}[{', '.join(alias_info.type_params)}]",
                    loc=loc,
                )
            return alias_info.body
        if (user_protocol := self._named_protocol(name, resolved)) is not None:
            if user_protocol.type_params:
                from ..diagnostics import SemanticError
                raise SemanticError(
                    f"Generic protocol '{name}' requires type arguments: "
                    f"{name}[{', '.join(user_protocol.type_params)}]",
                    loc=loc,
                )
            qname = f"{user_protocol.module}.{name}" if user_protocol.module else None
            return NominalType(
                name, is_protocol=True, _module_qname=qname,
                is_dynamic_protocol=user_protocol.is_dynamic,
            )
        td = get_type_def(f"{module}.{original}")
        if ((info is not None and original in info.enums)
                or (td is not None and td.enum is not None)):
            return NominalType(name, _module_qname=f"{module}.{name}")
        return None

    def _named_protocol(
        self, name: str, resolved: tuple[str, str] | None,
    ) -> 'ProtocolInfo | None':
        """The protocol `name` denotes: the one `resolved`'s module binds
        when the name came through a module (`m.P`, `from m import P`), so
        a same-named protocol of this module never answers for it; else
        this module's binding."""
        if resolved is None:
            return self._parser.registry.scan_by_short_name(name)
        module, original = resolved
        td = get_type_def(f"{module}.{original}")
        if td is not None and td.protocol is not None:
            return td.protocol
        info = self._parser.registry.get_module(module)
        return info.protocols.get(original) if info is not None else None

    def module_head(self, local: str) -> str | None:
        """The module a dotted head names (`m`, an alias `mm`, `pkg.sub.mod`,
        a promoted `from pkg import submod`), or None when the head is not a
        bare-imported module or a module-level definition shadows it.
        `from X import ...` does NOT put the module name in scope."""
        parser = self._parser
        head = local.split(".", 1)[0]
        if head in parser._local_defs or head in parser._live_type_aliases:
            return None
        canonical = parser._reverse_module_aliases.get(local, local)
        imports = parser._imports.imports
        if imports is None or canonical not in imports:
            return None
        # None marks a whole-module import of a parser-keyword module; a
        # user module's bare import is an empty set listed in
        # `_bare_module_imports`.
        entry = imports[canonical]
        if entry is not None and not (
                isinstance(entry, set) and canonical in parser._bare_module_imports):
            return None
        return canonical

    def _module_member(self, dotted: str) -> tuple[str, str] | None:
        """`(module, attr)` when `dotted` is a module head plus ONE member
        (`m.X`, `pkg.sub.mod.X`), else None."""
        head, _, attr = dotted.rpartition(".")
        module = self.module_head(head) if head else None
        return (module, attr) if module is not None else None

    def _note_import_time_read(self, dotted: str, ref: TpyTypeRef) -> None:
        """Hand the import-time read of the named ref `dotted` to the
        import order (`attach_import_order`): the member of the longest
        prefix naming a module, the split `_type_path_head` resolves by."""
        assert self._import_view is not None
        kind = EvalKind.LAZY if ref.quoted else self._eval_kind
        if kind is EvalKind.LAZY:
            return
        parts = dotted.split(".")
        split = self._module_prefix(parts)
        if split is None:
            return
        k, module = split
        # An unaliased dotted head reads each submodule off its package.
        if ".".join(parts[:k]) == module:
            start, *names = parts[:k]
        else:
            start, names = module, []
        self._import_view.read(start, [*names, parts[k]], kind, ref.loc)

    def _module_prefix(self, parts: list[str]) -> tuple[int, str] | None:
        """`(k, module)` for the longest prefix `parts[:k]` naming a module
        (`module_head`), else None."""
        for k in range(len(parts) - 1, 0, -1):
            module = self.module_head(".".join(parts[:k]))
            if module is not None:
                return (k, module)
        return None

    def attach_import_order(self, view: 'ReaderView | None') -> None:
        """Give the resolver the peers still being imported while this
        module runs (`ImportOrder.reader`), or None when there are none."""
        self._import_view = view

    @contextmanager
    def admit_holes(self, *, class_body: bool, position: str | None
                    ) -> Iterator[None]:
        """Resolve the annotation of a declaration that may have a value:
        there a `Final` (and in a class body a `ClassVar`) may leave its
        type to it (`Final`, `Final[_]`, `ClassVar[Final[_]]`). A
        declaration that has none is refused where its initializer is
        required. `position` None says the declaration has a value, so a
        `_` anywhere in the annotation is a hole it fills; else it names
        the declaration, which refuses a `_`."""
        prev = self._holes_admitted
        self._holes_admitted = (
            frozenset({"typing:Final", "typing:ClassVar"}) if class_body
            else frozenset({"typing:Final"}))
        prev_free = self._free_holes
        self._free_holes = position is None
        try:
            if position is None:
                yield
            else:
                with self.hole_position(position):
                    yield
        finally:
            self._holes_admitted = prev
            self._free_holes = prev_free

    @contextmanager
    def hole_position(self, position: str) -> Iterator[None]:
        """Resolve a position no value comes with (`position`, with its
        article: "a parameter"): a `_` there is refused, naming it."""
        prev, prev_free = self._hole_position, self._free_holes
        self._hole_position, self._free_holes = position, False
        try:
            yield
        finally:
            self._hole_position, self._free_holes = prev, prev_free

    def _hole(self, ref: TpyTypeRef,
              kind: TypeParamKind = TypeParamKind.TYPE, *,
              loc: SourceLocation | None = None) -> TypeHole:
        """The `_` `ref`: a hole where its declaration's value fills it,
        refused elsewhere."""
        if not self._free_holes:
            raise ResolutionFailure(
                hole_needs_value_message(self._hole_position),
                loc=loc or ref.loc)
        return self._new_hole(ref, kind)

    def _constant_wrapper_inner(
        self, name: str, inner_arg: ResolverInputNode,
        loc: SourceLocation | None,
        type_param_scope: dict[str, TypeParamKind] | None,
        is_type_arg: bool,
    ) -> TpyType:
        """The type a `Final[...]` / `ClassVar[...]` wraps: a hole for its
        whole argument when that is `_` (not bound to a user name) or the
        bare spelling's, at a declaration `admit_holes` admits; the
        argument's type otherwise. Only the outermost wrapper (and the
        `Final` a `ClassVar` wraps) of the annotation is admitted."""
        admitted_set, self._holes_admitted = self._holes_admitted, frozenset()
        admitted = name in admitted_set
        try:
            if isinstance(inner_arg, TpyTypeRef) and not inner_arg.args:
                if inner_arg.name == BARE_WRAPPER_HOLE:
                    if not admitted:
                        bare = name.split(":", 1)[1]
                        where = ("module-level or class-body constant"
                                 if bare == "Final" else "class-body constant")
                        raise ParseError(
                            f"a bare '{bare}' takes its type from the value "
                            f"only on a {where}; write the type "
                            f"('{bare}[T]')", loc=loc)
                    return self._new_hole(inner_arg)
                if self.spells_hole(inner_arg.name):
                    try:
                        return self.resolve(inner_arg, type_param_scope,
                                            is_type_arg=is_type_arg)
                    except ResolutionFailure:
                        if not admitted:
                            raise
                    return self._new_hole(inner_arg)
            if (admitted and name == "typing:ClassVar"
                    and isinstance(inner_arg, TpyTypeRef)
                    and inner_arg.name == "typing:Final"):
                self._holes_admitted = admitted_set
            return self.resolve(inner_arg, type_param_scope,
                                is_type_arg=is_type_arg)
        finally:
            self._holes_admitted = admitted_set

    def _imports_type(self, local: str, module: str, original: str) -> bool:
        """Whether the import binding `local` (`original` of `module`) is a
        type of any kind (class, enum, protocol, `type` alias): a type of
        the same name elsewhere (a function `int32` beside the builtin
        class) is not what it names. The import canonicalization already
        followed the re-exports: to a class, enum or protocol's defining
        module, which that module's tables need not be visible here to
        confirm, or to a function or variable binding (`imports_value`)."""
        imports = self._parser._imports
        if imports.imports_value(local):
            return False
        if imports.is_canonical(local):
            return True
        info = self._parser.registry.get_module(module)
        return info is not None and any(
            original in table for table in (
                info.records, info.enums, info.protocols, info.type_aliases))

    def _refuse_value_import(self, name: str,
                             resolved: tuple[str, str] | None,
                             ref: TpyTypeRef) -> None:
        """Refuse the annotation name `name` when the import it resolves
        to (`resolved`) ends at a function or variable binding, which
        replaces any type of that name the chain imports before it. A
        dotted module member (`m.X`) is in no import entry, so its chain
        is looked up as an import's is."""
        if resolved is None:
            return
        if "." in name:
            value = (self._defining_lookup is not None
                     and self._defining_lookup(*resolved) is ReexportStop.VALUE)
        else:
            value = self._parser._imports.imports_value(name)
        if value:
            raise ResolutionFailure(f"Unknown type: {name}", loc=ref.loc)

    def spells_hole(self, name: str) -> bool:
        """Whether `name` is a `_` that leaves its type to the value: a `_`
        the module binds by a class, enum or `type` alias statement or by an
        import names what it binds; a value binding (`_ = f()`,
        `_: Final = 3`) or a function never makes it a type name."""
        parser = self._parser
        return (name == "_" and not parser._underscore_imported
                and name not in parser._module_class_names
                and name not in parser._module_type_alias_names)

    def _new_hole(self, ref: TpyTypeRef,
                  kind: TypeParamKind = TypeParamKind.TYPE) -> TypeHole:
        self._next_hole_id += 1
        hole = TypeHole(self._next_hole_id, kind)
        if self._hole_sites is not None:
            self._hole_sites.append((ref, hole))
        return hole

    def _warn(self, message: str, loc: SourceLocation | None) -> None:
        if self._warning_sink is not None:
            self._warning_sink.append((message, loc))
        else:
            self._parser._warn_at_loc(message, loc)

    def resolve_declared(
        self, ref: ResolverInputNode,
        type_param_scope: dict[str, TypeParamKind] | None, *,
        class_body: bool, position: str | None,
    ) -> tuple[TpyType, WrittenAnnotation | None]:
        """Resolve the annotation of a declaration (`admit_holes`), with
        its written form when it spells a `_`. An annotation whose type
        holds a hole the value fills is diagnosed once, as the spelled
        one, where it is resolved again filled (`resolve_written`): the
        warnings it gives here are dropped. One whose every `_` an alias
        dropped is not resolved again, and warns here. An error raises as
        for any annotation; one about a part holding a `_` cannot arise,
        no rule answering on a hole."""
        if type_param_scope is None:
            type_param_scope = self._parser._type_param_scope
        sites: list[tuple[TpyTypeRef, TypeHole]] = []
        warnings: list[tuple[str, SourceLocation | None]] = []
        prev = self._hole_sites, self._warning_sink
        self._hole_sites, self._warning_sink = sites, warnings
        try:
            with self.admit_holes(class_body=class_body, position=position):
                typ = self.resolve(ref, type_param_scope, is_type_arg=True)
        finally:
            self._hole_sites, self._warning_sink = prev
        if not contains_hole(typ):
            for message, loc in warnings:
                self._warn(message, loc)
        if sites:
            return typ, WrittenAnnotation(ref, dict(type_param_scope or {}),
                                          class_body, tuple(sites))
        return typ, None

    def resolve_written(
        self, written: WrittenAnnotation,
        fills: dict[int, TpyType | int], *, assume_markers: bool = False,
    ) -> tuple[TpyType, list[tuple[str, SourceLocation | None]]]:
        """`written` resolved again, as written, with each `_` replaced in
        its slot by the type (an int at an `Array` length) its value
        filled it with (`fills`, by hole id): every construction rule
        meets it as it meets the spelled annotation, with its texts.
        Returns the type and the warnings it gives; an error raises.
        `assume_markers` takes a Send / Sync assertion as holding."""
        # A hole an alias expansion dropped (`First[_, _]` with
        # `type First[A, B] = A`) was filled by nothing; resolved again it
        # is dropped again.
        by_ref = [(site, fills[hole.hole_id]) for site, hole in written.holes
                  if hole.hole_id in fills]

        def fill(ref: ResolverInputNode | int) -> ResolverInputNode | int:
            if isinstance(ref, int):
                return ref
            for site, value in by_ref:
                if site is ref:
                    if isinstance(value, int):
                        return value
                    if (isinstance(value, TypeParamRef)
                            and value.kind == TypeParamKind.INT):
                        # An integer parameter is spelled by its name, as
                        # the written twin (`Array[int32, N]`) is.
                        return TpyTypeRef(value.name, (), ref.loc)
                    return TpyResolvedRef(value, ref.loc)
            if isinstance(ref, TpyTypeRef) and ref.args:
                return TpyTypeRef(ref.name, tuple(fill(a) for a in ref.args),
                                  ref.loc, ref.quoted)
            if isinstance(ref, TpyUnionRef):
                return TpyUnionRef(tuple(fill(m) for m in ref.members),
                                   ref.loc)
            if isinstance(ref, TpyCallableRef):
                return TpyCallableRef(ref.kind,
                                      tuple(fill(p) for p in ref.params),
                                      fill(ref.return_type), ref.loc)
            return ref

        filled = fill(written.ref)
        assert not isinstance(filled, int)
        warnings: list[tuple[str, SourceLocation | None]] = []
        prev = (self._warning_sink, self._assume_markers, self._import_view)
        # The import-time reads were noted where it was first resolved.
        self._warning_sink, self._assume_markers, self._import_view = (
            warnings, assume_markers, None)
        try:
            with self.admit_holes(class_body=written.class_body,
                                  position=None):
                typ = self.resolve(filled, dict(written.scope),
                                   is_type_arg=True)
        finally:
            (self._warning_sink, self._assume_markers,
             self._import_view) = prev
        return typ, warnings

    @contextmanager
    def hiding_aliases(self, names: frozenset[str]) -> Iterator[None]:
        """Resolve as though the aliases `names` were not declared yet."""
        prev, self._hidden_aliases = self._hidden_aliases, names
        try:
            yield
        finally:
            self._hidden_aliases = prev

    @contextmanager
    def evaluated(self, kind: EvalKind) -> Iterator[None]:
        """Resolve the refs of a position CPython evaluates as `kind`."""
        prev, self._eval_kind = self._eval_kind, kind
        try:
            yield
        finally:
            self._eval_kind = prev

    def attach_module_tables(self, modules: ModuleTables, current_module: str) -> None:
        """Give the resolver the workspace's per-module attribute tables
        (`modules.get_module(name).module_attributes`), which type paths
        through classes walk, and the name of the module being resolved.
        The compiler attaches them before `resolve_refs`: the tables are
        filled by then, the sema registry's ModuleInfo is not."""
        self._module_tables = modules
        self._current_module = current_module

    def _type_path_head(self, parts: list[str]) -> tuple[str, str, list[str]] | None:
        """Split a dotted type path at its head: the longest prefix naming
        a module, else a class of this module or a from-imported name.
        Returns `(start_module, first_name, members)` for
        `resolve_type_path`."""
        split = self._module_prefix(parts)
        if split is not None:
            k, module = split
            return (module, parts[k], parts[k + 1:])
        parser = self._parser
        head = parts[0]
        if head in parser._module_class_names:
            return (self._current_module, head, parts[1:])
        resolved = parser._resolve_type_name(head)
        if resolved is not None:
            return (resolved[0], resolved[1], parts[1:])
        return None

    def type_path(
        self, dotted: str, ref: 'TpyTypeRef | None' = None,
        type_param_scope: dict[str, TypeParamKind] | None = None,
    ) -> TpyType | None:
        """The class or enum a dotted path names (`m.Outer.Inner`,
        `pkg.sub.mod.Color`, `Outer.Kind` through a local or from-imported
        `Outer`), with `ref`'s type arguments, or None."""
        if self._module_tables is None:
            return None
        head = self._type_path_head(dotted.split("."))
        if head is None:
            return None
        bd = resolve_type_path(self._module_tables, *head)
        if bd is None:
            return None
        # The module being resolved has not registered yet, so its
        # skeletons still carry its file name; the parser knows the public
        # name (`__main__` for the entry point).
        local = bd.defining_module == self._current_module
        public = self._parser._public_module() if local else None
        if bd.kind == SymbolKind.ENUM:
            if ref is not None and ref.args:
                return None
            if local:
                return NominalType(
                    bd.canonical_name, _module_qname=f"{public}.{bd.canonical_name}")
            return bd.info
        info = bd.info
        type_args = (self._resolve_record_type_args_from_ref(
            ref, bd.canonical_name, type_param_scope) if ref is not None else ())
        return NominalType(
            bd.canonical_name, type_args,
            _module_qname=f"{public or info.module}.{bd.canonical_name}")

    def _raise_unresolved_qualified_error_str(
        self, dotted: str, loc: SourceLocation | None,
    ) -> None:
        """Loc-based variant of _raise_unresolved_qualified_error for a
        dotted name like 'mod.attr'. Only fires for 2-level dotted names
        (mirrors the original which dispatches on ast.Attribute with a
        Name base)."""
        parts = dotted.split(".")
        if len(parts) == 2:
            mod, attr = parts
            canonical = self._parser._reverse_module_aliases.get(mod, mod)
            if canonical in _IMPLICIT_MODULES:
                raise ParseError(
                    f"'{dotted}' requires: import {canonical}", loc=loc,
                )

    def _resolve_generic_type_from_ref(
        self, ref: TpyTypeRef, name: str, type_def: TypeDef,
        type_param_scope: dict[str, TypeParamKind] | None,
    ) -> TpyType:
        """Resolve a generic reference (name + args) using a TypeDef factory."""
        param_kinds = type_def.param_kinds
        expected_count = len(param_kinds)

        if len(ref.args) != expected_count:
            raise ParseError(
                f"{name} requires exactly {expected_count} type parameters",
                loc=ref.loc,
            )

        parsed_args: list[TpyType | int] = []
        for i, (arg, kind) in enumerate(zip(ref.args, param_kinds)):
            if kind == TypeParamKind.TYPE:
                assert not isinstance(arg, int), f"type slot {i} got int literal"
                parsed_args.append(
                    self.resolve(arg, type_param_scope, is_type_arg=True))
            elif kind == TypeParamKind.INT:
                if isinstance(arg, int):
                    parsed_args.append(arg)
                elif (isinstance(arg, TpyTypeRef) and type_param_scope
                      and arg.name in type_param_scope):
                    param_name = arg.name
                    param_kind = type_param_scope[param_name]
                    if param_kind == TypeParamKind.INT:
                        parsed_args.append(
                            TypeParamRef(param_name, kind=TypeParamKind.INT))
                    else:
                        raise ParseError(
                            f"{name} parameter {i + 1} requires an integer, "
                            f"got type parameter '{param_name}'",
                            loc=ref.loc,
                        )
                elif (isinstance(arg, TpyTypeRef)
                      and self.spells_hole(arg.name) and not arg.args):
                    parsed_args.append(self._hole(arg, TypeParamKind.INT,
                                                  loc=arg.loc or ref.loc))
                else:
                    raise ParseError(
                        f"{name} parameter {i + 1} must be an integer literal or int type parameter",
                        loc=ref.loc,
                    )

        assert type_def.type_factory is not None
        try:
            return type_def.type_factory(*parsed_args)
        except (ParseError, FactError):
            raise
        except Exception as e:
            raise ParseError(f"Failed to construct type {name}: {e}", loc=ref.loc) from e

    def _resolve_record_type_args_from_ref(
        self, ref: TpyTypeRef, name: str,
        type_param_scope: dict[str, TypeParamKind] | None,
    ) -> tuple[TpyType | int, ...]:
        """Resolve record type arguments (type-args for a user record generic)."""
        type_args: list[TpyType | int] = []
        for arg in ref.args:
            if isinstance(arg, int):
                type_args.append(arg)
            elif (isinstance(arg, TpyTypeRef) and type_param_scope
                  and arg.name in type_param_scope):
                kind = type_param_scope[arg.name]
                type_args.append(TypeParamRef(arg.name, kind=kind))
            else:
                type_args.append(
                    self.resolve(arg, type_param_scope, is_type_arg=True))
        return tuple(type_args)
