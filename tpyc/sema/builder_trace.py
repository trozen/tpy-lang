"""Builder-trace macro expansion sub-pass.

Expansion runs in the expansion step of an import component's close
(``SemanticAnalyzer.expand_bodies``): the module-level statements first,
then every record-method and free-function body, those an earlier
expansion emitted included, before any body is analyzed, so synthesized
records / functions are first-class module declarations. Detects @builder_macro constructor calls, walks the
body linearly, dispatches builder methods to user handlers, and splices
synthesized declarations + a rewritten call site back into the body.
See docs/MACRO_DESIGN.md (Phase 7) for the design.

Phase A (current): the happy path -- ctor, methods, terminal -- without
the full v1 hard-error rules around tracked-symbol misuse, conditionals,
loops, or multiple terminals. Those land in phase B.
"""
from __future__ import annotations

import itertools

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Iterable

from ..parse.nodes import (
    TpyCall, TpyMethodCall, TpyExprStmt, TpyVarDecl,
    TpyName, TpyStmt, TpyExpr, TpyFunction, TpyRecord, TpyLambda,
    TpyNestedDef, TpyTupleUnpack,
    TpyStrLiteral, TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral,
    TpyNoneLiteral, TpyUnaryOp, LinkedDefHandedOver,
    check_handover, fresh_def, handover_copy, unshare,
)
from ..typesys import (
    FieldInfo, NominalType, OwnType, TpyType, VOID, STR, STRVIEW, BOOL, BIGINT,
    FLOAT, FLOAT32,
    INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64,
    make_list,
)
from ..diagnostics import SemanticError
from ..run_bindings import defined_by, redefinition_message
from .macros import admit_macro_methods
from ..symbol_binding import SymbolKind, is_kind, walk_attribute_chain
from ..macro_api import (
    Binder, MacroArg, MacroArgs, BuilderContext, TypeInfo, MacroError, types,
    _handover_refusal,
)

if TYPE_CHECKING:
    from .context import SemanticContext
    from .registration import TypeRegistrar


# Synthesized records and functions get a private prefix so they aren't
# treated as user-exported names. Matches the compiler-internal naming
# convention used elsewhere (e.g. __tpy_init, __tpy_main).
_SYNTH_PREFIX = "__tpy_builder_"


# Kind tags for handlers discovered on a @builder_macro class.
_KIND_METHOD = "method"
_KIND_RETURNS = "returns"
_KIND_TERMINAL = "terminal"


@dataclass
class _HandlerSpec:
    fn: Callable
    kind: str
    child_class: type | None = None  # only for kind == _KIND_RETURNS


@dataclass
class _TrackedSymbol:
    """A live tracked symbol bound by a @builder_macro ctor or sub-builder."""
    var_name: str
    state: object
    macro_qname: str
    handlers: dict[str, _HandlerSpec]
    # var_name of the @builder_returns parent that spawned this symbol,
    # or None for top-level (ctor-bound) symbols. Used to cascade
    # close-on-terminal: when the root @builder_terminal fires, every
    # descendant sub-builder is closed too. Sub-builders don't have
    # their own terminal -- they contribute to the root's terminal.
    parent_var: str | None = None


@dataclass
class _PendingReplacement:
    fn_name: str
    args: MacroArgs


def _scan_handlers(macro_cls: type) -> dict[str, _HandlerSpec]:
    """Collect @builder_method / @builder_returns / @builder_terminal
    handlers declared on a builder class.
    """
    out: dict[str, _HandlerSpec] = {}
    for attr in dir(macro_cls):
        if attr.startswith("__") and attr.endswith("__"):
            continue
        fn = getattr(macro_cls, attr, None)
        if not callable(fn):
            continue
        if getattr(fn, "_is_builder_terminal", False):
            out[attr] = _HandlerSpec(fn, _KIND_TERMINAL)
        elif getattr(fn, "_is_builder_returns", False):
            child = getattr(fn, "_builder_child_class", None)
            out[attr] = _HandlerSpec(fn, _KIND_RETURNS, child_class=child)
        elif getattr(fn, "_is_builder_method", False):
            out[attr] = _HandlerSpec(fn, _KIND_METHOD)
    return out


def _macro_arg_from_expr(expr: TpyExpr) -> MacroArg:
    """Wrap an expression as a MacroArg with a best-effort literal type.

    Builder-trace runs before body analysis, so resolved types aren't
    on expressions yet. We synthesize a minimal TypeInfo from the literal
    kind when possible. Macros generally only need MacroArg.expr (for
    literal evaluation); the type field is provided so kwarg_macroarg
    callers see something sensible for the common cases.
    """
    return MacroArg(expr=expr, type=_typeinfo_from_literal(expr))


# Bare-name builtins recognized as ``type=`` references in builder
# macros. Mapping these to their real TpyType lets macros use
# TypeInfo's category helpers (``is_int``, ``is_bigint``, ``is_float``,
# ...) instead of name-string comparisons. User-defined types still
# fall through to a placeholder until full type-name resolution lands
# in builder-trace.
_BUILTIN_TYPE_NAMES: dict[str, TpyType] = {
    "str": STR, "int": BIGINT, "float": FLOAT, "bool": BOOL,
    "int8": INT8, "int16": INT16, "int32": INT32, "int64": INT64,
    "uint8": UINT8, "uint16": UINT16, "uint32": UINT32, "uint64": UINT64,
    "float32": FLOAT32,
}


def _typeinfo_from_literal(expr: TpyExpr) -> TypeInfo:
    if isinstance(expr, TpyBoolLiteral):
        return TypeInfo.from_tpy_type(BOOL)
    if isinstance(expr, TpyIntLiteral):
        return TypeInfo.from_tpy_type(BIGINT)
    if isinstance(expr, TpyFloatLiteral):
        return TypeInfo.from_tpy_type(FLOAT)
    if isinstance(expr, TpyStrLiteral):
        return TypeInfo.from_tpy_type(STRVIEW)
    if isinstance(expr, TpyNoneLiteral):
        return TypeInfo("None", _tpy_type=None)
    if isinstance(expr, TpyName):
        builtin = _BUILTIN_TYPE_NAMES.get(expr.name)
        if builtin is not None:
            return TypeInfo.from_tpy_type(builtin)
        # User-defined types stay as placeholders until full type-name
        # resolution lands in builder-trace.
        return TypeInfo(expr.name, _tpy_type=None)
    return TypeInfo("?", _tpy_type=None)


def _build_macro_args(args: list[TpyExpr], kwargs: dict[str, TpyExpr]) -> MacroArgs:
    return MacroArgs(
        positional=[_macro_arg_from_expr(a) for a in args],
        kwargs={k: _macro_arg_from_expr(v) for k, v in kwargs.items()},
    )


def _extract_binding(stmt: TpyStmt) -> tuple[str | None, TpyExpr | None]:
    """If ``stmt`` binds a single name to an RHS expression, return
    ``(name, rhs)``. Otherwise return ``(None, None)``.

    A rebinding is a ``TpyVarDecl`` too.
    """
    if isinstance(stmt, TpyVarDecl):
        return stmt.name, stmt.init
    return None, None


class BuilderTraceExpander:
    """Expand a function body containing @builder_macro constructor calls.

    Construct one expander per body. Call ``expand(body)`` to get a
    rewritten body. The expander mutates ``ctx.registry`` and ``module``
    directly via the registrar to register synthesized declarations.

    No-op when the body contains no builder constructors.
    """

    def __init__(
        self,
        ctx: 'SemanticContext',
        registrar: 'TypeRegistrar',
        module: Any,  # TpyModule -- imported lazily to avoid cycle
        function_being_traced: str,
    ) -> None:
        self.ctx = ctx
        self.registrar = registrar
        self.module = module
        self.function_being_traced = function_being_traced
        self._tracked: dict[str, _TrackedSymbol] = {}
        self._pending_replacement: _PendingReplacement | None = None
        # Trace-rule bookkeeping (Phase B).
        self._all_tracked_names: set[str] = set()
        self._open_traces: dict[str, Any] = {}  # name -> ctor loc
        # The open run's group (`expand`), which emitted functions join.
        self._group: Any = None
        # The handler running (its name and call), whichever context it
        # emits through: a context kept from an earlier step still
        # reports the step that uses it.
        self._step: tuple[str, Any] | None = None

    # ------------------------------------------------------------------
    # Body walk
    # ------------------------------------------------------------------

    def expand(self, body: list[TpyStmt] | None) -> list[TpyStmt] | None:
        if body is None:
            return body
        macro_reg = self.ctx.macro_registry
        if macro_reg is None or not macro_reg.has_builder_macros():
            return body
        new_body: list[TpyStmt] = []
        # Everything the run's handlers emit is one group, solved when the
        # run ends: a record may hold one a later handler emits.
        with self.registrar.late_group() as self._group:
            for stmt in body:
                replacement = self._process_stmt(stmt)
                if replacement is _DROP:
                    continue
                if replacement is None:
                    new_body.append(stmt)
                else:
                    new_body.append(replacement)
        # Trace-rule validation (Phase B). Order matters: leaks fire
        # before "trace never closed" so that a symbol used illegally
        # gets the more specific error rather than a generic missing-
        # terminal one.
        if self._all_tracked_names:
            self._validate_no_tracked_leaks(new_body)
            self._check_no_open_traces()
        return new_body

    def _reject_active_reassignment(self, name: str, loc: Any) -> None:
        """Raise if ``name`` is currently bound as an active tracked
        builder symbol. Shared between ctor binding, ``@builder_returns``
        rebinding, and the post-dispatch fall-through reassignment check.
        Closed names are not rejected -- the trace has finished, the
        name is free to take on any other meaning.
        """
        if name in self._tracked:
            raise SemanticError(
                f"builder-trace symbol '{name}' cannot be reassigned",
                loc,
            )

    def _check_no_open_traces(self) -> None:
        if not self._open_traces:
            return
        name, loc = next(iter(self._open_traces.items()))
        raise SemanticError(
            f"builder-trace symbol '{name}' was never closed by a "
            f"@builder_terminal call before the end of "
            f"'{self.function_being_traced}'",
            loc,
        )

    def _validate_no_tracked_leaks(self, body: list[TpyStmt]) -> None:
        tracked = self._all_tracked_names
        for stmt in body:
            self._validate_stmt(stmt, tracked, in_control_flow=False)

    def _validate_stmt(
        self, stmt: TpyStmt, tracked: set[str], *, in_control_flow: bool,
    ) -> None:
        for expr in stmt.exprs():
            if expr is not None:
                self._validate_expr(expr, tracked, stmt,
                                    in_control_flow=in_control_flow)
        for nested in stmt.sub_bodies():
            for inner in nested:
                self._validate_stmt(inner, tracked, in_control_flow=True)
        # TpyNestedDef.sub_bodies() returns []; recurse into its
        # function body explicitly so a tracked symbol captured by a
        # nested def is flagged.
        if isinstance(stmt, TpyNestedDef):
            for inner in stmt.func.body:
                self._validate_stmt(inner, tracked, in_control_flow=True)

    def _validate_expr(
        self, expr: TpyExpr, tracked: set[str], stmt: TpyStmt,
        *, in_control_flow: bool,
    ) -> None:
        if isinstance(expr, TpyName) and expr.name in tracked:
            loc = getattr(expr, "loc", None) or getattr(stmt, "loc", None)
            if in_control_flow:
                raise SemanticError(
                    f"builder-trace symbol '{expr.name}' may not be used "
                    f"inside a control-flow block, lambda, or nested def",
                    loc,
                )
            raise SemanticError(
                f"builder-trace symbol '{expr.name}' may only appear as "
                f"the receiver of a registered @builder_method call",
                loc,
            )
        # TpyLambda.children() returns [] to keep generic walks out of
        # closure bodies; recurse explicitly so a tracked symbol
        # captured by a lambda is flagged. The lambda body is itself
        # an expression.
        if isinstance(expr, TpyLambda):
            self._validate_expr(expr.body, tracked, stmt,
                                in_control_flow=True)
            return
        # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
        for child in expr.children():
            self._validate_expr(child, tracked, stmt,
                                in_control_flow=in_control_flow)

    def _process_stmt(self, stmt: TpyStmt) -> Any:
        # x = BuilderClass(...) -- start a new trace.
        # A TpyVarDecl carries every binding's RHS, and the ctor can appear
        # either as a bare-name call (``ArgumentParser()`` after
        # ``from argparse import ArgumentParser``) or as a qualified
        # method call (``argparse.ArgumentParser()`` after
        # ``import argparse``). Both forms carry resolved_import.
        target_name, rhs = _extract_binding(stmt)
        if target_name is not None and rhs is not None:
            if isinstance(rhs, (TpyCall, TpyMethodCall)):
                found = self._lookup_builder_macro(rhs)
                if found is not None:
                    self._handle_ctor(target_name, rhs, *found)
                    return _DROP
            if isinstance(rhs, TpyMethodCall):
                rep = self._handle_method_call(stmt, rhs, lhs=target_name)
                if rep is not _NOT_HANDLED:
                    return rep
            # Reassignment to an actively tracked builder symbol --
            # forbidden because the leak validator wouldn't catch this on
            # its own (the RHS may not reference the tracked name). Once
            # the trace has been closed by a terminal, the name is fair
            # game for any rebinding.
            self._reject_active_reassignment(target_name, getattr(stmt, "loc", None))
        if (isinstance(stmt, TpyTupleUnpack)
                and stmt.literal_elements() is not None):
            return self._process_tuple_unpack(stmt)
        # bare method call: parser.method(...)
        if isinstance(stmt, TpyExprStmt) and isinstance(stmt.expr, TpyMethodCall):
            rep = self._handle_method_call(stmt, stmt.expr, lhs=None)
            if rep is not _NOT_HANDLED:
                return rep
        return None

    def _process_tuple_unpack(self, stmt: TpyTupleUnpack) -> Any:
        # `x, y = m.build(), 1` is lowered into one binding per element after
        # the trace, so a terminal runs here in element order; a target that
        # rebinds an active symbol is refused as a single binding is.
        elements = stmt.literal_elements()
        assert elements is not None
        dropped: set[int] = set()
        for i, elt in enumerate(elements):
            if not isinstance(elt, TpyMethodCall):
                continue
            rep = self._handle_method_call(stmt, elt, lhs=stmt.targets[i],
                                           element=i)
            if rep is _DROP:
                # A builder method an `_` target discards ran in its place.
                dropped.add(i)
            elif rep is not _NOT_HANDLED:
                elements[i] = rep
        if dropped:
            elements[:] = [e for i, e in enumerate(elements) if i not in dropped]
            stmt.targets[:] = [t for i, t in enumerate(stmt.targets)
                               if i not in dropped]
            if not elements:
                return _DROP
        for target in stmt.targets:
            if target is not None:
                self._reject_active_reassignment(target, stmt.loc)
        return None

    # ------------------------------------------------------------------
    # Constructor handling
    # ------------------------------------------------------------------

    def _lookup_builder_macro(
        self, call: TpyCall | TpyMethodCall,
    ) -> tuple[type, str] | None:
        """The @builder_macro state class this call constructs and the
        qname its import names, or None. Works for both ``Builder()``
        (TpyCall after ``from mod import Builder``) and ``mod.Builder()``
        (TpyMethodCall after ``import mod``); both carry ``resolved_import``
        (immediate import source). The chain walk recovers the registry's
        canonical (ultimate_module, name) key for re-exports through plain
        modules.
        """
        macro_reg = self.ctx.macro_registry
        if macro_reg is None or call.resolved_import is None:
            return None
        mod_name, obj_name = call.resolved_import
        qname = f"{mod_name}.{obj_name}"
        macro_cls = macro_reg.get_builder_macro(mod_name, obj_name)
        if macro_cls is not None:
            return macro_cls, qname
        result = walk_attribute_chain(
            self.ctx.registry, mod_name, obj_name,
            is_kind(SymbolKind.BUILDER_MACRO))
        if result is None:
            return None
        ult_mod, ult_name, _bd = result
        macro_cls = macro_reg.get_builder_macro(ult_mod, ult_name)
        return (macro_cls, qname) if macro_cls is not None else None

    def _handle_ctor(
        self, var_name: str, call: TpyCall, macro_cls: type, qname: str,
    ) -> None:
        from ..macro_loader import validate_builder_macro

        self._reject_active_reassignment(var_name, call.loc)
        args = _build_macro_args(call.args, call.kwargs)
        ctx_obj = BuilderContext(
            expander=self, ctx=self.ctx,
            call_loc=call.loc, function_being_traced=self.function_being_traced,
        )
        self._step = (qname, call.loc)
        state = validate_builder_macro(macro_cls, ctx_obj, args, qname, call.loc)
        handlers = _scan_handlers(macro_cls)
        self._tracked[var_name] = _TrackedSymbol(
            var_name=var_name, state=state, macro_qname=qname,
            handlers=handlers,
        )
        self._all_tracked_names.add(var_name)
        self._open_traces[var_name] = call.loc

    # ------------------------------------------------------------------
    # Method-call handling
    # ------------------------------------------------------------------

    def _handle_method_call(
        self, stmt: TpyStmt, mcall: TpyMethodCall, lhs: str | None,
        *, element: int | None = None,
    ) -> Any:
        """Run the handler of a call on a tracked symbol; `element` is the
        index of the tuple-literal element the call is, whose replacement
        call is returned."""
        if not isinstance(mcall.obj, TpyName):
            return _NOT_HANDLED
        sym = self._tracked.get(mcall.obj.name)
        if sym is None:
            return _NOT_HANDLED
        spec = sym.handlers.get(mcall.method)
        if spec is None:
            raise SemanticError(
                f"no @builder_method handler for '{sym.macro_qname}.{mcall.method}'",
                mcall.loc,
            )

        from ..macro_loader import expand_builder_method

        args = _build_macro_args(mcall.args, mcall.kwargs)
        qname = f"{sym.macro_qname}.{mcall.method}"
        ctx_obj = BuilderContext(
            expander=self, ctx=self.ctx,
            call_loc=mcall.loc, function_being_traced=self.function_being_traced,
        )
        self._step = (qname, mcall.loc)
        bound = spec.fn.__get__(sym.state, type(sym.state))

        if (element is not None and spec.kind != _KIND_TERMINAL
                and lhs is not None):
            # Only a terminal yields a value an element can bind; a method's
            # element only a `_` target discards (a sub-builder's discarded
            # one is refused below). The symbol left in the element is the
            # leak check's.
            return _NOT_HANDLED

        if spec.kind == _KIND_METHOD:
            expand_builder_method(bound, qname, ctx_obj, args, mcall.loc)
            return _DROP

        if spec.kind == _KIND_RETURNS:
            if lhs is None:
                raise SemanticError(
                    f"@builder_returns method '{qname}' must be assigned to a name",
                    mcall.loc,
                )
            # Run the reassignment check before invoking the handler so
            # the diagnostic fires even when the handler would itself
            # crash -- and so the parent's trace state isn't silently
            # overwritten before the user-visible error.
            self._reject_active_reassignment(lhs, mcall.loc)
            child_state = expand_builder_method(bound, qname, ctx_obj, args, mcall.loc)
            child_cls = spec.child_class
            if child_cls is None or not isinstance(child_state, child_cls):
                raise SemanticError(
                    f"@builder_returns({getattr(child_cls, '__name__', '?')}) "
                    f"method '{qname}' returned {type(child_state).__name__}",
                    mcall.loc,
                )
            child_handlers = _scan_handlers(child_cls)
            self._tracked[lhs] = _TrackedSymbol(
                var_name=lhs, state=child_state,
                macro_qname=f"{sym.macro_qname}::{child_cls.__name__}",
                handlers=child_handlers,
                parent_var=sym.var_name,
            )
            self._all_tracked_names.add(lhs)
            self._open_traces[lhs] = mcall.loc
            return _DROP

        # _KIND_TERMINAL: handler should call ctx.replace_call.
        self._pending_replacement = None
        result = expand_builder_method(bound, qname, ctx_obj, args, mcall.loc)
        replacement = self._pending_replacement
        self._pending_replacement = None
        if replacement is None:
            raise SemanticError(
                f"@builder_terminal handler '{qname}' did not call "
                f"ctx.replace_call(); the call site cannot be rewritten",
                mcall.loc,
            )
        # Tracked symbol's trace is finished; remove from active tracking.
        # Sub-builders spawned via @builder_returns from this symbol (or
        # from any of those descendants) are closed alongside the root --
        # they don't have their own terminal and contribute their state
        # to the root's terminal handler. Walk the parent_var chain to
        # find every descendant before mutating the dicts.
        #
        # Cost is O(D * N) where D is chain depth and N is the number of
        # tracked symbols still alive: each iteration extends ``closing``
        # by one depth level. Fine for argparse (max depth 3: parser ->
        # subparsers_action -> sub_builder); a reverse parent->children
        # map would flatten this to O(N) if deeper builder chains land.
        closing = {sym.var_name}
        changed = True
        while changed:
            changed = False
            for name, ts in self._tracked.items():
                if name in closing:
                    continue
                if ts.parent_var in closing:
                    closing.add(name)
                    changed = True
        for name in closing:
            self._tracked.pop(name, None)
            self._open_traces.pop(name, None)
        rewritten = self._build_replacement_call(replacement, mcall.loc)
        if element is not None:
            return rewritten
        if isinstance(stmt, TpyVarDecl):
            stmt.init = rewritten
            return stmt
        # bare call statement
        new_stmt = TpyExprStmt(expr=rewritten)
        new_stmt.loc = stmt.loc
        return new_stmt

    def _build_replacement_call(
        self, rep: _PendingReplacement, loc: Any,
    ) -> TpyCall:
        positional_exprs = [ma.expr for ma in rep.args.positional]
        kwarg_exprs = {k: ma.expr for k, ma in rep.args.kwargs.items()}
        call = TpyCall(
            func=TpyName(rep.fn_name),
            args=positional_exprs,
            kwargs=kwarg_exprs,
        )
        call.loc = loc
        return call

    # ------------------------------------------------------------------
    # BuilderContext-facing hooks
    # ------------------------------------------------------------------

    def fresh_module_name(self, hint: str) -> str:
        """Allocate a unique module-private name for a synthesized decl.

        Counters live on SemanticContext so they're shared across all
        builder-trace expansions in the same module -- otherwise two
        functions both opening an ArgumentParser trace would each mint
        the same suffix-1 record/function name and collide at codegen.
        """
        stem = f"{_SYNTH_PREFIX}{hint}_"
        return self.ctx.name_allocator.take(
            hint, (f"{stem}{n}" for n in itertools.count(1)))

    def _handed_over(self, loc: Any,
                     take: 'Callable[[], list[Any]]') -> list[Any]:
        """`take` the macro output a builder hands over (`check_handover`),
        refusing a def that carries a derived link at the running handler's
        call."""
        try:
            return take()
        except LinkedDefHandedOver as e:
            macro, at = self._step if self._step is not None else ("", loc)
            raise _handover_refusal(macro, at, e) from None

    def emit_record(
        self, name: str, fields: list[tuple[str, TpyType]],
        methods: 'Iterable[TpyFunction]', loc: Any,
    ) -> TypeInfo:
        """Caveats: ``validate_record_inheritance`` and
        ``validate_value_type_fields`` run before any builder-trace
        expansion, so synthesized records skip those passes -- inheritance
        and ValueType-conformance constraints on emitted records are
        currently unchecked. The current argparse use case (plain data
        structs) doesn't hit either.

        ``methods`` may include any combination of methods; a default
        positional ``__init__`` is auto-injected unless one is already
        present in the list. This lets builder-trace macros emit
        property forwarders / helper methods alongside the default init
        without having to re-implement the init shape themselves.
        """
        # Each installation is a copy of its own before anything edits it:
        # the macro's defs stay its own.
        methods = self._handed_over(loc, lambda: handover_copy(methods))
        name = self._declared_name(name)
        self._check_defined(name, loc)
        if not any(m.name == "__init__" for m in methods):
            methods.insert(0, _build_default_init(fields, loc))
        unshare(methods)
        record = _build_record(name, fields, methods, loc)
        admit_macro_methods(record, record.methods)
        # Append to module so codegen sees it; register with the registrar
        # so subsequent sema lookups find it.
        self.module.records.append(record)
        self.registrar.register_record(record)
        # Promote the bare NominalType to qname-bearing form so type
        # equality with the registered RecordInfo holds in compatibility
        # checks (otherwise references via the bare type and via the
        # registered type compare unequal even though both name "name").
        from ..parse.resolve_refs import promote_bare_nominals
        promoted = promote_bare_nominals(NominalType(name), self.ctx.registry)
        return TypeInfo.from_tpy_type(promoted)

    def emit_function(
        self, name: str, params: list[tuple[str, TpyType]],
        return_type: TpyType, body: 'Iterable[TpyStmt]', loc: Any,
    ) -> str:
        """Caveat: ``_normalize_function_info_refs`` runs with the
        declarations; synthesized functions are added when the import
        component closes (``close_component`` / ``expand_bodies``) and
        skip that normalization, so ``FunctionInfo.params`` are
        not wrapped with ``RefType`` for non-value parameter types.
        Masked today because overload resolution unwraps refs on both
        sides; any future check that distinguishes ``ListType`` from
        ``RefType(ListType)`` on registered params would expose this.
        """
        body = self._handed_over(loc, lambda: check_handover(body))
        name = self._declared_name(name)
        self._check_defined(name, loc)
        # The macro's statements stay its own: each emitted function is a
        # copy, analyzed on its own, before anything below edits it.
        func = fresh_def(TpyFunction(
            name=name, params=list(params), return_type=return_type,
            body=list(body),
        ))
        unshare(func.body)
        # Stmts coming from ast.quote() carry locs anchored to the
        # fragment source, not the user module. Clear them so codegen
        # doesn't try to look up the fragment's line numbers in main.py.
        _strip_fragment_locs(func.body)
        # Returning a freshly constructed reference type requires Own[T] --
        # synthesized parse functions always move ownership to the caller. A
        # generator hands back its frame, an iterator by value; its body is
        # still the one the macro wrote, so the syntax answer decides.
        if (not return_type.is_value_type()
                and not isinstance(return_type, OwnType)
                and not func.written_body_yields):
            func.return_type = OwnType(return_type)
        func.loc = loc
        self.module.functions.append(func)
        self.registrar.register_function(func)
        self._group.functions.append(func)
        return name

    def _check_defined(self, name: str, loc: Any) -> None:
        bindings = self.ctx.module_bindings
        defs = bindings.definition_sites(name) if bindings is not None else []
        what = ", which this call declares,"
        if defs:
            raise SemanticError(redefinition_message(
                name, defined_by(defs[0]), defs[0].def_line, what), loc)
        # Not written, so emitted by an earlier builder call.
        earlier = next((d for d in [*self.module.functions, *self.module.records]
                        if d.name == name), None)
        if earlier is not None:
            raise SemanticError(redefinition_message(
                name, "the call", earlier.loc.line if earlier.loc else None, what), loc)

    def _declared_name(self, name: Any) -> Any:
        """A declaration's name; a handle another macro kind made (a call
        written before this builder ran) by its spelling, as plain text."""
        if isinstance(name, Binder):
            return str.__str__(self.ctx.name_allocator.name_of(name))
        return name

    def replace_call(
        self, fn_name: str, args: MacroArgs, loc: Any,
    ) -> None:
        if self._pending_replacement is not None:
            raise SemanticError(
                "ctx.replace_call() called more than once during a single "
                "@builder_terminal expansion",
                loc,
            )
        self._pending_replacement = _PendingReplacement(
            fn_name=self._declared_name(fn_name), args=args)




def _build_record(
    name: str, fields: list[tuple[str, TpyType]],
    methods: list[TpyFunction], loc: Any,
) -> TpyRecord:
    field_infos = [FieldInfo(name=fname, type=ftype) for fname, ftype in fields]
    record = TpyRecord(name=name, fields=field_infos, methods=list(methods))
    record.loc = loc
    return record


def _strip_fragment_locs(stmts: list[TpyStmt]) -> None:
    """Recursively clear ``loc`` on stmts produced by ``ast.quote()``.

    Quoted-fragment stmts carry locs whose line numbers index the
    fragment source, not the user module's source -- if those flow
    through to codegen unchanged, the source echo indexes out of
    bounds. Clearing matches the implicit contract for
    ``ast.*``-built stmts (which never set loc in the first place).
    """
    for stmt in stmts:
        stmt.loc = None
        for nested in stmt.sub_bodies():
            _strip_fragment_locs(nested)


def _build_default_init(
    fields: list[tuple[str, TpyType]], loc: Any,
) -> TpyFunction:
    """Build a positional ``__init__`` that assigns each field from a
    same-named parameter.

    Used by ``emit_record`` when the caller doesn't supply methods.
    """
    from ..parse.nodes import TpyAssign, TpyFieldAccess, TpyName
    from ..typesys import OwnType, UnionType

    params: list[tuple[str, TpyType]] = []
    body: list[Any] = []
    for fname, ftype in fields:
        # A union of reference types stays bare: its store lowers from the
        # pointer-variant parameter (`union_convert` (deref)), not from `Own`.
        if isinstance(ftype, UnionType) or not types.owns_reference(ftype):
            param_type = ftype
        else:
            param_type = OwnType(ftype)
        params.append((fname, param_type))
        body.append(TpyAssign(
            target=TpyFieldAccess(obj=TpyName("self"), field=fname),
            value=TpyName(fname),
        ))
    func = TpyFunction(
        name="__init__", params=params, return_type=VOID, body=body,
        is_method=True, is_macro_generated=True, macro_origin="builder-trace",
    )
    func.loc = loc
    return func


# Sentinel objects for _process_stmt return values.
class _DropMarker:
    pass


class _NotHandledMarker:
    pass


_DROP = _DropMarker()
_NOT_HANDLED = _NotHandledMarker()
