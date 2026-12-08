"""Semantic declaration and initialization anchors for materialized storage."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ..codegen_cpp.forms import LocalBinding
from ..identity_map import IdentityMap, IdentitySet
from ..temp_schedule import TempQueue
from . import nodes as th
from .metadata import unsupported_metadata


def is_elif(outer: th.THIRIf, inner: th.THIRIf) -> bool:
    """Elif keeps the outer column; unlocated macro fragments use chain form."""
    if outer.loc is None and inner.loc is None:
        return True
    return outer.loc is not None and inner.loc is not None and outer.loc.column == inner.loc.column


def if_chain(stmt: th.THIRIf) -> tuple[th.THIRIf, ...]:
    chain = [stmt]
    while (len(chain[-1].else_body) == 1 and isinstance(chain[-1].else_body[0], th.THIRIf)
           and not chain[-1].else_is_nested and is_elif(chain[-1], chain[-1].else_body[0])):
        chain.append(chain[-1].else_body[0])
    return tuple(chain)


@dataclass(frozen=True)
class THIRTempScope:
    index: int
    parent: int | None
    owner: object
    role: str


@dataclass(frozen=True)
class THIRTempPlacement:
    index: int
    node: th.THIRArgTemp | th.THIRSlotEmplace
    scope: int
    declaration: th.THIRStmt
    initialization: th.THIRNode
    optional: bool


@dataclass(frozen=True)
class THIRTempPlan:
    body: tuple[th.THIRStmt, ...]
    scopes: tuple[THIRTempScope, ...]
    placements: tuple[THIRTempPlacement, ...]
    by_node: Mapping[th.THIRArgTemp | th.THIRSlotEmplace, THIRTempPlacement]
    declarations: Mapping[th.THIRStmt, tuple[THIRTempPlacement, ...]]
    initializations: Mapping[th.THIRNode, tuple[THIRTempPlacement, ...]]
    scope_ids: Mapping[object, Mapping[str, int]]

    def placement(self, node: th.THIRArgTemp | th.THIRSlotEmplace) -> THIRTempPlacement:
        entry = self.by_node.get(node)
        if entry is None or entry.node is not node:
            raise ValueError("foreign storage temporary")
        return entry

    def declarations_in(self, stmt: th.THIRStmt, scope: int) -> tuple[THIRTempPlacement, ...]:
        return tuple(entry for entry in self.declarations.get(stmt, ()) if entry.scope == scope)

    def scope(self, owner: object, role: str) -> int | None:
        return self.scope_ids.get(owner, {}).get(role)


class _Unplanned(Exception):
    pass


# Semantic layout facts a destination carries for the loan analysis; the
# emitted C++ does not read them, so they place no temporary.
_LAYOUT_FACTS = frozenset({"optional_layout", "union_layout", "union_literal"})


def _plain(node: object, allowed: set[str]) -> None:
    if unsupported_metadata(node, allowed) is not None:
        raise _Unplanned()


class _Planner:
    def __init__(self, body: tuple[th.THIRStmt, ...]) -> None:
        self.body = body
        self.queue: TempQueue[th.THIRArgTemp] = TempQueue()
        self.named: list[th.THIRSlotEmplace] = []
        self.scopes = [THIRTempScope(0, None, body, "body")]
        self.placements: list[THIRTempPlacement] = []
        self.initializers: IdentityMap[th.THIRArgTemp, th.THIRExpr] = IdentityMap()
        self.seen: IdentitySet[th.THIRArgTemp | th.THIRSlotEmplace] = IdentitySet()
        self.read_ids: set[int] = set()

    def scope(self, owner: object, role: str, parent: int) -> int:
        index = len(self.scopes)
        self.scopes.append(THIRTempScope(index, parent, owner, role))
        return index

    def lazy(self, expr: th.THIRExpr) -> None:
        region = self.queue.begin()
        self.expr(expr)
        for entry in self.queue.end(region):
            self.initializers[entry.value] = expr

    def expr(self, expr: th.THIRExpr) -> None:
        if isinstance(expr, (th.THIRArgTemp, th.THIRSlotEmplace)):
            if expr in self.seen:
                raise _Unplanned()
            self.seen.add(expr)
        match expr:
            case th.THIRArgTemp():
                if expr.binds_eagerly:
                    # Declared before the statement with every temp it
                    # holds (`THIRArgTemp.held`).
                    with self.queue.eager():
                        self.expr(expr.init)
                else:
                    self.expr(expr.init)
                self.queue.register(expr, expr.would_bank())
                if expr.read_id is not None:
                    self.read_ids.add(expr.read_id)
            case th.THIRTempRead():
                # A read places nothing; its statement declares the temp.
                if expr.read_id not in self.read_ids:
                    raise _Unplanned()
            case th.THIRSlotEmplace():
                self.expr(expr.value)
                self.named.append(expr)
            case th.THIRRootSlot():
                # Declared in front of the compound statement it is placed
                # at, not by this statement.
                self.expr(expr.value)
            case th.THIRName() | th.THIRSelf() | th.THIRLiteral():
                pass
            case th.THIRFieldAccess():
                _plain(expr, {"receiver", "field_cpp", "field_identity", "is_arrow", "full_expression_storage"})
                self.expr(expr.receiver)
            case th.THIRCoerce():
                _plain(expr, {"expr", "coercion_name"})
                self.expr(expr.expr)
            case th.THIRUnaryNot():
                self.expr(expr.operand)
            case th.THIRCall():
                _plain(expr, {"callee", "args", "callee_cpp", "resolved_callee", "stub_callee",
                              "full_expression_storage"})
                for arg in expr.args:
                    self.argument(arg)
            case th.THIRCtorCall():
                _plain(expr, {"type_cpp", "args", "full_expression_storage"})
                for arg in expr.args:
                    self.expr(arg)
            case th.THIRBinOp():
                self.expr(expr.left)
                if expr.resolved is None and expr.op in ("&&", "||"):
                    self.lazy(expr.right)
                else:
                    self.expr(expr.right)
            case th.THIRValueSelect():
                _plain(expr, {"lhs", "rhs", "op", "truth", "always_true", "lhs_cast", "rhs_cast",
                              "rhs_sv", "lhs_held"})
                self.expr(expr.lhs if expr.truth is None else expr.truth)
                if expr.lhs_held is not None:
                    self.expr(expr.lhs_held)
                self.lazy(expr.rhs)
            case th.THIRIfExpr():
                self.expr(expr.cond)
                self.lazy(expr.then)
                self.lazy(expr.orelse)
            case th.THIRTupleLiteral():
                # A tuple converted element by element: its source bound by
                # the literal's own lambda (no declaration), then each
                # element read off it.
                _plain(expr, {"elements", "tuple_layout", "spelled",
                              "spelled_const", "bound"})
                if expr.bound is not None:
                    self.expr(expr.bound)
                    self.read_ids.add(th.BOUND_SOURCE_READ)
                for element in expr.elements:
                    self.expr(element)
            case th.THIRSubscript() if expr.tuple_index is not None:
                _plain(expr, {"receiver", "index", "tuple_index", "elem_ref",
                              "deref", "elem_pointer"})
                self.expr(expr.receiver)
            case th.THIRMove():
                self.expr(expr.value)
            case th.THIRFormConvert():
                _plain(expr, {"value", "is_const", "move", "materialize",
                              "open_t_sink"})
                self.expr(expr.value)
            case th.THIRUnionConvert():
                _plain(expr, {"value", "steps", "holder", "source_form",
                              "is_const"})
                self.expr(expr.value)
            case _:
                raise _Unplanned()

    def argument(self, arg: th.THIRExpr) -> None:
        # A borrow tuple built in place at an argument holds its hoisted
        # elements' addresses, so those temps flush with the call's own.
        if isinstance(arg, th.THIRBorrowTupleLiteral):
            _plain(arg, {"spelled_cpp", "elements", "addr_of", "elem_wraps", "tuple_layout", "elem_cpps"})
            for element in arg.elements:
                self.expr(element)
            return
        self.expr(arg)

    def flush(self, stmt: th.THIRStmt, scope: int, *, argument_scope: int | None = None) -> None:
        for node in self.named:
            self.placements.append(THIRTempPlacement(
                len(self.placements), node, scope, stmt, node, True))
        self.named.clear()
        for entry in self.queue.drain():
            node = entry.value
            self.placements.append(THIRTempPlacement(
                len(self.placements), node, scope if argument_scope is None else argument_scope, stmt,
                self.initializers[node] if entry.deferred else stmt, entry.optional))

    def head(self, expressions: tuple[th.THIRExpr | None, ...]) -> None:
        for expr in expressions:
            if expr is not None:
                self.expr(expr)
        if self.queue.pending or self.named:
            raise _Unplanned()

    def loop(self, stmt: 'th.THIRForEach | th.THIRForIterProto', scope: int,
             scoped: bool) -> None:
        """A loop's head, body and else. The temporaries the head keeps are
        declared in the scope the statement opens around itself
        (`head_scope`), so they live until it ends."""
        self.expr(stmt.iterable)
        if self.named or (self.queue.pending and not stmt.head_scope):
            raise _Unplanned()
        outer = scope
        if scoped:
            outer = self.scope(stmt, "head", scope)
            self.flush(stmt, outer)
        self.stmts(stmt.body, self.scope(stmt, "loop", outer))
        if stmt.orelse:
            self.stmts(stmt.orelse, self.scope(stmt, "else", outer))

    def stmts(self, body: tuple[th.THIRStmt, ...], scope: int) -> None:
        for stmt in body:
            match stmt:
                case th.THIRIf():
                    current = scope
                    chain = if_chain(stmt)
                    for index, arm in enumerate(chain):
                        self.expr(arm.condition)
                        if index and (self.queue.pending or self.named):
                            current = self.scope(arm, "condition", current)
                        self.flush(arm, current)
                        self.stmts(arm.then_body, self.scope(arm, "then", current))
                    if chain[-1].else_body:
                        self.stmts(chain[-1].else_body, self.scope(chain[-1], "else", current))
                case th.THIRWhile():
                    self.expr(stmt.condition)
                    repeated = self.scope(stmt, "iteration", scope) if self.queue.pending else None
                    self.flush(stmt, scope, argument_scope=repeated)
                    body_scope = repeated if repeated is not None else self.scope(stmt, "loop", scope)
                    self.stmts(stmt.body, body_scope)
                    if stmt.orelse:
                        self.stmts(stmt.orelse, self.scope(stmt, "else", scope))
                case th.THIRForRange():
                    _plain(stmt, {"var", "elem_type", "start", "stop", "start_is_literal",
                                  "stop_is_literal", "body", "step_kind", "orelse", "hoist_loop_var",
                                  "target_written", "hoist_decls", "hoisted_bindings"})
                    if stmt.step_kind not in ("plus_one", "unit_neg"):
                        raise _Unplanned()
                    self.head((stmt.start, stmt.stop))
                    counter = self.scope(stmt, "counter", scope)
                    self.stmts(stmt.body, self.scope(stmt, "loop", counter))
                    if stmt.orelse:
                        self.stmts(stmt.orelse, self.scope(stmt, "else", scope))
                case th.THIRForEach():
                    _plain(stmt, {"var", "elem_type", "iterable", "body", "const_loop_var",
                                  "iterable_lvalue", "orelse", "hoist_loop_var", "hoist_decls",
                                  "hoisted_bindings", "head_scope"})
                    if not stmt.iterable_lvalue:
                        raise _Unplanned()
                    self.loop(stmt, scope, stmt.head_scope)
                case th.THIRForIterProto():
                    _plain(stmt, {"var", "elem_type", "iterable", "body", "const_loop_var",
                                  "iterable_lvalue", "orelse", "head_scope"})
                    self.loop(stmt, scope, stmt.head_scope or not stmt.iterable_lvalue)
                case th.THIRVarDecl():
                    if stmt.cpp_local_representation is LocalBinding.STORAGE_TUPLE_ALIAS:
                        raise _Unplanned()
                    _plain(stmt, {"name", "resolved_type", "init", "cpp_type", "form", "is_const",
                                  "cpp_local_representation", "owned_storage", "storage_placement", "storage_borrow",
                                  "alias_binding"} | _LAYOUT_FACTS | {"tuple_layout"})
                    if stmt.init is not None:
                        self.expr(stmt.init)
                    self.flush(stmt, scope)
                case th.THIRAssign():
                    _plain(stmt, {"target", "value", "alias_binding", "held"} | _LAYOUT_FACTS)
                    for temp in stmt.held:
                        self.expr(temp)
                    self.expr(stmt.target)
                    self.expr(stmt.value)
                    self.flush(stmt, scope)
                case th.THIRPtrLocalDecl() | th.THIRPtrLocalRebind():
                    if stmt.kind is not th.PtrSlotKind.PTR_ADDR:
                        raise _Unplanned()
                    if isinstance(stmt, th.THIRPtrLocalDecl):
                        _plain(stmt, {"name", "resolved_type", "kind", "init", "cpp_type",
                                      "is_const", "alias_binding", "storage_borrow"} | _LAYOUT_FACTS)
                        value = stmt.init
                    else:
                        _plain(stmt, {"name", "kind", "value", "alias_binding", "storage_borrow"} | _LAYOUT_FACTS)
                        value = stmt.value
                    if value is not None:
                        self.expr(value)
                    self.flush(stmt, scope)
                case th.THIRReturn():
                    _plain(stmt, {"value"})
                    if stmt.value is not None:
                        self.expr(stmt.value)
                    self.flush(stmt, scope)
                case th.THIRExprStmt():
                    _plain(stmt, {"expr", "held"})
                    for temp in stmt.held:
                        self.expr(temp)
                    self.expr(stmt.expr)
                    self.flush(stmt, scope)
                case th.THIRRaise():
                    _plain(stmt, {"raise_expr", "cpp_type", "via_virtual", "return_tier",
                                  "deref_depth", "cause", "held"})
                    # The held object is declared ahead of the cause, which
                    # declares its own temporaries; the raised value's flush
                    # before the raising line.
                    for temp in stmt.held:
                        self.expr(temp)
                    self.flush(stmt, scope)
                    if stmt.cause is not None:
                        self.stmts((stmt.cause,), scope)
                    if stmt.raise_expr is not None:
                        self.expr(stmt.raise_expr)
                    self.flush(stmt, scope)
                case th.THIRBreak() | th.THIRContinue() | th.THIRNoOpStmt():
                    _plain(stmt, set())
                case th.THIRTupleUnpack() if stmt.per_target and stmt.holder is None:
                    # Each target's write is a statement of its own, declaring
                    # its own temporaries.
                    _plain(stmt, {"targets", "target_cpps", "per_target", "writes"})
                    self.stmts(stmt.writes, scope)
                case _:
                    raise _Unplanned()

    def build(self) -> THIRTempPlan:
        self.stmts(self.body, 0)
        declarations: IdentityMap[th.THIRStmt, list[THIRTempPlacement]] = IdentityMap()
        initializations: IdentityMap[th.THIRNode, list[THIRTempPlacement]] = IdentityMap()
        scopes: IdentityMap[object, dict[str, int]] = IdentityMap()
        for scope in self.scopes:
            scopes.setdefault(scope.owner, {})[scope.role] = scope.index
        for entry in self.placements:
            declarations.setdefault(entry.declaration, []).append(entry)
            initializations.setdefault(entry.initialization, []).append(entry)
        return THIRTempPlan(self.body, tuple(self.scopes), tuple(self.placements),
                            MappingProxyType(IdentityMap((e.node, e) for e in self.placements)),
                            MappingProxyType(IdentityMap((k, tuple(v)) for k, v in declarations.items())),
                            MappingProxyType(IdentityMap((k, tuple(v)) for k, v in initializations.items())),
                            MappingProxyType(IdentityMap((k, MappingProxyType(v)) for k, v in scopes.items())))


def prepare_temporaries(body: tuple[th.THIRStmt, ...]) -> THIRTempPlan | None:
    try:
        plan = _Planner(body).build()
        return plan if plan.placements else None
    except _Unplanned:
        return None


def validate_plan(body: tuple[th.THIRStmt, ...], plan: THIRTempPlan) -> None:
    expected = prepare_temporaries(body)
    if (plan.body is not body or expected is None
            or len(plan.placements) != len(expected.placements)
            or len(plan.scopes) != len(expected.scopes)):
        raise ValueError("invalid or stale temporary placement plan")
    for actual, wanted in zip(plan.placements, expected.placements):
        if (actual.index != wanted.index or actual.node is not wanted.node
                or actual.scope != wanted.scope or actual.declaration is not wanted.declaration
                or actual.initialization is not wanted.initialization or actual.optional != wanted.optional):
            raise ValueError("invalid or stale temporary placement plan")
    for actual, wanted in zip(plan.scopes, expected.scopes):
        if (actual.index != wanted.index or actual.parent != wanted.parent
                or actual.owner is not wanted.owner or actual.role != wanted.role):
            raise ValueError("invalid or stale temporary placement plan")
    if (len(plan.by_node) != len(plan.placements)
            or any(plan.by_node.get(entry.node) is not entry for entry in plan.placements)
            or len(plan.scope_ids) != len(expected.scope_ids)
            or any(plan.scope_ids.get(owner) != roles for owner, roles in expected.scope_ids.items())):
        raise ValueError("invalid or stale temporary placement plan")
    for actual, wanted in ((plan.declarations, expected.declarations),
                           (plan.initializations, expected.initializations)):
        if (len(actual) != len(wanted)
                or any(key not in actual or len(actual[key]) != len(entries)
                       or any(a is not plan.placements[w.index] for a, w in zip(actual[key], entries))
                       for key, entries in wanted.items())):
            raise ValueError("invalid or stale temporary placement plan")
