"""Call macros expanded before analysis.

One rewriting walk per definition (`SemanticAnalyzer.expand_bodies`): a
call whose callee is a `@call_macro` is handed its written argument syntax
and the expansion replaces the call in its slot; the expansion is walked
again, so a pasted inner macro call expands at its real slot. Every call
site the lookup classifies keeps its verdict on the node (`site`): a
`@resolver_macro` site (`ResolverSite`), a failed expansion with its
buffered diagnostics (`FailedSite`, reported only if sema reaches the
site), a call to a helper an expansion emitted (`HelperUse`, which
publishes the helper when sema reaches it).
"""
from __future__ import annotations

import builtins as _py_builtins
import copy
import dataclasses
import inspect
from collections import Counter
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Any, Callable, Iterable

from ..compilation_context import require_current_compiler
from ..diagnostics import SemanticError
from ..facts import FactError
from ..identity_map import IdentityMap
from ..macro_api import (
    Binder, CallMacroContext, FieldInfo, Helper, MacroArg, MacroError, MacroFStringPart,
    Origin, SyntaxMacroArg, _HANDLES, _is_static_str, _is_str_like,
    ast as build, hand_over, handed,
)
from ..macro_loader import expand_call_macro
from ..namespace import BindingKind, ConstantKind
from ..parse.nodes import (
    MacroBlock, SourceLocation, TpyAssign, TpyAugAssign, TpyAwait, TpyBinOp,
    TpyBlock, TpyBoolLiteral, TpyBreak, TpyBytesLiteral, TpyCall, TpyContinue,
    TpyDictComprehension, TpyExpr, TpyExprStmt, TpyFString, TpyFStringValue,
    TpyFieldAccess, TpyFloatLiteral, TpyForEach, TpyFunction,
    TpyGeneratorExpression, TpyGlobal, TpyIf, TpyIfExpr, TpyIntLiteral,
    TpyLambda, TpyListComprehension, TpyMethodCall, TpyName, TpyNamedExpr,
    TpyNestedDef, TpyNoneLiteral, TpyNonlocal, TpyRecord, TpyReturn,
    TpySetComprehension, TpyStarUnpack, TpyStmt, TpyStrLiteral, TpySubscript,
    TpyTupleLiteral, TpyUnaryOp, TpyVarDecl, TpyWhile, TpyWith, TpyYield,
    callee_fields, comp_scope, fresh_copy, is_bound_callee, is_editable_node,
    is_parse_node, left_as_given, lexical_fields, mark_node, name_path,
    note_globals, ref_at, rewrite_elements, unshare, visible_type_params, walk_body_stmts,
    walk_expr_tree, written_name_list,
)
from ..parse.resolve_refs import _REF_TYPES, _walk_body, _walk_expr_calls
from ..prescan import collect_nonlocals, global_names_in, local_names_of
from ..symbol_binding import SymbolKind, resolve_definer, walk_attribute_chain
from ..typesys import STR, FinalType, OwnType, RefType
from .call_sites import FailedSite, HelperUse, ResolverSite
from .dead_arms import unanalyzed_truth
from .name_alloc import Tok, find_left

if TYPE_CHECKING:
    from .analyzer import SemanticAnalyzer

_DEPTH = 16
_NODE_CAP = 200_000
# Fields that hold no evaluation slot of the written tree: sema-built
# alternatives and back references. `subscript_callee` shares the method
# call's receiver and is reconnected by `_call_children`.
_SKIP_FIELDS = frozenset((
    "subscript_callee", "macro_expansion", "dunder_call", "binding", "read",
    "stands_for", "walrus", "frame_func", "frame_creation", "head",
    "loc", "type", "call_type", "type_args", "defaults", "site",
))
_MACRO_KINDS = (SymbolKind.CALL_MACRO, SymbolKind.RESOLVER_MACRO)


@dataclass
class MacroScope:
    kind: str  # module | def | lambda | comp
    names: frozenset[str]
    func: TpyFunction | None = None
    record: TpyRecord | None = None
    # Names a def declares `global`: the module's, whatever an enclosing
    # def binds.
    globals: frozenset[str] = frozenset()
    # Names only a def nested in it binds, once.
    defs: frozenset[str] = frozenset()
    # Its names that code running later may assign: a nested def's
    # `nonlocal`, a `:=` in a generator expression.
    shared: frozenset[str] = frozenset()
    # The type parameters the def declares, a method's merged with its
    # class's (any receiver); `owned`: a method, which sees no enclosing
    # def's.
    type_params: dict | None = None
    owned: bool = False


def module_scope() -> MacroScope:
    """The module's names."""
    return MacroScope("module", frozenset())


def _def_scope(func: TpyFunction, record: TpyRecord | None) -> MacroScope:
    params = [name for name, _ in func.params]
    # `*args` / `**kwargs` bind names of the function too.
    params += [n for n in (func.vararg_name, func.kwarg_name) if n]
    receiver_name = func.receiver_name if record is not None else None
    receiver = receiver_name == "self"
    if receiver_name is not None:
        params = [receiver_name, *params]
    names = frozenset(local_names_of(func.body or [], params))
    bound = Counter(params)
    defs: set[str] = set()

    def note(stmt: TpyStmt) -> None:
        bound.update(written_name_list(stmt))
        if isinstance(stmt, TpyNestedDef):
            defs.add(stmt.func.name)

    walk_body_stmts(func.body or [], lambda _e: None, note)
    shared: set[str] = set()

    def assigned(e: TpyExpr) -> bool:
        if isinstance(e, TpyNamedExpr):
            shared.add(e.target)
        return True

    def later(e: TpyExpr) -> bool:
        if isinstance(e, TpyGeneratorExpression):
            walk_expr_tree(e, assigned)
        return True
    collect_nonlocals(func.body or [], shared)
    walk_body_stmts(func.body or [], lambda e: walk_expr_tree(e, later), lambda _s: None)
    return MacroScope("def", names, func, record if receiver else None,
                      frozenset(func.names_global),
                      frozenset(n for n in defs if bound[n] == 1),
                      frozenset(shared),
                      visible_type_params(record, func), record is not None)


def _type_param_scope(scopes: list[MacroScope]) -> dict | None:
    """The type parameters the innermost def of `scopes` sees, scoped as
    the strict body walk scopes them (a method's merged with its class's),
    so a parameter shadows a module alias of its name."""
    acc = None
    for s in scopes:
        if s.kind == "def" and s.func is not None:
            acc = (s.type_params if s.owned
                   else visible_type_params(acc, s.type_params))
    return acc


def _binding_scope(name: str, scopes: list[MacroScope]) -> MacroScope | None:
    """The scope of the caller's whose local a read of `name` is (None: no
    local)."""
    for s in reversed(scopes):
        if name in s.globals:
            return None
        if name in s.names:
            return s
    return None


def _is_local(name: str, scopes: list[MacroScope]) -> bool:
    return _binding_scope(name, scopes) is not None


@dataclass(frozen=True)
class _CalleeTarget:
    """The import a call's callee names: `(module, name)` as the caller's
    module binds it, before any re-export chain."""
    module: str
    name: str
    # Set when reached through a package chain (`pkg.sub.m()`): the dotted
    # path as written.
    package_path: str | None = None


def _callee_target(ctx: Any, call: TpyExpr, scopes: list[MacroScope]
                   ) -> _CalleeTarget | None:
    """The name->binding half of the call and resolver macro callee
    lookup, on the tree as it stands: a bare imported name, or `mod.f`
    through a bound module, as the module namespace binds it; a local of
    the caller's scopes shadows it. A module-level assignment rebinding
    the name does not: the namespace keeps the import
    (BUGS.md#call-macro-name-binding-in-force). None for any other
    callee."""
    if isinstance(call, TpyCall) and isinstance(call.func, TpyName):
        name = call.func.name
        if is_bound_callee(call.func):
            binding = call.func.default_referent.ctor
        elif _is_local(name, scopes):
            return None
        else:
            binding = ctx.global_ns.lookup(name)
        if binding is None or binding.kind != BindingKind.IMPORTED_NAME:
            return None
        mod, orig = binding.import_source
        return _CalleeTarget(mod, orig)
    if isinstance(call, TpyMethodCall):
        path = name_path(call.obj)
        if path is None:
            return None
        root = path[0]
        o = getattr(call.obj, "_tpyc_origin", None)
        if o is not None and o.form == "module":
            # The form says which module (a macro module, or a dependency
            # re-exporting a macro); its alias spelling does not.
            return _CalleeTarget(o.target, call.method)
        if _is_local(root, scopes):
            return None
        binding = ctx.global_ns.lookup(root)
        if binding is None or binding.kind != BindingKind.MODULE:
            return None
        start = (binding.import_source[0] if binding.import_source
                 else root)
        if len(path) == 1:
            return _CalleeTarget(start, call.method)
        module = require_current_compiler().module_path(start, path[1:])
        return (_CalleeTarget(module, call.method, package_path=".".join(path))
                if module is not None else None)
    return None


@dataclass
class _Spent:
    """The nodes one call of the program expanded to."""
    nodes: int = 0


class CallExpander:
    """The expansion walk of one module."""

    def __init__(self, analyzer: 'SemanticAnalyzer') -> None:
        self.an = analyzer
        self.ctx = analyzer.ctx
        self.registry = self.ctx.macro_registry
        self._cur: tuple = (None, [], "")
        # Inside a constant initializer's expansion (`expand_site`): every
        # macro it reaches is resolved in the constant context.
        self._constant = 0
        self._globals_cache: frozenset[str] | None = None
        # What the program's call being expanded came to so far. A helper it
        # emitted goes on from there: its body is walked after the call's.
        self._spent = _Spent()
        self._helper_spent: IdentityMap[TpyFunction, _Spent] = IdentityMap()
        self._walking: TpyFunction | None = None
        # The invocation whose block's statements are being walked.
        self._placing: object = None
        self._unregistered: list[TpyFunction] = []
        self._hidden_deps: dict[str, str] = {}
        # Helpers call macros emitted: private name -> requested name;
        # requested name -> its definitions (structure key, private name and
        # parameter names) and the private names a reached call published;
        # private name -> the helper no reached call has published yet.
        self.emitted: dict[str, str] = {}
        self.emitted_defs: dict[str, list[tuple[Any, Any]]] = {}
        self.published: dict[str, set[str]] = {}
        self.staged: dict[str, TpyFunction] = {}
        self.emitting = False
        self._emit_mod = ""
        # A def's local set is taken once, from the written tree, before
        # any expansion in it (Python's whole-function rule).
        self._def_scopes: IdentityMap = IdentityMap()
        self._depth = 0

    # -- gate ----------------------------------------------------------

    def active(self, module: Any) -> bool:
        """Whether a call macro or resolver is reachable from `module`:
        through its imports (names, bare modules and their attributes) or
        the `macro_deps` of any macro module it reaches, which builder,
        class-macro and macro output names."""
        reg = self.registry
        targets = reg.call_site_macro_modules() if reg is not None else set()
        if not targets:
            return False
        macro_modules = reg.loaded_module_names()
        todo: list[str] = []
        for imported, names in module.imports.items():
            todo.append(imported)
            for original, _local in names:
                if self._chain_hit(imported, original) is not None:
                    return True
                # A builder or class macro re-exported through a plain
                # module: its defining module's macro_deps count.
                other = walk_attribute_chain(
                    self.ctx.registry, imported, original,
                    lambda b: b.kind in (SymbolKind.BUILDER_MACRO,
                                         SymbolKind.CLASS_MACRO))
                if other is not None:
                    todo.append(other[0])
        for record in module.all_records():
            for qname, _kwargs in record.pending_macros or ():
                todo.append(qname.rsplit(".", 1)[0])
        seen: set[str] = set()
        while todo:
            mod = todo.pop()
            if mod in seen:
                continue
            seen.add(mod)
            if mod in targets:
                return True
            info = self.ctx.registry.get_module(mod)
            if info is not None:
                for name in getattr(info, "module_attributes", {}) or {}:
                    if self._chain_hit(mod, name) is not None:
                        return True
                    # A submodule the package binds (`import pkg` where
                    # `pkg/__init__` imports `pkg.sub`).
                    todo.append(f"{mod}.{name}")
            if mod in macro_modules:
                todo.extend(reg.get_deps(mod))
        return False

    def _chain_hit(self, mod: str, name: str) -> tuple[str, str] | None:
        hit = walk_attribute_chain(self.ctx.registry, mod, name,
                                   lambda b: b.kind in _MACRO_KINDS)
        return (hit[0], hit[1]) if hit is not None else None

    def called(self, mod: str, name: str, kind: str = "call macro") -> str:
        """How a message names macro `name` of `mod`: a builtin is a function
        to whoever calls it."""
        return f"'{name}'" if self.is_builtin(mod, name) else f"{kind} '{name}'"

    def is_macro(self, mod: str, name: str) -> bool:
        return self.registry is not None and self._macro_at(mod, name) is not None

    def is_builtin(self, mod: str, name: str) -> bool:
        return self._chain_hit("builtins", name) == (mod, name)

    # -- entries -------------------------------------------------------

    def expand_def(self, func: TpyFunction, record: TpyRecord | None) -> None:
        if not func.body:
            return
        self._walking = func
        try:
            self._stmts(func.body, [module_scope(),
                                    self._scope_of(func, record)])
        finally:
            self._walking = None

    def expand_top_level(self, stmts: list[TpyStmt]) -> None:
        self._stmts(stmts, [module_scope()], top=True)

    def expand_site(self, call: TpyCall | TpyMethodCall,
                    found: tuple[Callable, str, str]) -> TpyExpr:
        """A module-level constant initializer's call of the macro `found`,
        met by sema in the constant context (`Final` globals, class
        constants, block `Final`s): expanded now from its syntax, the result
        walked again."""
        scopes = [module_scope()]
        self._constant += 1
        try:
            expansion = self._expand(call, found, scopes, constant=True)
            self._depth += 1
            try:
                return self._expr(expansion, scopes)
            finally:
                self._depth -= 1
        finally:
            self._constant -= 1

    def _scope_of(self, func: TpyFunction, record: TpyRecord | None
                  ) -> MacroScope:
        scope = self._def_scopes.get(func)
        if scope is None:
            scope = self._def_scopes[func] = _def_scope(func, record)
        return scope

    # -- lookup --------------------------------------------------------

    def lookup(self, call: TpyExpr, scopes: list[MacroScope]
               ) -> tuple[Callable, str, str] | ResolverSite | None:
        """THE lookup of a call site's callee as a call macro (a
        `(macro, module, name)` triple) or a resolver macro: the caller's
        scopes, then the module's bindings, then dotted paths through
        bound modules and re-exports. None for any other callee."""
        found = self._lookup(call, scopes)
        if found is not None and not isinstance(found, _ChainRefusal) and (
                call.type_args or call.subscript_callee is not None
                or call.type_args_parse_error):
            # `m[T](x)` / `m[i](x)`: CPython subscripts the decorated
            # function; the expansion has nothing to take the subscript.
            mod, name, kind = _identity(found)
            it = "it" if self.is_builtin(mod, name) else f"a {kind}"
            return _ChainRefusal(
                f"{self.called(mod, name, kind)} is called with a subscript; "
                f"{it} takes no type arguments or index")
        return found

    def _lookup(self, call: TpyExpr, scopes: list[MacroScope]
                ) -> tuple[Callable, str, str] | ResolverSite | None:
        if self.registry is None:
            return None
        target = _callee_target(self.ctx, call, scopes)
        if target is None:
            return None
        if isinstance(call, TpyMethodCall) and self.ctx.macro_is_module(
                target.module, target.name):
            return None
        found = self._macro_at(target.module, target.name)
        o = getattr(call, "_tpyc_origin", None)
        if found is not None and (o is None or not o.form):
            # The expansion takes the callee's place before it is analyzed; an
            # argument of another macro's call is the caller's own text.
            self.ctx.settle_callee(call, any(s.kind == "def" for s in scopes))
        if found is not None and target.package_path is not None:
            # `_macro_at` does not follow what each package of the path holds
            # (BUGS.md#dotted-package-path-binding): refused.
            mod, name, kind = _identity(found)
            return _ChainRefusal(
                f"{self.called(mod, name, kind)} is reached through the "
                f"package path '{target.package_path}'; import its module "
                f"and call it as 'module.{target.name}(...)'")
        return found

    def _macro_at(self, mod: str, name: str
                  ) -> tuple[Callable, str, str] | ResolverSite | None:
        reg = self.registry
        hit: tuple[str, str] | None = (mod, name)
        if (reg.get_call_macro(mod, name) is None
                and reg.get_resolver_macro(mod, name) is None):
            hit = self._chain_hit(mod, name)
            if hit is None:
                return None
        fn = reg.get_call_macro(*hit)
        if fn is not None:
            return fn, hit[0], hit[1]
        rsv = reg.get_resolver_macro(*hit)
        return ResolverSite(rsv, hit[0], hit[1]) if rsv is not None else None

    # -- walk ----------------------------------------------------------

    def _stmts(self, stmts: list[TpyStmt], scopes: list[MacroScope],
               top: bool = False) -> None:
        for i, stmt in enumerate(stmts):
            if isinstance(stmt, (TpyExprStmt, TpyReturn)):
                stmts[i] = self._whole(stmt, scopes, top)
            else:
                self._stmt(stmt, scopes, top)

    def _whole(self, stmt: TpyExprStmt | TpyReturn, scopes: list[MacroScope],
               top: bool) -> TpyStmt:
        """Walk a statement whose whole operand may be a call of a macro that
        gives a block, and return what stands in its place: itself, or that
        block, with the statement last in it when it has a result to take."""
        slot = "expr" if isinstance(stmt, TpyExprStmt) else "value"
        operand = getattr(stmt, slot)
        if operand is None:
            return stmt
        # An argument stays one where the macro around makes a statement of it.
        got = self._expr(operand, scopes,
                         whole=not _given(operand, self._placing))
        if not isinstance(got, _Placed):
            setattr(stmt, slot, got)
            return stmt
        body = list(got.block.stmts)
        result = got.block.result
        returns_nothing = result is None and isinstance(stmt, TpyReturn)
        if returns_nothing:
            # The bare `return` of `return f()` with an `f` that returns
            # nothing; sema judges whether the function may.
            result = TpyNoneLiteral(loc=got.loc)
        if result is not None:
            setattr(stmt, slot, result)
            body.append(stmt)
        block = TpyBlock(body, got.macro, returns_nothing, loc=got.loc)
        self._depth += got.depth
        around, self._placing = self._placing, got.inv
        try:
            self._stmts(body, scopes)
        finally:
            self._placing = around
            self._depth -= got.depth
        return block

    def _stmt(self, stmt: TpyStmt, scopes: list[MacroScope], top: bool) -> None:
        if isinstance(stmt, TpyNestedDef):
            if stmt.func.body:
                self._stmts(stmt.func.body,
                            [*scopes, self._scope_of(stmt.func, None)])
            return
        if isinstance(stmt, TpyIf):
            stmt.condition = self._expr(stmt.condition, scopes)
            truth = unanalyzed_truth(stmt.condition)
            if truth is not False:
                self._stmts(stmt.then_body, scopes, top)
            if truth is not True:
                self._stmts(stmt.else_body, scopes, top)
            return
        if isinstance(stmt, TpyWhile):
            stmt.condition = self._expr(stmt.condition, scopes)
            if unanalyzed_truth(stmt.condition) is not False:
                self._stmts(stmt.body, scopes, top)
            self._stmts(stmt.orelse, scopes, top)
            return
        if isinstance(stmt, TpyVarDecl):
            if stmt.init is None:
                return
            if top and (isinstance(stmt.type, FinalType)
                        or getattr(stmt, "is_final", False)):
                # Expanded where the constant step / block Final reads
                # type it, inside the constant context.
                return
            stmt.init = self._expr(stmt.init, scopes)
            return
        self._generic(stmt, scopes, top)

    def _generic(self, node: Any, scopes: list[MacroScope], top: bool,
                 only: tuple[str, ...] | None = None) -> None:
        for attr, v in _slots(node):
            if attr in _SKIP_FIELDS or (only is not None and attr not in only):
                continue
            u = self._value(v, scopes, top)
            if u is not v:
                setattr(node, attr, u)

    def _value(self, v: Any, scopes: list[MacroScope], top: bool) -> Any:
        if isinstance(v, TpyExpr):
            return self._expr(v, scopes)
        if isinstance(v, TpyStmt):
            self._stmt(v, scopes, top)
            return v
        if isinstance(v, list) and v and isinstance(v[0], TpyStmt):
            self._stmts(v, scopes, top)
            return v
        if isinstance(v, (list, tuple, dict)):
            return rewrite_elements(v, lambda x: self._value(x, scopes, top))
        if is_editable_node(v) and not isinstance(v, TpyFunction):
            self._generic(v, scopes, top)
        return v

    def _expr(self, e: TpyExpr, scopes: list[MacroScope],
              whole: bool = False) -> 'TpyExpr | _Placed':
        """`e` expanded. `whole`: `e` is all of its statement's operand, so
        a macro may give a block for it (`_Placed`, never without it)."""
        if isinstance(e, (TpyCall, TpyMethodCall)):
            if isinstance(e.site, FailedSite):
                return e
            found = self.lookup(e, scopes)
            if isinstance(found, _ChainRefusal):
                self._fail(e, SemanticError(found.msg, e.loc),
                           len(self.ctx.diagnostics))
                return e
            if isinstance(found, ResolverSite):
                # Expanded first: the resolver sees what the program holds.
                self._call_children(e, scopes)
                if not isinstance(e.site, ResolverSite):
                    e.site = found.saving(e)
                return e
            if found is not None:
                if self._depth >= _DEPTH:
                    self._fail(e, SemanticError(
                        f"{self.called(*found[1:])}: expansion nested deeper "
                        f"than {_DEPTH}", e.loc), len(self.ctx.diagnostics))
                    return e
                mark = len(self.ctx.diagnostics)
                try:
                    expansion = self._expand(
                        e, found, scopes,
                        composed=getattr(e, "_built", False), whole=whole)
                    inv = self._cur[0]
                except FactError:
                    raise
                except SemanticError as err:
                    self._fail(e, err, mark)
                    return e
                # The nesting counts through every expression the
                # expansion holds, not only a macro call it is.
                if isinstance(expansion, _Placed):
                    expansion.depth += 1
                    return expansion
                self._depth += 1
                try:
                    got = self._expr(expansion, scopes,
                                     whole and not _given(expansion, inv))
                finally:
                    self._depth -= 1
                if isinstance(got, _Placed):
                    got.depth += 1
                return got
            return self._call_children(e, scopes)
        if isinstance(e, TpyIfExpr):
            e.condition = self._expr(e.condition, scopes)
            truth = unanalyzed_truth(e.condition)
            if truth is not False:
                e.then_expr = self._expr(e.then_expr, scopes)
            if truth is not True:
                e.else_expr = self._expr(e.else_expr, scopes)
            return e
        if isinstance(e, TpyBinOp) and e.op in ("&&", "||"):
            e.left = self._expr(e.left, scopes)
            # The right operand of `False and X` / `True or X` is skipped,
            # as prescan's decider skips it.
            if unanalyzed_truth(e.left) is not (e.op == "||"):
                e.right = self._expr(e.right, scopes)
            return e
        if isinstance(e, (TpyListComprehension, TpySetComprehension,
                          TpyGeneratorExpression, TpyDictComprehension)):
            gens = e.generators
            targets: set[str] = set()
            for g in gens:
                targets.add(g.var)
                targets.update(n for n in (g.unpack_vars or []) if n)
            inner = [*scopes, MacroScope("comp", frozenset(targets))]
            for i, g in enumerate(gens):
                g.iterable = self._expr(g.iterable,
                                        scopes if i == 0 else inner)
                g.conditions = [self._expr(c, inner) for c in g.conditions]
            for a, x in _slots(e):
                if a not in ("generators", *_SKIP_FIELDS):
                    u = self._value(x, inner, False)
                    if u is not x:
                        setattr(e, a, u)
            return e
        if isinstance(e, TpyLambda):
            inner = MacroScope("lambda", frozenset(e.param_names))
            e.body = self._expr(e.body, [*scopes, inner])
            return e
        self._generic(e, scopes, False)
        return e

    def _call_children(self, e: TpyCall | TpyMethodCall,
                       scopes: list[MacroScope]) -> TpyExpr:
        alt = e.subscript_callee
        if isinstance(e, TpyCall):
            if not isinstance(e.func, TpyName):
                e.func = self._expr(e.func, scopes)
        else:
            old = e.obj
            e.obj = self._expr(e.obj, scopes)
            # The indexed-callee alternative is built over the call's own
            # receiver: it keeps holding the one receiver node.
            if (isinstance(alt, TpySubscript)
                    and isinstance(alt.obj, TpyFieldAccess)
                    and alt.obj.obj is old):
                alt.obj.obj = e.obj
        if isinstance(alt, TpySubscript):
            alt.index = self._expr(alt.index, scopes)
        # Operands are replaced in place: the call's layout stays.
        for i, a in enumerate(e.args):
            e.args[i] = self._expr(a, scopes)
        for k, v in e.kwargs.items():
            e.kwargs[k] = self._expr(v, scopes)
        if e.double_star_unpack is not None:
            self._generic(e, scopes, False, only=("double_star_unpack",))
        return e

    # -- expansion -----------------------------------------------------

    def _fail(self, call: TpyCall | TpyMethodCall, err: SemanticError,
              mark: int) -> None:
        held = self.ctx.diagnostics[mark:]
        del self.ctx.diagnostics[mark:]
        call.site = FailedSite(err, held)

    def _expand(self, call: TpyCall | TpyMethodCall,
                found: tuple[Callable, str, str], scopes: list[MacroScope],
                constant: bool = False,
                composed: bool = False, whole: bool = False
                ) -> 'TpyExpr | _Placed':
        macro_fn, mod, name = found
        qname = f"{mod}.{name}"
        self.an.calls._ensure_call_macro_deps(mod)
        if call.double_star_unpack is not None or any(
                isinstance(a, TpyStarUnpack) for a in call.args):
            raise SemanticError(
                f"call macro '{name}': '*' / '**' arguments are not "
                f"supported at a macro call", call.loc)
        inner = next((s for s in reversed(scopes) if s.kind == "def"), None)
        mctx = CallMacroContext(
            self.ctx, loc=call.loc,
            func=inner.func if inner else None,
            record=inner.record if inner else None,
            caller_scopes=scopes)
        inv = object()
        mctx._inv = inv
        constant = mctx._constant = constant or self._constant > 0
        mctx._composed = composed
        mctx._forms = _Forms(self, mod, name, inv)
        self._cur = (inv, scopes, name)
        if self._depth == 0:
            # The program's own call: what it expands to counts from here.
            around = self._walking
            self._spent = (self._helper_spent.get(around) if around is not None
                           else None) or _Spent()
        mctx._emitter = self.emit_function
        self._emit_mod = mod
        args, kwargs = fresh_copy([call.args, call.kwargs])
        args = [self._macro_arg(a, scopes, name) for a in args]
        kwargs = {k: self._macro_arg(v, scopes, name)
                  for k, v in kwargs.items()}
        mctx._args = [*args, *kwargs.values()]
        mctx._arg_names = _param_names(macro_fn, len(args), kwargs)
        for i, m in enumerate(mctx._args):
            m.position = i
            _stamp(m.expr, inv)
        # What `ctx.bind` stands for: the macro may edit what it is handed.
        written = [*call.args, *call.kwargs.values()]
        with self.an.allocating(), handed(mctx, name, "call", name):
            result = expand_call_macro(macro_fn, mctx, args, kwargs, qname,
                                       call.loc)
            block = isinstance(result, MacroBlock)
            inst = _Install(self, inv, name, call.loc, scopes, block=block)
            if mctx._bound and not block:
                raise inst.err("binds an argument (ctx.bind), which needs "
                               "statements: return ast.block(...)")
            try:
                FieldInfo.commit_all(mctx._views)
                result = hand_over(call.loc, result)
            except MacroError as e:
                # The macro has returned: its refusal is the compile error.
                raise e.compile_error(call.loc) from None
            if block:
                self._place(inst, mctx, written, result, scopes)
        if block and not whole:
            raise inst.err(
                "expands to statements, which is supported only where the "
                "call stands alone or is the whole operand of 'return'")
        result = inst.run(result)
        unshare(result)
        if block:
            inst.check_block(result.stmts, inst.names_bound())
        # Types a quote spells (`f[int32](x)`) resolve in the calling
        # module under the calling def's type parameters, as the parser
        # resolves written ones; in a body, one that does not resolve yet
        # waits for the strict walk at close, which a constant initializer
        # (analyzed before it) does not.
        type_params = _type_param_scope(scopes)
        value = result.result if block else result
        if block:
            _walk_body(result.stmts, type_params, self.ctx.parser_resolver,
                       strict=constant)
        if value is not None:
            _walk_expr_calls(value, type_params, self.ctx.parser_resolver,
                             strict=constant)
        self._spent.nodes += _count(result)
        if self._spent.nodes > _NODE_CAP:
            raise SemanticError(
                f"{self.called(mod, name)}: expansions exceed {_NODE_CAP} nodes",
                call.loc)
        if block:
            loc = call.loc and dataclasses.replace(
                call.loc, builtin=name if self.is_builtin(mod, name) else "")
            return _Placed(result, name, inv, loc)
        return result

    def _place(self, inst: '_Install', mctx: CallMacroContext,
               written: list[TpyExpr], block: MacroBlock,
               scopes: list[MacroScope]) -> None:
        """Decide for each argument the macro bound whether the block reads
        it as written or through a variable set before the block."""
        def fixed(e: TpyExpr, asked: Any = None) -> bool:
            return (self._never_changes(e, scopes) if asked is None
                    else asked == STR and isinstance(e, TpyStrLiteral))
        reads = _single_reads(self, block) if mctx._in_place else {}
        still = [fixed(e) or self._held_local(e, scopes) for e in written]
        # A type asked for is a conversion, which can raise, or copy what a
        # later argument changes.
        typed = {i for i, (_, t) in mctx._bound.items() if t is not None}
        quiet = [s and (i not in typed or fixed(e))
                 for i, (e, s) in enumerate(zip(written, still))]
        for i, (b, asked) in sorted(mctx._bound.items()):
            arg = fresh_copy(written[i])
            _stamp(arg, inst.inv)
            once = None
            if i in mctx._in_place and asked is None and (
                    # Nothing runs between an argument and the first thing the
                    # block does, where the others only hold a value.
                    still[i] or all(quiet[:i] + quiet[i + 1:])
                    and _runs_first(self, block, b)):
                once = reads.get(b)
            inst.arguments[b] = _Argument(arg, asked, fixed(written[i], asked), once)

    @staticmethod
    def _held_local(e: TpyExpr, scopes: list[MacroScope]) -> bool:
        """Whether `e` is a local that keeps its value while a block of the
        call runs: no code that runs later assigns it, and no other argument,
        as the parser refuses a `:=` beside a use of its name."""
        scope = _binding_scope(e.name, scopes) if isinstance(e, TpyName) else None
        return scope is not None and e.name not in scope.shared

    def _never_changes(self, e: TpyExpr, scopes: list[MacroScope]) -> bool:
        """Whether an argument has the same value wherever it is read: a
        constant written out (a literal, or number literals under
        `_constant_number`; it takes its type from where it is read, as in
        written code), a lambda (the parser refuses defaults, which would run
        at each place), or the name of a function, class or module, bare or
        through a module (`m.f`). Any other constant, a `Final`'s name
        included, gets a variable."""
        if _constant_number(e) or isinstance(e, (
                TpyStrLiteral, TpyBytesLiteral, TpyBoolLiteral,
                TpyNoneLiteral, TpyLambda)):
            return True
        path = name_path(e)
        if path is None:
            return False
        root, *members = path
        scope = _binding_scope(root, scopes)
        if scope is not None:
            return not members and root in scope.defs
        if root in (_type_param_scope(scopes) or ()):
            return not members
        held = self.ctx.global_ns.lookup(root)
        if held is None:
            return False
        if members:
            if self.ctx.module_of_bound_path(held, root, members, e.loc) is not None:
                return True
            module = self.ctx.module_of_bound_path(held, root, members[:-1], e.loc)
            return (module is not None
                    and self._no_variable(module, members[-1]))
        if held.kind is BindingKind.IMPORTED_NAME:
            return self._no_variable(*held.import_source)
        return held.kind in (BindingKind.FUNCTION, BindingKind.RECORD,
                             BindingKind.ENUM, BindingKind.MODULE,
                             BindingKind.TYPE_PARAM)

    def _no_variable(self, module: str, name: str) -> bool:
        """Whether `name` of `module` is a function, class or module there,
        or where it is re-exported from."""
        hit = walk_attribute_chain(self.ctx, module, name, lambda _b: True)
        return hit is not None and hit[2].kind is not SymbolKind.VARIABLE

    def _macro_arg(self, a: TpyExpr, scopes: list[MacroScope],
                   macro: str) -> MacroArg:
        parts = None
        if isinstance(a, TpyFString):
            parts = [MacroFStringPart(
                expr=p.expr, format_spec=p.format_spec,
                conversion=p.conversion,
                is_static_str=self._is_static(p.expr, scopes))
                for p in a.parts if isinstance(p, TpyFStringValue)]
        elif isinstance(a, TpyName) and self._is_static(a, scopes):
            # A whole `Final[str]` argument reads as a one-part f-string.
            parts = [MacroFStringPart(expr=a, format_spec=None,
                                      conversion=None, is_static_str=True)]
        return SyntaxMacroArg(expr=a, type=None, _fstring_parts=parts,
                              _macro=macro)

    def _is_static(self, e: TpyExpr, scopes: list[MacroScope]) -> bool:
        """`_is_static_str` read in the caller's scopes: a local of the
        call's name shadows a module `Final[str]`."""
        if isinstance(e, TpyName) and _is_local(e.name, scopes):
            return False
        body = self._class_body_binding(e)
        if body is not None:
            # A class constant's initializer reads the class's own constant
            # of that name first.
            return (body.constant is not None
                    and body.constant.kind == ConstantKind.FINAL
                    and _is_str_like(_strip(body.type)))
        if isinstance(e, TpyIfExpr):
            return (self._is_static(e.then_expr, scopes)
                    and self._is_static(e.else_expr, scopes))
        return _is_static_str(e, self.ctx)

    def _class_body_binding(self, e: TpyExpr) -> Any:
        """In a class constant's initializer, what the class body binds a
        name to (its earlier constants come before the module's names)."""
        ns = self.ctx.func.current_ns
        if not (self._constant and ns is not None and ns.class_body
                and isinstance(e, TpyName) and isinstance(e.name, str)):
            return None
        return ns.lookup_local(e.name)

    # -- forms ---------------------------------------------------------

    def shadowed(self, name: str, scopes: list[MacroScope],
                 binders: list[tuple[frozenset[str], Any]],
                 callee: bool = False) -> bool:
        """Whether a binding at the installed position spells `name`: an
        expansion binder around it, a local of the call's scopes, or the
        calling module's own binding (its statements, an import, a star
        import, a `type` alias outside callee position) -- not a class
        attribute."""
        if any(name in names for names, _ in binders):
            return True
        if _is_local(name, scopes) or self.ctx.parser_resolver.chain.binds_variable(name) \
                or name in self._global_decls():
            return True
        if not callee and self.ctx.bound_alias(name) is not None:
            # A `type` alias reaches only module_attributes, and a bare type
            # operand reads it before the builtin of that spelling; a call
            # resolves the builtin callee whatever alias spells it.
            return True
        binding = self.ctx.global_ns.lookup(name)
        if binding is None or binding.kind == BindingKind.BUILTIN:
            return False
        src = binding.import_source
        builtin = self.ctx.builtins_ns.lookup_local(name)
        if src is not None and builtin is not None \
                and builtin.import_source is not None \
                and self._definer(*src) == self._definer(
                    *builtin.import_source):
            # An import of the builtin itself (`from m import *` of a module
            # that sees it), not a binding of the caller's own.
            return False
        parent = self.ctx.global_ns.parent
        return not (parent is not None and parent.lookup(name) is binding)

    def _definer(self, mod: str, name: str) -> tuple[str, str]:
        """Where `mod`'s binding of `name` is defined, through re-exports."""
        seen: set[tuple[str, str]] = set()
        cur = (mod, name)
        while cur not in seen:
            seen.add(cur)
            nxt = resolve_definer(self.ctx.registry, *cur)
            if nxt == cur:
                break
            cur = nxt
        return cur

    def _global_decls(self) -> frozenset[str]:
        """Names some def of the module declares `global` (it may bind
        them at module scope)."""
        if self._globals_cache is None:
            module = self.an._module
            self._globals_cache = frozenset().union(*(
                global_names_in(f)[0] for f in (
                    *module.functions, *(m for r in module.all_records() for m in r.methods))))
        return self._globals_cache

    # -- helpers emitted by call macros ----------------------------------

    def emit_function(self, name: str, params: list, return_type: Any,
                      body: list, loc: Any) -> Helper:
        """A private helper per (macro module, name, definition), keyed on
        the definition's structure (binders numbered by identity, literals
        kept). Every emission is validated in its own call (the body takes
        caller values only through its parameters); an identical definition
        shares the one function. The handle is this call's: its parameter
        binders map to the shared function's parameters."""
        mod = self._emit_mod
        inv, scopes, macro = self._cur
        if not self.emitting:
            raise SemanticError(
                f"{self.called(mod, macro)} emits a function in a constant "
                f"initializer, which no later pass registers", loc)
        for p, _t in params:
            if not isinstance(p, Binder):
                raise SemanticError(
                    f"{self.called(mod, macro)} emits '{name}' with parameter "
                    f"{_show(p)}; a helper parameter is a generated name "
                    f"from ast.fresh_tmp()", loc)
        body = hand_over(loc, list(body))
        key = _struct_key((params, return_type, body))
        # A helper is a module-level function: no scope of the call is in
        # force inside its body.
        inst = _Install(self, inv, macro, loc, [module_scope()],
                        helper=True)
        own = [(inst.binder(p, bind=True), t) for p, t in params]
        installed = inst.run(list(body))
        inst.finish()
        defs = self.emitted_defs.setdefault(f"{mod}.{name}", [])
        prior = next((d for k, d in defs if k == key), None)
        if prior is not None:
            token, toks = prior
        else:
            token = self.an.name_allocator.token("h", name, inst.macros)
            toks = [tok for tok, _ in own]
            unshare(installed)
            func = TpyFunction(name=token, params=own,
                               return_type=return_type, body=installed)
            note_globals(func)
            func.loc = loc
            defs.append((key, (token, toks)))
            self.emitted[token] = f"{mod}.{name}"
            self.an._module.functions.append(func)
            self._spent.nodes += _count(installed)
            self._helper_spent[func] = self._spent
            self.staged[token] = func
            self._unregistered.append(func)
        helper = Helper(name, token)
        helper.inv = inv
        helper.labels = {p: tok for (p, _), tok in zip(params, toks)}
        return helper

    def _register(self, funcs: list[TpyFunction]) -> None:
        if not funcs:
            return
        with self.an.registrar.late_group() as group:
            for func in funcs:
                # A helper's name is a minted token: its one declaration.
                self.an.registrar.register_function(func,
                                                    unique_declaration=True)
                group.functions.append(func)

    def seal(self) -> None:
        """After the last body-producing pass: check no handle was left as
        text and no other module's generated name was reused, then register
        the emitted helpers."""
        alloc = self.an.name_allocator
        if alloc.touched:
            left = find_left(self.an._module, (Binder, Helper),
                             foreign=alloc)
            if left is not None:
                tok, where = left
                if isinstance(tok, Tok) and tok.owner is not alloc:
                    raise SemanticError(
                        f"a macro reused a generated name ({tok.hint!r}) "
                        f"made for another module",
                        getattr(where, "loc", None))
                raise SemanticError(
                    f"a macro used the generated name of "
                    f"{getattr(tok, 'hint', None) or tok.name!r} as text "
                    f"(a string or a non-name field)",
                    getattr(where, "loc", None))
        funcs, self._unregistered = self._unregistered, []
        self._register(funcs)

    def publish(self, use: HelperUse, loc: Any) -> None:
        if self.ctx.trial_depth:
            # Only an analysis that commits publishes a helper: a trial's
            # use neither compiles it nor meets its rival definitions.
            return
        private = use.helper
        if self.staged.pop(private, None) is None:
            return
        qname = self.emitted[private]
        name = qname.rsplit(".", 1)[1]
        self.published.setdefault(qname, set()).add(private)
        if len(self.published[qname]) > 1:
            raise SemanticError(
                f"call macros emit '{name}' with two different definitions "
                f"that the program both uses", loc)

    def is_helper(self, name: str) -> bool:
        """Whether `name` is a helper a call macro emitted here."""
        return name in self.emitted

    def is_staged(self, func: TpyFunction) -> bool:
        return self.staged.get(func.name) is func

    def macro_module_alias(self, mod: str) -> str:
        return f"<mm:{mod}>"

    def hidden_dep_alias(self, dep: str) -> str:
        alias = f"<md:{dep}>"
        if alias not in self._hidden_deps:
            self._hidden_deps[alias] = dep
            self.ctx.macro_ns.bind_module(dep, alias=alias)
        return alias


@dataclass(frozen=True)
class _ChainRefusal:
    msg: str


class _Forms:
    """The module / builtin forms one invocation hands out."""

    def __init__(self, ex: CallExpander, mod: str, macro: str,
                 inv: object) -> None:
        self.ex = ex
        self.mod = mod
        self.macro = macro
        self.inv = inv

    def module_form(self, name: str | None, loc: Any) -> TpyExpr:
        reg = self.ex.registry
        target = name or self.mod
        if name is not None and name not in dict(reg.get_deps(self.mod)):
            raise MacroError(
                f"ctx.module({name!r}): '{name}' is not a macro_deps "
                f"module of macro module '{self.mod}'")
        ref = TpyName(_module_alias(target), loc=loc)
        ref._tpyc_origin = Origin(self.inv, None, "module", target, self.mod)
        return ref

    def builtin_form(self, name: str, loc: Any) -> TpyExpr:
        ns = self.ex.ctx.builtins_ns
        if not ((ns is not None and ns.lookup_local(name) is not None)
                or hasattr(_py_builtins, name)):
            raise MacroError(f"ctx.builtin({name!r}): no builtin '{name}'")
        module = self.ex.registry.loaded_module(self.mod)
        own = getattr(module, name, None)
        if own is not None and own is not getattr(_py_builtins, name, None):
            # The fallback would call the module's own binding: refused, a
            # fallback spelling `builtins.len` included (loud, never silent).
            raise MacroError(
                f"ctx.builtin({name!r}): macro module '{self.mod}' binds "
                f"'{name}' itself, so its CPython fallback may not call the "
                f"builtin; rename the module's '{name}'")
        ref = TpyName(name, loc=loc)
        ref._tpyc_origin = Origin(self.inv, None, "builtin", name, self.mod)
        return ref


def _module_alias(target: str) -> str:
    return f"<mod:{target}>"


# Builtins the frozen lowering recognizes by their spelling (TODO.md, the
# `[thir] RULE` entry): a shadowed one cannot take the bound-callee form
# (BUGS.md#macro-built-print-under-caller-binding).
_SPELLED_BUILTINS = frozenset(("print", "iter"))
_NO_WALK = frozenset((
    "macro_expansion", "dunder_call", "binding", "read", "stands_for",
    "walrus", "frame_func", "frame_creation", "head", "loc", "type",
    "call_type", "type_args", "site",
))


def _show(v: Any) -> str:
    """A name or value a message quotes, in Python terms (a generated
    name by its hint, which the macro wrote)."""
    if isinstance(v, TpyName):
        return _show(v.name)
    if isinstance(v, Tok):
        return f"the generated name '{v.hint}'"
    if isinstance(v, str):
        return f"'{v}'"
    if isinstance(v, Binder):
        return "a generated name"
    if isinstance(v, Helper):
        return f"helper '{v.name}'"
    return "an expression"


def _comp_targets(e: Any) -> frozenset[str]:
    out: set[str] = set()
    for g in e.generators:
        for v in [g.var, *(g.unpack_vars or [])]:
            if isinstance(v, str):
                out.add(v)
    return frozenset(out)


def _stamp(root: Any, inv: object) -> None:
    """Mark every node of a call's argument syntax as pasted by invocation
    `inv`: its fields as written, and the binder occurrence binding
    each read (and enclosing each walrus target) inside the argument."""
    def walk(v: Any, binders: list[tuple[frozenset[str], Any]],
             lam: Any) -> None:
        if isinstance(v, (list, tuple)):
            for x in v:
                walk(x, binders, lam)
            return
        if isinstance(v, dict):
            for x in v.values():
                walk(x, binders, lam)
            return
        if not is_editable_node(v):
            return
        mark_node(v)
        bound = None
        if isinstance(v, TpyName):
            bound = next((n for names, n in reversed(binders)
                          if v.name in names), None)
        elif isinstance(v, TpyNamedExpr):
            bound = lam
        prior = getattr(v, "_tpyc_origin", None)
        if prior is not None and prior.form in ("module", "builtin"):
            # A form an outer expansion built stays that form when an inner
            # macro is handed it.
            v._tpyc_origin = Origin(inv, None, prior.form, prior.target,
                                    prior.owner)
        else:
            v._tpyc_origin = Origin(inv, bound)
        if isinstance(v, TpyLambda):
            walk(v.body, [*binders, (frozenset(v.param_names), v)], v)
            return
        if comp_scope(v) is not None:
            inner = [*binders, (_comp_targets(v), v)]
            for i, g in enumerate(v.generators):
                g._tpyc_origin = Origin(inv)
                mark_node(g)
                walk(g.iterable, binders if i == 0 else inner, lam)
                walk(g.conditions, inner, lam)
            for a, x in _slots(v):
                if a != "generators" and a not in _NO_WALK:
                    walk(x, inner, lam)
            return
        for a, x in _slots(v):
            if a not in _NO_WALK:
                walk(x, binders, lam)
    walk(root, [], None)


def _struct_key(v: Any) -> Any:
    """A helper definition's identity: its structure with each binder
    numbered by first appearance (by identity), each form by what it names,
    every literal and other text kept."""
    order: dict[int, int] = {}

    def label(k: Any, labels: dict) -> Any:
        # A helper keyword by the parameter it names in that helper.
        if isinstance(k, Binder) and k in labels:
            return ("L", id(labels[k]))
        return key(k)

    def key(x: Any) -> Any:
        if isinstance(x, Binder):
            return ("B", order.setdefault(id(x), len(order)))
        if isinstance(x, Helper):
            # A referenced helper by its canonical definition (the shared
            # function's generated name), not its requested name.
            return ("H", x.name, id(x.token))
        if isinstance(x, (list, tuple)):
            return (type(x).__name__, tuple(key(e) for e in x))
        if isinstance(x, dict):
            return ("d", tuple((key(k), key(e)) for k, e in x.items()))
        if is_parse_node(x):
            o = getattr(x, "_tpyc_origin", None)
            tag = (o.form, o.target, o.owner) if o is not None and o.form \
                else (("pasted", id(x)) if o is not None else ())
            callee = getattr(x, "func", None) if isinstance(x, TpyCall) \
                else None
            labels = (callee.name.labels if isinstance(callee, TpyName)
                      and isinstance(callee.name, Helper) else None)
            return (type(x).__name__, tag, tuple(
                (f.name, ("d", tuple((label(k, labels), key(e))
                                     for k, e in x.kwargs.items()))
                 if labels is not None and f.name == "kwargs"
                 else key(getattr(x, f.name)))
                for f in fields(x) if f.name != "loc"))
        return (type(x).__name__, repr(x))
    return key(v)


def _param_names(macro_fn: Callable, count: int,
                 kwargs: Iterable[str]) -> list[str]:
    """The macro's parameter each argument goes to, in the order written."""
    params = list(inspect.signature(macro_fn).parameters.values())[1:]
    named = [p.name for p in params
             if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    rest = next((p.name for p in params if p.kind is p.VAR_POSITIONAL), "arg")
    return [*(named[i] if i < len(named) else rest for i in range(count)),
            *kwargs]


def _constant_number(e: TpyExpr, whole: bool = False) -> bool:
    """Whether `e` is a number written out, or a sum, difference, product,
    left shift or `~` of such that cannot raise (a division, a shift by a
    negative count and a bit operation on a float can): an argument that is
    not used must run too. `whole`: a whole number."""
    if isinstance(e, TpyUnaryOp):
        return e.op in ("-", "+", "~") and _constant_number(
            e.operand, whole or e.op == "~")
    if isinstance(e, TpyBinOp):
        if e.op == "<<":
            return (_constant_number(e.left, True)
                    and isinstance(e.right, TpyIntLiteral))
        return (e.op in ("+", "-", "*") and _constant_number(e.left, whole)
                and _constant_number(e.right, whole))
    return isinstance(e, TpyIntLiteral) or (
        not whole and isinstance(e, TpyFloatLiteral))


_ASSIGNS = ("assigns to an argument; copy it to a generated name first "
            "(ast.fresh_tmp)")

# What may not stand in a macro's block, as it would act outside it.
_LEAVES = {TpyReturn: "a 'return'", TpyBreak: "a 'break'",
           TpyContinue: "a 'continue'", TpyGlobal: "a 'global'",
           TpyNonlocal: "a 'nonlocal'"}


def _given(e: TpyExpr, inv: object) -> bool:
    """Whether `e` is syntax invocation `inv` was handed in an argument, not
    what it built."""
    o = getattr(e, "_tpyc_origin", None)
    return inv is not None and o is not None and o.inv is inv


@dataclass
class _Placed:
    """An installed block on its way to the statement it stands for: the
    macro and its invocation, the call's location, and how many expansions
    led to it."""
    block: MacroBlock
    macro: str
    inv: object
    loc: SourceLocation | None
    depth: int = 0


@dataclass
class _Argument:
    """An argument the macro bound: as written, and the type it was asked at.
    `fixed`: written wherever the block reads it. `once`: written in place of
    this one read. Else a variable, which runs before the block."""
    expr: TpyExpr
    type: Any
    fixed: bool
    once: TpyName | None


def _identity(found: tuple[Callable, str, str] | ResolverSite
              ) -> tuple[str, str, str]:
    """The module, name and kind of the macro a lookup found."""
    if isinstance(found, ResolverSite):
        return found.module, found.name, "resolver macro"
    return found[1], found[2], "call macro"


def _built_callee(ex: CallExpander, call: TpyCall | TpyMethodCall) -> str:
    """What a call a macro built calls through `ctx.module` or `ctx.builtin`:
    "function" or "macro"; "" for a call of anything else."""
    method = isinstance(call, TpyMethodCall)
    form = getattr(call.obj if method else call.func, "_tpyc_origin", None)
    if form is None or form.form != ("module" if method else "builtin"):
        return ""
    mod, name = (form.target, call.method) if method else ("builtins", form.target)
    return "macro" if ex.is_macro(mod, name) else "function"


def _single_reads(ex: CallExpander, block: MacroBlock) -> dict[Binder, TpyName]:
    """Each handle that `block` reads in one place, with that read, where it
    runs with the statement holding it (a lambda or generator expression may
    run later, and a macro may read its argument anywhere)."""
    reads: dict[Binder, list[TpyName | None]] = {}
    stack: list[tuple[Any, bool]] = [([*block.stmts, block.result], False)]
    while stack:
        v, later = stack.pop()
        if isinstance(v, (list, tuple)):
            stack.extend((x, later) for x in v)
        elif isinstance(v, dict):
            stack.extend((x, later) for x in v.values())
        elif isinstance(v, TpyName) and isinstance(v.name, Binder):
            reads.setdefault(v.name, []).append(None if later else v)
        elif is_parse_node(v):
            later = (later or isinstance(v, (TpyLambda, TpyGeneratorExpression))
                     or isinstance(v, (TpyCall, TpyMethodCall))
                     and _built_callee(ex, v) == "macro")
            stack.extend((x, later) for a, x in _slots(v) if a not in _SKIP_FIELDS)
    return {b: found[0] for b, found in reads.items()
            if len(found) == 1 and found[0] is not None}


def _runs_first(ex: CallExpander, block: MacroBlock, b: Binder) -> bool:
    """Whether the first thing `block` runs is the read of `b`: the first
    operand of a call of a function. A macro may run other code first."""
    call = block.stmts[0].expr if block.stmts and isinstance(
        block.stmts[0], TpyExprStmt) else None
    if not isinstance(call, (TpyCall, TpyMethodCall)) or not call.args:
        return False
    first = call.args[0]
    return (isinstance(first, TpyName) and first.name is b
            and _built_callee(ex, call) == "function")


class _Install:
    """One traversal installing a macro's result: built nodes are copied
    and take the call's location, pasted nodes of this invocation are kept;
    every lexical field is the written one or a handle / form, and every
    pasted or anchored name resolves, where installed, to the binding it
    had at its anchor."""

    def __init__(self, ex: CallExpander, inv: object, macro: str, loc: Any,
                 scopes: list[MacroScope], helper: bool = False,
                 block: bool = False) -> None:
        self.ex = ex
        self.inv = inv
        self.macro = macro
        self.mod = ex._emit_mod
        self.loc = loc
        builtin = ex.is_builtin(self.mod, macro)
        self.block = block
        # Whether the output is a block's or, called from one, goes into it;
        # its built nodes then say which macros built them.
        self.in_block = block or loc is not None and bool(loc.macros)
        self.macros = loc.macros if loc is not None else ()
        if not builtin:
            self.macros = (macro, *self.macros)
        self.node_loc = (loc if loc is None or not self.in_block else
                         dataclasses.replace(loc, macros=self.macros,
                                             builtin=macro if builtin else ""))
        self.scopes = scopes
        self.helper = helper
        self.tokens: dict[Binder, Tok | str] = {}
        self.bound: set[int] = set()
        self._root_pos = False
        self.iter_depth = 0
        self.read: dict[int, Binder] = {}
        # What `ctx.bind` gave, in the order the caller wrote the arguments.
        self.arguments: dict[Binder, _Argument] = {}

    def err(self, msg: str) -> SemanticError:
        return SemanticError(f"{self.ex.called(self.mod, self.macro)} {msg}", self.loc)

    def binder(self, b: Binder, bind: bool) -> Tok | str:
        if bind:
            if b in self.arguments:
                raise self.err(_ASSIGNS)
            self.bound.add(id(b))
        else:
            self.read.setdefault(id(b), b)
        tok = self.tokens.get(b)
        if tok is None:
            if not self.ex.emitting:
                # A constant initializer expands outside the body window:
                # no seal follows to spell the name.
                raise self.err(
                    f"binds the fresh name '{b.hint}' in a constant "
                    f"initializer, where no generated name can be spelled")
            tok = self.tokens[b] = self.ex.an.name_allocator.token(
                "b", b.hint, self.macros)
        return tok

    def finish(self) -> None:
        for i, b in self.read.items():
            if i not in self.bound:
                raise self.err(
                    f"reads the fresh binder '{b.hint}' where the expansion "
                    f"never binds it")

    def names_bound(self) -> frozenset[str]:
        """The generated names the output binds, as plain text (a `Tok` may
        stand only where a node declares a name)."""
        return frozenset(str(t) for b, t in self.tokens.items()
                         if id(b) in self.bound)

    def rebinds(self, name: str) -> SemanticError:
        return self.err(f"rebinds '{name}' of the calling code; bind a "
                        f"generated name (ast.fresh_tmp)")

    def check_target(self, target: Any) -> None:
        """Refuse an assignment to what the macro was handed: an argument,
        or a name of the calling code it asked for."""
        if isinstance(target, TpyExpr) and _given(target, self.inv):
            o = target._tpyc_origin
            raise (self.rebinds(o.target) if o.form in ("caller", "param")
                   else self.err(_ASSIGNS))
        # A quote puts the bound expression itself where the name goes.
        if isinstance(target, TpyName) and target.name in self.arguments:
            raise self.err(_ASSIGNS)

    def check_block(self, stmts: list[TpyStmt], own: frozenset[str],
                    loops: int = 0) -> None:
        """Refuse a statement that acts on the calling code as no function's
        body could: a jump out of the block (`loops`: of its own loops
        around), a name bound that is not the output's `own`."""
        for s in stmts:
            word = _LEAVES.get(type(s))
            if word and not (loops and isinstance(s, (TpyBreak, TpyContinue))):
                raise self.err(f"expands to {word}, which would act on the "
                               f"calling code")
            name = (s.name if isinstance(s, TpyVarDecl) else
                    s.target.name if isinstance(s, TpyAugAssign)
                    and isinstance(s.target, TpyName) else None)
            if name is not None and name not in own:
                raise self.rebinds(name)
            if isinstance(s, (TpyWhile, TpyForEach)):
                self.check_block(s.body, own, loops + 1)
                self.check_block(s.orelse, own, loops)
                continue
            for b in s.sub_bodies():
                self.check_block(b, own, loops)

    def run(self, v: Any) -> Any:
        if isinstance(v, MacroBlock):
            out = MacroBlock([self.node(s, [], None, False) for s in v.stmts],
                             None if v.result is None
                             else self.node(v.result, [], None, False))
            out.stmts[:0] = self.place_arguments()
            self.finish()
            return out
        if not self.helper:
            out = self.node(v, [], None, False)
            self.finish()
            return out
        return [self.node(stmt, [], None, False) for stmt in v]

    def place_arguments(self) -> list[TpyStmt]:
        """The variables for what `ctx.bind` was given and is not written in
        place, set in the order the caller wrote the arguments."""
        given, self.arguments = self.arguments, {}
        out = []
        for b, arg in given.items():
            if arg.fixed or arg.once is not None:
                continue
            decl = self.node(build.var_decl(b, arg.type, arg.expr), [], None, False)
            # An error in the argument is the caller's, not the macro's.
            decl.loc = arg.expr.loc
            self.ex.an.name_allocator.mark_argument(
                str(self.tokens[b]), checked=arg.type is not None)
            out.append(decl)
        return out

    def check_inv(self, o: Origin) -> None:
        if o.form in ("module", "builtin"):
            # A form names a module or a builtin, nothing of the call: a
            # macro may cache it (its module's macro_deps are checked).
            return
        if self.helper and o.form in ("", "caller", "param"):
            what = ("the call's argument syntax" if o.form == "" else
                    f"a reference to the caller's '{o.target}'")
            raise self.err(f"puts {what} into an emitted helper; pass it to "
                           f"the helper as an argument")
        if o.inv is self.inv:
            return
        raise self.err("returns syntax of another call (a node kept from an "
                       "earlier expansion); build it anew or paste this "
                       "call's arguments")

    def node(self, v: Any, binders: list, lam: Any, callee: bool) -> Any:
        if isinstance(v, list):
            return [self.node(x, binders, lam, False) for x in v]
        if isinstance(v, tuple):
            return tuple(self.node(x, binders, lam, False) for x in v)
        if isinstance(v, dict):
            return {k: self.node(x, binders, lam, False) for k, x in v.items()}
        if isinstance(v, _HANDLES):
            raise self.err(f"puts {_show(v)} where an expression belongs; "
                           f"read it with ast.name() or call it with "
                           f"ast.call()")
        if isinstance(v, MacroBlock):
            raise self.err("puts an ast.block inside other syntax; a block "
                           "is only what the macro returns")
        if not is_editable_node(v) or is_bound_callee(v):
            return v
        if isinstance(v, TpyName) and isinstance(v.name, Binder):
            arg = self.arguments.get(v.name)
            if arg is not None and (arg.fixed or arg.once is v):
                self.bound.add(id(v.name))
                v = fresh_copy(arg.expr)
                if arg.type is not None:
                    # Checked here, so nothing said of the call around is
                    # about it.
                    v.loc = self.node_loc
        elif self.block and isinstance(v, (TpyAssign, TpyAugAssign)):
            self.check_target(v.target)
        # Only the node directly at a member access's root is in root
        # position, not what that node holds.
        root_pos, self._root_pos = self._root_pos, False
        o: Origin | None = getattr(v, "_tpyc_origin", None)
        if o is not None:
            self.check_inv(o)
        pasted = o is not None and o.form == ""
        if pasted and isinstance(v, (TpyCall, TpyMethodCall)) and \
                not left_as_given(v, *callee_fields(v)):
            # The macro replaced a pasted call's callee: the call it now
            # makes is the macro's, not the caller's.
            v._built = True
        if not pasted and isinstance(v, TpyCall) and isinstance(
                v.func, TpyFieldAccess):
            # `m.f(..)` / `m.f[T](..)` built as a call of an attribute: the
            # shape the parser gives the same text, a method-style call.
            alt = v.subscript_callee
            v = TpyMethodCall(obj=v.func.obj, method=v.func.field,
                              args=v.args, kwargs=v.kwargs,
                              double_star_unpack=v.double_star_unpack,
                              type_args=tuple(v.type_args),
                              type_args_parse_error=v.type_args_parse_error,
                              subscript_callee=None if alt is None else
                              TpySubscript(obj=TpyFieldAccess(
                                  obj=v.func.obj, field=v.func.field),
                                  index=alt.index, loc=alt.loc),
                              loc=v.loc)
        if pasted:
            new = v
        else:
            new = copy.copy(v)
            new._built = True
            if self.loc is not None and (
                    isinstance(new, (TpyExpr, TpyStmt))
                    or self.block and hasattr(new, "loc")):
                new.loc = self.node_loc
                if self.block:
                    for f, t in _slots(new):
                        if isinstance(t, _REF_TYPES):
                            setattr(new, f, ref_at(t, self.node_loc))
        word = None if pasted else (
            "a 'yield'" if isinstance(new, TpyYield) else
            "an 'await'" if self.in_block and isinstance(new, TpyAwait) else
            "an 'async for'" if isinstance(new, TpyForEach) and new.is_async
            else "an 'async with'" if isinstance(new, TpyWith) and new.is_async
            else None)
        if word is not None:
            raise self.err(f"expands to {word} outside its arguments")
        if isinstance(new, TpyNamedExpr) and not pasted:
            # A walrus the caller wrote was judged by the parser's order
            # rule; one a macro builds has no written statement to judge.
            raise self.err(
                "cannot build ':='; bind with ast.fresh_tmp and an "
                "assignment, or emit a helper")
        if self.block and isinstance(new, TpyNestedDef):
            raise self.err("expands to a 'def', which a block cannot hold; "
                           "emit it with ctx.emit_function")
        lex = lexical_fields(new)
        for f, kind in lex.items():
            val = getattr(new, f)
            if kind == "labels":
                helper = (new.func.name if isinstance(new, TpyCall)
                          and isinstance(new.func, TpyName)
                          and isinstance(new.func.name, Helper) else None)
                if helper or any(isinstance(k, _HANDLES) for k in val):
                    val = {self.label(k, helper): x for k, x in val.items()}
                setattr(new, f, val)
                continue
            if o is not None and o.form in ("", "caller", "param") \
                    and left_as_given(v, f):
                continue
            if o is not None and o.form in ("caller", "param"):
                raise self.err(
                    f"edits the name of its reference to the caller's "
                    f"'{o.target}'")
            setattr(new, f, self.lexical(new, f, kind, val, binders))
        if isinstance(new, TpyName):
            return self.read_name(new, o, binders, callee, root_pos)
        if isinstance(new, TpyNamedExpr) and self.iter_depth:
            raise self.err(
                "puts an assignment expression into a comprehension's "
                "iterable, which Python does not allow")
        if isinstance(new, TpyNamedExpr) and pasted and o.bound is not lam:
            raise self.err(f"moves the walrus binding '{new.target}' out of "
                           f"the scope it was written in")
        if isinstance(new, TpyLambda):
            new.body = self.node(
                new.body, [*binders, (frozenset(new.param_names), new)],
                new, False)
            return new
        if getattr(new, "generators", None):
            gens = new.generators = [self.gen(g) for g in new.generators]
            inner = [*binders, (_comp_targets(new), new)]
            for i, g in enumerate(gens):
                self.iter_depth += 1
                try:
                    g.iterable = self.node(g.iterable,
                                           binders if i == 0 else inner, lam,
                                           False)
                finally:
                    self.iter_depth -= 1
                g.conditions = [self.node(c, inner, lam, False)
                                for c in g.conditions]
            for a, x in _slots(new):
                if a != "generators" and a not in _NO_WALK:
                    setattr(new, a, self.node(x, inner, lam, False))
            return new
        for a, x in _slots(new):
            if a in _NO_WALK or a == "subscript_callee" or (
                    a in lex and lex[a] != "labels"):
                continue
            if a == "obj" and isinstance(new, (TpyMethodCall,
                                               TpyFieldAccess)):
                self._root_pos = True
                try:
                    setattr(new, a, self.node(x, binders, lam, False))
                finally:
                    self._root_pos = False
                continue
            if isinstance(new, TpyCall) and a == "func":
                setattr(new, a, self.node(x, binders, lam, True))
                use = getattr(new.func, "helper_use", None)
                if use is not None:
                    new.site = use
                continue
            setattr(new, a, self.node(x, binders, lam, False))
        if isinstance(new, (TpyCall, TpyMethodCall)):
            self._subscript(new, pasted, binders, lam)
        if isinstance(new, (TpyMethodCall, TpyFieldAccess)):
            self.check_module_member(new)
        return new

    def _subscript(self, new: Any, pasted: bool, binders: list,
                   lam: Any) -> None:
        """The indexed-callee alternative of `f[x](..)`: its index is an
        expression installed like any other (sema decides, as for written
        code, whether `x` is a type argument or an index), over the call's
        own receiver."""
        alt = new.subscript_callee
        if alt is None:
            return
        if not pasted:
            alt = new.subscript_callee = copy.copy(alt)
        if isinstance(new, TpyMethodCall) and isinstance(alt.obj,
                                                         TpyFieldAccess):
            # Over the call's own receiver and method (a macro may have
            # retargeted either).
            if alt.obj.obj is not new.obj or alt.obj.field != new.method:
                alt.obj = TpyFieldAccess(obj=new.obj, field=new.method,
                                         loc=alt.obj.loc)
        else:
            alt.obj = self.node(alt.obj, binders, lam, False)
        if new.type_args and self._type_spelling(alt.index, binders):
            # `f[int32](..)` written in a quote: the index spells the type
            # arguments, which resolve as written types do.
            return
        alt.index = self.node(alt.index, binders, lam, False)

    def _type_spelling(self, index: Any, binders: list) -> bool:
        """Whether a built subscript index is only names of types (the
        macro's own spelling, no node of the call or a form)."""
        names = (index.elements if isinstance(index, TpyTupleLiteral)
                 else [index])
        return all(
            isinstance(n, TpyName) and isinstance(n.name, str)
            and getattr(n, "_tpyc_origin", None) is None
            and not any(n.name in names for names, _ in binders)
            and not _is_local(n.name, self.scopes)
            and self.ex.ctx.type_ref(n) is not None
            for n in names)

    def label(self, k: Any, helper: Any = None) -> Any:
        labels = getattr(helper, "labels", None) or {}
        if isinstance(k, Binder) and k in labels:
            # A helper parameter's keyword: the helper's own spelling of it.
            return labels[k]
        if helper is not None:
            raise self.err(
                f"passes keyword {_show(k)} to an emitted helper; a helper "
                f"parameter's keyword is its generated name from "
                f"ast.fresh_tmp()")
        raise self.err("uses a generated name as the keyword of a call that "
                       "is not an emitted helper's")

    def check_module_member(self, e: Any) -> None:
        """A member read off a module form: of a macro module, only one of
        its call macros / resolvers (re-expanded); of a dependency, any."""
        obj = e.obj
        o = (getattr(obj, "_tpyc_origin", None) if isinstance(obj, TpyName)
             else None)
        if o is None or o.form != "module":
            return
        reg = self.ex.registry
        member = e.method if isinstance(e, TpyMethodCall) else e.field
        if o.target in reg.loaded_module_names():
            if not isinstance(e, TpyMethodCall) or (
                    reg.get_call_macro(o.target, member) is None
                    and reg.get_resolver_macro(o.target, member) is None):
                raise self.err(
                    f"names '{member}' of macro module '{o.target}', which "
                    f"is not one of its call macros; an expansion can name "
                    f"only compiled code")

    def gen(self, g: Any) -> Any:
        o = getattr(g, "_tpyc_origin", None)
        if o is not None:
            self.check_inv(o)
        pasted = o is not None and o.form == ""
        new = g if pasted else copy.copy(g)
        lex = lexical_fields(new)
        for f, kind in lex.items():
            val = getattr(new, f)
            if pasted and left_as_given(new, f):
                continue
            setattr(new, f, self.lexical(new, f, kind, val, []))
        return new

    def lexical(self, node: Any, f: str, kind: str, val: Any,
                binders: list) -> Any:
        if val is None:
            return val
        if isinstance(val, list):
            return [self.one(node, f, kind, x, binders) for x in val]
        if isinstance(val, dict):
            # Names held as keys (`TpyTupleUnpack.declared_types`).
            return {self.one(node, f, kind, k, binders): x
                    for k, x in val.items()}
        if isinstance(val, tuple) and kind != "params":
            return tuple(self.one(node, f, kind, x, binders) for x in val)
        if isinstance(val, TpyFieldAccess) and f == "exception_path":
            return self.one(node, f, kind, val, binders)
        return self.one(node, f, kind, val, binders)

    def one(self, node: Any, f: str, kind: str, x: Any,
            binders: list) -> Any:
        if x is None:
            return x
        if kind == "params" and isinstance(x, tuple):
            return (self.one(node, f, "bind", x[0], binders), *x[1:])
        if isinstance(x, Binder):
            return self.binder(x, bind=kind != "read")
        if isinstance(x, Helper):
            if kind != "read":
                raise self.err(f"binds helper '{x.name}'")
            if getattr(x, "inv", None) is not self.inv:
                raise self.err(
                    f"uses the handle of helper '{x.name}' outside the call "
                    f"that emitted it; emit it in this call")
            if isinstance(node, TpyName):
                node.helper_use = HelperUse(x.token)
            return x.token
        if isinstance(x, TpyFieldAccess) and kind == "read" \
                and not isinstance(node, TpyName):
            # A qualified name-valued read (`except dep.E`) off a module
            # form: spelled through the form's hidden module binding.
            path = []
            root = x
            while isinstance(root, TpyFieldAccess):
                path.append(root.field)
                root = root.obj
            o = getattr(root, "_tpyc_origin", None)
            if isinstance(root, TpyName) and o is not None \
                    and o.form == "module":
                self.check_inv(o)
                alias = self.read_name(root, o, binders, False, True).name
                parts = [alias, *reversed(path)]
                return tuple(parts) if f == "exception_path" \
                    else ".".join(parts)
        if isinstance(x, TpyName) and kind == "read" \
                and not isinstance(node, TpyName):
            # A form in a name-valued read field (`except E`, `raise E`).
            o = getattr(x, "_tpyc_origin", None)
            if o is not None and o.form == "builtin":
                self.check_inv(o)
                if self.ex.shadowed(o.target, self.scopes, binders):
                    raise self.err(
                        f"names builtin '{o.target}' where the caller "
                        f"binds '{o.target}'")
                return (o.target,) if f == "exception_path" else o.target
        if isinstance(node, TpyName):
            o = getattr(node, "_tpyc_origin", None)
            if o is not None and o.form in ("module", "builtin"):
                return x
        if kind != "read":
            self.check_target(x)
        what = "builds" if kind == "read" else "binds"
        name = x.name if isinstance(x, TpyName) else x
        shown = (f"the generated name '{name.hint}'"
                 if isinstance(name, (Binder, Tok)) else
                 f"the name {_show(x)}")
        raise self.err(
            f"{what} {shown} directly; paste an argument, or use "
            f"ctx.caller_ref / ctx.module / ctx.builtin / ast.fresh_tmp")

    def read_name(self, e: TpyName, o: Origin | None, binders: list,
                  callee: bool, module_root: bool = False) -> TpyExpr:
        if o is not None and o.form == "builtin":
            name = o.target
            if not self.ex.shadowed(name, self.scopes, binders, callee):
                return TpyName(name, loc=e.loc)
            if callee and name not in _SPELLED_BUILTINS and \
                    self.ex.ctx.builtins_ns.lookup_local(name) is not None:
                return self.ex.ctx.builtin_callee(name, e.loc)
            raise self.err(
                f"builds builtin '{name}' where the caller binds '{name}'; "
                f"a shadowed builtin {'call' if callee else 'value'} of this "
                f"kind is not supported yet")
        if o is not None and o.form == "module" and not module_root:
            raise self.err(
                f"uses module '{o.target}' as a value; a module form is only "
                f"the root of a member access or a method call")
        if o is not None and o.form == "module":
            if o.owner != self.mod and o.target not in dict(
                    self.ex.registry.get_deps(self.mod)):
                raise self.err(
                    f"uses a reference to module '{o.target}' that macro "
                    f"module '{self.mod}' does not declare in macro_deps")
            if o.target in self.ex.registry.loaded_module_names():
                e.name = self.ex.macro_module_alias(o.target)
            else:
                e.name = self.ex.hidden_dep_alias(o.target)
            return e
        if o is None:
            return e
        hit = next((n for names, n in reversed(binders) if e.name in names),
                   None)
        if o.form == "":
            if hit is not o.bound:
                raise self.err(
                    f"moves the caller's '{e.name}' under a different "
                    f"binding of '{e.name}'")
            return e
        if hit is not None:
            raise self.err(
                f"puts a reference to the caller's '{e.name}' where the "
                f"expansion's own binder '{e.name}' captures it")
        if o.form == "param":
            if o.captured:
                raise SemanticError(o.captured, self.loc)
            return e
        name = e.name
        if _is_local(name, self.scopes):
            raise self.err(
                f"names the caller's module-level '{name}' through "
                f"ctx.caller_ref(), which a local binding at the call "
                f"shadows")
        binding = self.ex.ctx.global_ns.lookup(name)
        macro_ns = self.ex.ctx.macro_ns
        if macro_ns is not None and binding is not None \
                and macro_ns.lookup_local(name) is binding:
            # A macro module's own binding (a class or builder macro's
            # macro_deps module), which the caller's module does not have.
            binding = None
        if (binding is None
                and not self.ex.ctx.parser_resolver.chain.binds_variable(name)
                and not hasattr(_py_builtins, name)):
            raise self.err(
                f"names '{name}' through ctx.caller_ref(), which the "
                f"calling module does not bind")
        return e


# -- helpers --------------------------------------------------------------

def _slots(node: Any) -> list[tuple[str, Any]]:
    """The (field, value) pairs of parse node `node`."""
    return [(f.name, getattr(node, f.name)) for f in fields(node)]


def _count(v: Any) -> int:
    n = 0
    stack = [v]
    while stack:
        x = stack.pop()
        if isinstance(x, (list, tuple)):
            stack.extend(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif is_parse_node(x):
            n += 1
            stack.extend(y for a, y in _slots(x)
                         if a not in _SKIP_FIELDS)
    return n


def _strip(t: Any) -> Any:
    while isinstance(t, (FinalType, OwnType, RefType)):
        t = t.wrapped
    return t
