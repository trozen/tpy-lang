"""Last-use liveness analysis for auto-move optimization.

Pure AST walking -- no type registry or analysis context needed.
Run once per function/method in sema; results consumed by both sema and codegen.

The analysis identifies TpyName nodes that are the "last use" of a variable --
meaning the variable is not read again on any subsequent execution path (without
being reassigned first). These sites are candidates for std::move() in codegen.

Alias awareness: when alias = h creates a T& reference, auto-move of h is
suppressed if alias is still live (prevents dangling reference through alias).
When the source is reassigned (h = new_value), the alias points to old storage
and no longer constrains moves of the new h (detach-on-reassign).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable, NamedTuple

from .holders import DelReach, Holder, IterHolder, LoopCarry
from .identity_map import IdentityMap, IdentitySet
from .parse import (
    TpyStmt, TpyExpr, TpyVarDecl, TpyTupleUnpack, TpyAssign, TpyAugAssign,
    TpyIf, TpyWhile, TpyForEach, TpyReturn, TpyBreak, TpyContinue, TpyRaise,
    TpyMatch, TpyNestedDef, TpyDelVar, TpyTry, TpyWith, TpyBlock, TpyNonlocal,
    TpyName, TpyFieldAccess, TpySubscript, TpyNamedExpr, TpyFunction,
    TpyBoolLiteral, TpyAssert, TpyTupleLiteral, TpyLambda,
)
from .parse.nodes import (comp_scope, iter_capture_bindings,
                          stmts_have_any_suspension, sure_walrus_targets,
                          walrus_binding_read,
                          walrus_bindings,
                          written_names)
from .prescan import local_names_of
from .storage_trace import Trace, trace

# source_name -> set[alias_name] reverse map
_Aliases = dict[str, set[str]]


class _LoopTargets(NamedTuple):
    # Live after the loop statement: where a `break` lands, skipping `else`.
    brk: frozenset[Holder]
    # Live at the loop header: where the body's end and a `continue` land.
    cont: frozenset[Holder]


_Loops = tuple[_LoopTargets, ...]


class _Exits(NamedTuple):
    """Where the statements that leave a block land."""
    # Enclosing loops, innermost last.
    loops: _Loops = ()
    # Live where a `return` statement lands: nothing, or inside a try with a
    # finally, the finally's live-in on the way out, and the names a deferred
    # `return <name>` reads after it.
    ret: frozenset[Holder] = frozenset()
    # Live where an exception or an @error_return propagation lands: the
    # handlers that may catch it, the finally it runs on the way out, the
    # code after a `with` whose `__exit__` may swallow it. Any statement may
    # raise or propagate.
    exc: frozenset[Holder] = frozenset()


@dataclass
class _Walk:
    last_uses: IdentitySet
    source_aliases: _Aliases
    detached_aliases: set[str]
    # Name reads whose active alias is read in the SAME statement, in any
    # order, with those aliases: a consumer that moves the name may run
    # before the alias read, whatever the source order says.
    same_stmt_alias_reads: IdentityMap = field(default_factory=IdentityMap)
    # Name reads not live after their statement that the statement reads
    # more than once, every time as the object of a field read, with the
    # fields it reads (a field once per read): no read of the name but the
    # field reads themselves follows any of them.
    distinct_field_reads: IdentityMap = field(default_factory=IdentityMap)
    # Name reads that may run more than once on one binding of the name:
    # per evaluation of their statement (`_collect_reads_expr`'s
    # `repeat_reads`), or once per iteration of an enclosing loop the name
    # is live around (`LoopCarry`). Never a last use.
    repeated_reads: IdentitySet = field(default_factory=IdentitySet)
    # The ids of the loops whose body the marking walk is inside, innermost
    # last: the loops a `LoopCarry` in the live set can name.
    carry_loops: tuple[int, ...] = ()
    ex: _Exits = _Exits()
    # Per try with a finally, the names a `return` leaving through it
    # returns: a deferred one materializes them only after the finally ran.
    returned_through: IdentityMap = field(default_factory=IdentityMap)
    # Names a nested def or lambda of the body captures: live at every
    # statement and never a last use (see analyze_last_uses).
    pinned: frozenset[str] = frozenset()
    # False for the passes that only settle a loop header's live set: they
    # take the same transfers but mark, stamp and hide no alias -- the
    # alias hiding stays out so a source is not moved through a loop body
    # where the alias may be live from a previous iteration.
    mark: bool = True
    # Names a nested def's body reads from its enclosing scope: the closure
    # may run again and the enclosing frame may read them after it, so no
    # read of one in this body is a last use.
    captured: frozenset[str] = frozenset()
    # The names the innermost macro block around binds, gone at its end.
    block_names: frozenset[str] = frozenset()
    # alias_name -> source_name, as recorded.
    alias_sources: dict[str, str] = field(default_factory=dict)


def _holders(live: set[Holder]) -> frozenset[Holder]:
    """`live` without its `DelReach` and `LoopCarry` entries: a stamp's
    readers ask about reads and loans, which neither is."""
    return frozenset(h for h in live
                     if not isinstance(h, (DelReach, LoopCarry)))


def _kill(name: str, live: set[Holder]) -> None:
    """A binding of `name`: neither a read, a `del` nor a next iteration
    after it reaches above it."""
    live.discard(name)
    live.discard(DelReach(name))
    _kill_carry(name, live)


def _kill_carry(name: str, live: set[Holder]) -> None:
    """A binding of `name`: no read above it reaches a next iteration on the
    same binding."""
    carries = [h for h in live
               if isinstance(h, LoopCarry) and h.name == name]
    live.difference_update(carries)


def _live_only(w: _Walk, ex: _Exits) -> _Walk:
    return replace(w, ex=ex, mark=False)


def analyze_last_uses(
    stmts: list[TpyStmt],
    alias_sources: dict[str, str] | None = None,
    pinned: frozenset[str] | None = None,
    captured: frozenset[str] = frozenset(),
    same_stmt_alias_reads: IdentityMap | None = None,
    repeated_reads: IdentitySet | None = None,
    distinct_field_reads: IdentityMap | None = None,
) -> IdentitySet:
    """Analyze a function body to find last-use sites for auto-move.

    Returns the TpyName nodes that are at their last use --
    the variable is not read again on any subsequent execution path without
    being reassigned first.

    When alias_sources is provided (alias_name -> source_name), auto-move of
    a source variable is suppressed if any of its T& aliases are still live.
    The analysis is conservative: if unsure, a node is NOT marked as last use.
    A missed optimization is just a copy (same as current behavior).

    Also stamps `TpyWithItem.target_read_after` (see _analyze_with) and
    `TpyForEach.var_live_after` (see _analyze_loop) on the way through -- the
    same live sets answer them, and a body this never walks keeps each
    field's conservative default.

    `pinned` is `closure_pinned_names(stmts)`, for a caller that keeps the
    set as a fact of the body; computed here when omitted. `captured`: for
    a nested def's body, the enclosing-scope names it reads
    (`nested_def_free_names`) -- never a last use there either. The two
    sets differ in scope: `pinned` is what closures OF this body read,
    `captured` is what this body, itself a closure, reads from outside.
    """
    source_aliases = _build_source_aliases(alias_sources) if alias_sources else {}
    # A name a nested def or lambda captures is never moved anywhere in the
    # body: the closure reads the variable itself whenever it runs, and
    # where that can be -- a later call, a copy of the def passed on, a
    # `finally`, an `__exit__`, a `__del__` after the `return` -- is not
    # something a last-use walk can bound. So such a name is live at every
    # statement and every exit, through rebinds too (the closure reads the
    # new binding as well), and each consume of it copies or aliases like a
    # live name's. Moving it where provably safe needs a reachability and
    # escape proof: BUGS.md#closure-captured-name-moved-at-last-use.
    if pinned is None:
        pinned = closure_pinned_names(stmts)
    live: set[Holder] = set(pinned)
    w = _Walk(IdentitySet(), source_aliases, set(),
              returned_through=_returned_names_by_try(stmts), pinned=pinned,
              captured=captured, alias_sources=alias_sources or {})
    _analyze_run(stmts, live, w)
    if same_stmt_alias_reads is not None:
        same_stmt_alias_reads.update(w.same_stmt_alias_reads)
    if repeated_reads is not None:
        repeated_reads |= w.repeated_reads
    if distinct_field_reads is not None:
        distinct_field_reads.update(w.distinct_field_reads)
    return w.last_uses


def closure_pinned_names(stmts: list[TpyStmt]) -> frozenset[str]:
    """The names a body never moves because a closure of it captures them
    (see analyze_last_uses)."""
    return frozenset(collect_closure_captures(stmts))


def nested_def_free_names(func: TpyFunction) -> frozenset[str]:
    """The enclosing-scope names a nested def's body reads (the syntactic
    approximation `_free_names_approx`), for `analyze_last_uses`'s
    `captured`."""
    return frozenset(_free_names_approx(func))


def collect_closure_captures(stmts: list[TpyStmt]) -> set[str]:
    """Names any nested def or lambda anywhere in the body reads from an
    enclosing scope.

    Liveness runs before sema's capture analysis populates `captured_names`,
    so this is a syntactic over-approximation. Surplus names (globals,
    builtins, a nested def's own locals) only cost a copy where a move was
    possible.
    """
    captured: set[str] = set()
    for stmt in stmts:
        exprs = list(stmt.exprs())
        if isinstance(stmt, TpyNestedDef):
            # Its lambdas' and nested defs' enclosing reads included.
            captured |= _free_names_approx(stmt.func)
            exprs += [d for d in stmt.func.defaults if d is not None]
        for expr in exprs:
            captured |= _lambda_captures(expr)
        for body in stmt.sub_bodies():
            captured |= collect_closure_captures(body)
    return captured


def _lambda_captures(expr: TpyExpr) -> set[str]:
    """What the lambdas in `expr` read from the scope `expr` is written in
    (a nested lambda's reads are among its enclosing lambda's; a
    comprehension's own variable is not of that scope)."""
    out: list[TpyName] = []
    _collect_reads_expr(expr, lambda_reads=out)
    return {n.name for n in out}


def _free_names_approx(func: TpyFunction) -> set[str]:
    """Names a nested def reads from its enclosing scope: body reads minus
    its local names (`local_names_of`: a name bound anywhere in it is its
    own), plus every name a `nonlocal` declares and every such read of a
    def nested in it.
    """
    reads: set[str] = set()
    forced: set[str] = set()

    def walk(body: list[TpyStmt]) -> None:
        for s in body:
            if isinstance(s, TpyNonlocal):
                forced.update(s.names)
            elif isinstance(s, TpyNestedDef):
                forced.update(_free_names_approx(s.func))
            walrus: set[str] = set()
            for e in s.exprs():
                reads.update(n.name for n in _collect_reads_expr(e, walrus))
            for b in s.sub_bodies():
                walk(b)

    walk(func.body)
    own = local_names_of(func.body, [name for name, _ in func.params])
    return (reads - set(own)) | forced


# -- Alias map helpers --------------------------------------------------------

def _build_source_aliases(alias_sources: dict[str, str]) -> _Aliases:
    """Build source -> set[alias] reverse map with transitive resolution.

    Given alias_sources {alias -> source}, resolves chains like
    a -> h, b -> a to a -> h, b -> h, then builds reverse map h -> {a, b}.
    """
    resolved: dict[str, str] = {}
    for alias in alias_sources:
        source = alias
        visited: set[str] = set()
        while source in alias_sources and source not in visited:
            visited.add(source)
            source = alias_sources[source]
        resolved[alias] = source
    reverse: _Aliases = {}
    for alias, source in resolved.items():
        reverse.setdefault(source, set()).add(alias)
    return reverse


def _has_live_alias(
    name: str, live: set[Holder], source_aliases: _Aliases,
    detached_aliases: set[str],
) -> bool:
    """Check if any active T& alias of 'name' is in the live set.

    Aliases in detached_aliases were created before their source was reassigned,
    so they point to old storage and don't constrain moves of the new value.
    Only non-detached (active) aliases can suppress auto-move.
    """
    aliases = source_aliases.get(name)
    if aliases is None:
        return False
    active = aliases - detached_aliases
    return bool(active & live)


def _compute_alias_detachment(
    stmts: list[TpyStmt],
    source_aliases: _Aliases,
    alias_sources: dict[str, str],
) -> tuple[set[str], dict[str, int]]:
    """Compute per-alias detachment and source reassignment positions.

    Returns (detached_aliases, first_reassign_pos).
    An alias is "detached" if it was created before the first reassignment
    of its source in the same block -- it points to old storage and doesn't
    constrain moves of the new source value.

    Only scans direct children (not nested in if/for/etc). Conditional
    reassignments conservatively keep alias checking active.
    """
    first_reassign_pos: dict[str, int] = {}
    alias_creation_pos: dict[str, int] = {}
    seen: set[str] = set()
    for i, stmt in enumerate(stmts):
        if not isinstance(stmt, TpyVarDecl):
            continue
        name = stmt.name
        # Track source reassignment positions (second+ TpyVarDecl = reassign)
        if name in source_aliases:
            if name in seen:
                if name not in first_reassign_pos:
                    first_reassign_pos[name] = i
            else:
                seen.add(name)
        # Track alias creation positions
        if name in alias_sources and name not in alias_creation_pos:
            alias_creation_pos[name] = i
    # An alias is detached only if created BEFORE its source's first reassignment
    detached: set[str] = set()
    for alias, source in alias_sources.items():
        if source in first_reassign_pos and alias in alias_creation_pos:
            if alias_creation_pos[alias] < first_reassign_pos[source]:
                detached.add(alias)
    return detached, first_reassign_pos


# -- Termination check --------------------------------------------------------

def while_head_always_true(stmt: TpyWhile) -> bool:
    """Whether the head can never be false -- `while True:`, or a head sema
    decided True on every evaluation (`sema.dead_arms`).

    Distinct from "the head is true on entry", which the value ranges can
    prove for `i = 0; while i < 3` and which the body may then falsify: this
    one holds on EVERY evaluation, so the loop has no normal exit at all.
    Nothing falls out of its head, which is why its `else` clause never runs
    and why the statement after it is reached only from a `break`.
    """
    return stmt.decided is True or (isinstance(stmt.condition, TpyBoolLiteral)
                                    and stmt.condition.value is True)


def stmts_terminate(stmts: list[TpyStmt], *,
                    any_with_suppresses: bool = False) -> bool:
    """Do all execution paths through stmts end with return/break/raise?

    Only inspects the last statement -- relies on the invariant that the
    parser does not emit unreachable statements after a terminator.
    TpyContinue is intentionally excluded: it goes back to the loop header,
    so variables may still be live in subsequent iterations.

    `any_with_suppresses` treats every `with` as one whose `__exit__` may
    swallow an exception: the liveness prescan runs before sema knows.
    """
    if not stmts:
        return False
    last = stmts[-1]
    if isinstance(last, (TpyReturn, TpyBreak, TpyRaise)):
        return True

    def term(body: list[TpyStmt]) -> bool:
        return stmts_terminate(body, any_with_suppresses=any_with_suppresses)

    if isinstance(last, TpyBlock):
        return term(last.body)
    if isinstance(last, TpyIf):
        # A test sema decided runs one arm only (`sema.dead_arms`).
        if last.decided is not None:
            return term(last.then_body if last.decided else last.else_body)
        return term(last.then_body) and term(last.else_body)
    if isinstance(last, TpyMatch):
        # A match sema decided runs its one arm (`sema.dead_arms`).
        if last.decided:
            return term(last.cases[0].body)
        # A non-exhaustive match can fall through with no arm taken, so
        # all-arms-terminate alone is not termination.
        # An arm whose guard sema decided False never runs.
        return (bool(last.cases)
                and last.is_exhaustive
                and all(case.decided is False or term(case.body)
                        for case in last.cases))
    if isinstance(last, TpyTry):
        # A finally body that itself terminates (return/raise) runs last on
        # every exit path, so the whole statement terminates regardless of
        # the try body.
        if last.finally_body and term(last.finally_body):
            return True
        return try_terminates_ignoring_finally(
            last, any_with_suppresses=any_with_suppresses)
    if isinstance(last, TpyWith):
        # A suppressing __exit__ can swallow body-raised exceptions and
        # fall through past the `with`, so body-terminates only implies
        # with-terminates when every __exit__ returns None.
        if any_with_suppresses or any(item.exit_can_suppress
                                      for item in last.items):
            return False
        return term(last.body)
    if isinstance(last, TpyWhile):
        # `while True:` with no break targeting this loop never falls
        # through (it returns/raises from inside or runs forever).
        return (while_head_always_true(last)
                and not _has_loop_jump(last.body, TpyBreak))
    if isinstance(last, TpyAssert):
        # `assert False` lowers to an unconditional raise (TPy asserts are
        # never compiled out), so it terminates like a raise statement.
        return last.decided is False or (
            isinstance(last.condition, TpyBoolLiteral)
            and last.condition.value is False)
    return False


def try_terminates_ignoring_finally(stmt: TpyTry, *,
                                    any_with_suppresses: bool = False) -> bool:
    """Do all paths through the try/handlers terminate, the finally aside?

    Distinct from asking `stmts_terminate` about the whole statement: that
    folds in the finally's OWN termination, since the finally runs last on
    every exit path. Codegen's normal-path finally emission needs the
    opposite question -- can control reach the end of the try/handlers, so
    that a fall-through copy of the finally is still needed? Answering it
    with the whole-statement fact elides the fall-through copy whenever the
    finally always raises/returns, and the finally never runs.
    """
    # try-finally only (no handlers): try-body terminating is enough.
    # The finally re-throws on exception.
    if not stmt.handlers:
        return stmts_terminate(stmt.try_body,
                               any_with_suppresses=any_with_suppresses)
    # try with handlers: terminates iff try-body terminates AND every
    # handler body terminates. else-body (Python try-else) runs when
    # the try body completed normally; if try terminates, else is dead.
    return (stmts_terminate(stmt.try_body,
                            any_with_suppresses=any_with_suppresses)
            and all(stmts_terminate(h.body,
                                    any_with_suppresses=any_with_suppresses)
                    for h in stmt.handlers))


def _has_loop_jump(stmts: list[TpyStmt],
                   kind: type[TpyBreak] | type[TpyContinue]) -> bool:
    """Any jump of `kind` in `stmts` that would target the enclosing loop
    (does not descend into nested loops, whose jumps target themselves)."""
    for stmt in stmts:
        if isinstance(stmt, kind):
            return True
        if isinstance(stmt, (TpyWhile, TpyForEach)):
            # Jumps inside a nested loop's body target that loop, but its
            # else clause runs outside it -- a jump there targets ours.
            if _has_loop_jump(stmt.orelse, kind):
                return True
            continue
        if isinstance(stmt, TpyNestedDef):
            continue
        for body in stmt.sub_bodies():
            if _has_loop_jump(body, kind):
                return True
    return False


# -- Backward analysis --------------------------------------------------------

def _analyze_run(stmts: list[TpyStmt], live: set[Holder], w: _Walk) -> None:
    """The statements of a function, or of a macro's block, which binds its
    names as a called function's body does. An alias created before its
    source's reassignment points to old storage and does not constrain moves
    of the new value; going backward, it does again at the reassignment."""
    detached, first_reassign_pos = _compute_alias_detachment(
        stmts, w.source_aliases, w.alias_sources)
    w.detached_aliases |= detached
    _analyze_stmts_backward(stmts, live, w, first_reassign_pos)


def _analyze_stmts_backward(
    stmts: list[TpyStmt],
    live: set[Holder],
    w: _Walk,
    first_reassign_pos: dict[str, int] | None = None,
) -> None:
    """Walk statements backward, updating live set and marking last uses."""
    for i in range(len(stmts) - 1, -1, -1):
        stmt = stmts[i]
        # At the first reassignment of an alias source (going backward),
        # re-activate its aliases for earlier code (before reassignment,
        # aliases DO track the source and must constrain moves).
        if (first_reassign_pos and isinstance(stmt, TpyVarDecl)
                and first_reassign_pos.get(stmt.name) == i):
            aliases = w.source_aliases.get(stmt.name)
            if aliases:
                w.detached_aliases -= aliases
        # Any statement may raise, or propagate an @error_return error, part
        # way through: what the landing reads is live after its reads (so
        # none is a last use) and before it (a kill happens only on the
        # normal path). A closure may run inside any statement.
        leave = w.ex.exc | w.pinned
        live |= leave
        _analyze_stmt(stmt, live, w)
        live |= leave


def _hide_new_aliases(names: Iterable[str | None], value: TpyExpr,
                      live: set[Holder], w: _Walk) -> set[Holder]:
    """Take out of `live` the names a binding statement binds as aliases of
    the name its value reads (the alias maps' fact: `x = y` whole, `a, k = t`
    an element each) and return them for the caller to put back once the
    value is read. An alias does not exist until the statement that creates
    it runs, so it cannot keep this read from being the source's last use.
    A loop head's targets are no aliases (none recorded)."""
    if not (w.mark and isinstance(value, TpyName)):
        return set()
    aliases = w.source_aliases.get(value.name, set())
    hidden: set[Holder] = {n for n in names
                           if n is not None and n != value.name
                           and n in live and n in aliases}
    live -= hidden
    return hidden


def _lend_to_block(names: Iterable[str | None], value: TpyExpr,
                   live: set[Holder], w: _Walk) -> None:
    """What a macro block's own names take is lent to them, as to a
    parameter: the object is its owner's when the block ends."""
    if not w.block_names.isdisjoint(names):
        live |= _held(trace(value)) - w.block_names


def _held(t: Trace) -> set[str]:
    """The names whose object, or a part of it, the value `t` climbs is or
    refers to: a tuple refers to its elements, a list owns them."""
    if isinstance(t.end, TpyName):
        return {t.end.name}
    parts = (map(trace, t.end.children()) if isinstance(t.end, TpyTupleLiteral)
             else t.arms)
    return {n for part in parts for n in _held(part)}


def _analyze_stmt(stmt: TpyStmt, live: set[Holder], w: _Walk) -> None:
    """Analyze a single statement for last uses; a walrus in its own
    expressions binds where what is live after it or on entry to it may be
    read again."""
    walruses = walrus_bindings(stmt) if w.mark else ()
    after = set(live) if walruses else set()
    _analyze_stmt_kind(stmt, live, w)
    if walruses:
        # A name the statement reads may be read after the walrus binds,
        # in the same statement (`check(y := x, (x := A(2)).n, y)`).
        reads = [n for e in stmt.exprs() for n in _collect_reads_expr(e)]
        same_stmt = _read_names(reads)
        for wal in walruses:
            wal.live_names_after = _holders(after | live | same_stmt)
            wal.target_read_elsewhere = sum(
                n.name == wal.target for n in reads) > 1


def _analyze_stmt_kind(stmt: TpyStmt, live: set[Holder], w: _Walk) -> None:

    if isinstance(stmt, TpyIf):
        _analyze_if(stmt, live, w)

    elif isinstance(stmt, TpyMatch):
        _analyze_match(stmt, live, w)

    elif isinstance(stmt, (TpyWhile, TpyForEach)):
        _analyze_loop(stmt, live, w)

    elif isinstance(stmt, TpyVarDecl):
        # `live` here is liveness AFTER the statement -- what the alias-rebind
        # check asks of a rebind site, and the same question _analyze_with
        # answers for `target_read_after`. Stamped before the kill below.
        if w.mark:
            stmt.live_names_after = _holders(live)
        # The binding runs after the init's reads, so none of them reaches
        # a next iteration on the binding it read.
        _kill_carry(stmt.name, live)
        # Reads from the init expression
        if stmt.init:
            _lend_to_block([stmt.name], stmt.init, live, w)
            hidden = _hide_new_aliases([stmt.name], stmt.init, live, w)
            _process_reads(stmt.init, live, w)
            live |= hidden
        # Kill: variable is (re)defined here -- unless this statement's own
        # init reads it (`g = g.next()`), where the transfer is
        # (live_after - {g}) | {g} and g stays live entering the statement.
        _kill_unless_read(stmt.name, [stmt.init] if stmt.init else [], live)

    elif isinstance(stmt, TpyTupleUnpack):
        if w.mark:
            stmt.live_names_after = _holders(live)
        for name in stmt.targets:
            if name is not None:
                _kill_carry(name, live)
        _lend_to_block(stmt.targets, stmt.value, live, w)
        hidden = _hide_new_aliases(stmt.targets, stmt.value, live, w)
        _process_reads(stmt.value, live, w)
        live |= hidden
        for name in stmt.targets:
            if name is not None:
                _kill_unless_read(name, [stmt.value], live)

    elif isinstance(stmt, TpyAssign):
        # Value and target sub-expression reads form one C++ full-expression;
        # process them together so the multi-occurrence suppression sees both.
        exprs: list[TpyExpr] = [stmt.value]
        if isinstance(stmt.target, TpySubscript):
            exprs.append(stmt.target.obj)
            exprs.append(stmt.target.index)
        elif isinstance(stmt.target, TpyFieldAccess):
            exprs.append(stmt.target.obj)
        _process_reads_multi(exprs, live, w)

    elif isinstance(stmt, TpyAugAssign):
        # AugAssign (e.g. x += 1) reads the target AND the value
        exprs = [stmt.value]
        if isinstance(stmt.target, TpySubscript):
            exprs.append(stmt.target.obj)
            exprs.append(stmt.target.index)
        elif isinstance(stmt.target, TpyFieldAccess):
            exprs.append(stmt.target.obj)
        elif isinstance(stmt.target, TpyName):
            # x += val reads x, then writes x
            exprs.append(stmt.target)
            # Don't kill: the read happens before the write in the same stmt,
            # and the prescan handles aug-assign separately.
        _process_reads_multi(exprs, live, w)

    elif isinstance(stmt, TpyReturn):
        # Terminating: only what the landing keeps live (an enclosing
        # finally's reads) is live after the return. Set it first so the
        # return-expression reads become live-before names too -- otherwise
        # an earlier consume of a var read here is misread as last-use
        # (clearing after would discard those reads). Building the value may
        # raise, so the exception landing counts for its reads too.
        live.clear()
        live |= w.ex.ret | w.ex.exc
        if stmt.value:
            _process_reads(stmt.value, live, w)

    elif isinstance(stmt, TpyRaise):
        # Terminating: lands where an exception does; then the raised
        # exception's own reads, so an earlier consume of a var read here is
        # not misread as last-use.
        live.clear()
        live |= w.ex.exc
        _process_reads_multi(list(stmt.exprs()), live, w)

    elif isinstance(stmt, (TpyBreak, TpyContinue)):
        _jump(stmt, live, w.ex.loops)

    elif isinstance(stmt, TpyWith):
        _analyze_with(stmt, live, w)

    elif isinstance(stmt, TpyBlock):
        _analyze_run(stmt.body, live,
                     replace(w, block_names=frozenset(stmt.names)))

    elif isinstance(stmt, TpyTry):
        _analyze_try(stmt, live, w)

    elif isinstance(stmt, TpyDelVar):
        for name in stmt.names:
            live.discard(name)
            live.add(DelReach(name))

    elif isinstance(stmt, TpyNestedDef):
        # Its captures are pinned for the whole body (analyze_last_uses).
        _kill(stmt.func.name, live)

    else:
        # Non-terminating, non-defining statements (yield, expr-stmt, assert,
        # del-item, del-attr, ...): process every read-bearing child expression
        # in one pass (a statement is one C++ full-expression for sequencing).
        # Routing through exprs() means a future read-bearing statement is
        # covered automatically rather than silently dropping its reads.
        _process_reads_multi(list(stmt.exprs()), live, w,
                             stmt.surely_evaluated_exprs())


def _jump(stmt: TpyBreak | TpyContinue, live: set[Holder],
          loops: _Loops) -> None:
    """Nothing after a jump runs before its target, so the live set there is
    the target's. The parser rejects a jump outside a loop."""
    live.clear()
    if loops:
        live |= (loops[-1].brk if isinstance(stmt, TpyBreak)
                 else loops[-1].cont)


def _names_live_after(bodies: list[list[TpyStmt]], live: set[Holder],
                      w: _Walk) -> frozenset[Holder]:
    """The names live after a compound statement whose sub-bodies are
    `bodies`, `live` being liveness after it: a jump out of a body, a return
    and an exception leave the statement too, and a `del` no binding comes
    before names its target."""
    after = (live | _jump_targets(bodies, w.ex.loops) | w.ex.ret | w.ex.exc)
    return (_holders(after)
            | {h.name for h in after if isinstance(h, DelReach)})


def _analyze_if(stmt: TpyIf, live: set[Holder], w: _Walk) -> None:
    """Analyze if/else with branch merging. `live` on entry is liveness
    after the statement, which `TpyIf.live_names_after` records (a jump out
    of an arm, a return and an exception leave the statement too, and a
    `del` no binding comes before names its target)."""
    if w.mark:
        stmt.live_names_after = _names_live_after(
            [stmt.then_body, stmt.else_body], live, w)
    then_terminates = stmts_terminate(stmt.then_body, any_with_suppresses=True)
    else_terminates = stmts_terminate(stmt.else_body, any_with_suppresses=True)

    # If a branch terminates, post-if code is unreachable on that path --
    # start from where a return or an exception lands instead of inheriting
    # post-if liveness. A `break` or `continue` among the terminators
    # installs its own target.
    landing = w.ex.ret | w.ex.exc
    live_then = set(landing) if then_terminates else live.copy()
    _analyze_stmts_backward(stmt.then_body, live_then, w)

    live_else = set(landing) if else_terminates else live.copy()
    _analyze_stmts_backward(stmt.else_body, live_else, w)

    # After both branches: union (conservative -- live if used in either path)
    live.clear()
    live.update(live_then)
    live.update(live_else)

    # Process condition reads (evaluated before either branch)
    _process_reads(stmt.condition, live, w)


def _analyze_match(stmt: TpyMatch, live: set[Holder], w: _Walk) -> None:
    """Analyze match/case: the arms are tried in order, and an arm whose
    pattern or guard fails hands over to the next one -- past the last, to the
    code after the match (sema decides exhaustiveness after this prescan, so
    every match is taken to be able to fall through)."""
    # Case patterns are not read-tracked: value patterns (`case X.Y:`) reference
    # module-level constants, never movable locals, so they carry no last-use.
    # A subject that names storage is bound by reference, and every arm's
    # pattern tests it again.
    held = (frozenset(n.name for n in _collect_reads_expr(stmt.subject))
            if isinstance(stmt.subject, (TpyName, TpyFieldAccess, TpySubscript))
            else frozenset())
    fall = live.copy()
    for case in reversed(stmt.cases):
        arm_terminates = stmts_terminate(case.body, any_with_suppresses=True)
        arm_live = set(w.ex.ret | w.ex.exc) if arm_terminates else live.copy()
        _analyze_stmts_backward(case.body, arm_live, w)
        arm_live |= fall
        if case.guard is not None:
            # A guard hands over to the next arm when it fails, so what
            # the match surely evaluates decides whether its walrus ran.
            sure = stmt.surely_evaluated_exprs()
            _process_reads(case.guard, arm_live, w,
                           sure=[case.guard] if any(
                               case.guard is x for x in sure) else [])
        if w.mark:
            case.live_names_after = _holders(arm_live)
        # The pattern binds its captures before the guard runs; a pattern
        # that fails hands `fall` on unchanged.
        for cap in iter_capture_bindings(case.pattern):
            _kill(cap.name, arm_live)
        fall = arm_live | fall | held

    live.clear()
    live.update(fall)
    # Subject expression reads
    _process_reads(stmt.subject, live, w)


_LOOP_PASSES = 4


def _loop_zero_trip_live(stmt: TpyWhile | TpyForEach,
                         exit_live: frozenset[Holder]) -> frozenset[Holder]:
    """What a loop that runs zero times keeps live: `exit_live` (the else
    clause's live-in) -- none of it after `while True:`, whose head is never
    false."""
    if isinstance(stmt, TpyWhile) and while_head_always_true(stmt):
        return frozenset()
    return exit_live


def loop_iterator(loop: TpyForEach) -> IterHolder:
    """The holder the running iterator of `loop` is live as: every header
    pulls from it, so it is live wherever the loop can come back to its
    header, and nowhere a `break` or `return` leaves for. The alias-rebind
    replay holds the iterator's loans under an equal holder, so a live set
    answers for it."""
    return IterHolder(loop)


def _loop_header_seed(stmt: TpyWhile | TpyForEach,
                      exit_live: frozenset[Holder]) -> frozenset[Holder]:
    """The header's live set before the body is counted: the normal exit
    (none of it after `while True:`), a `while` condition's reads, which
    every iteration evaluates, and a `for` loop's iterator, which every
    iteration pulls from."""
    exit_live = _loop_zero_trip_live(stmt, exit_live)
    if isinstance(stmt, TpyWhile):
        return exit_live | _read_names(_collect_reads_expr(stmt.condition))
    return exit_live | {loop_iterator(stmt)}


def _loop_header_pass(stmt: TpyWhile | TpyForEach, header: frozenset[Holder],
                      after: frozenset[Holder], w: _Walk) -> frozenset[Holder]:
    """One backward pass over the body with its end and every `continue`
    landing on `header`: the header live set that implies."""
    body_live = set(header)
    _analyze_stmts_backward(
        stmt.body, body_live, _live_only(w, _in_loop(w.ex, after, header)))
    if isinstance(stmt, TpyForEach):
        _kill(stmt.var, body_live)
    return header | body_live


def _loop_header(stmt: TpyWhile | TpyForEach, exit_live: frozenset[Holder],
                 after: frozenset[Holder], w: _Walk) -> frozenset[Holder]:
    """The stabilized header live set, for the marking and live-only walks.

    A single pass from the seed is already the fixpoint -- every transfer is
    a union of gen/kill paths, and a path through the header twice gens
    nothing the one-iteration paths do not. A mark is only as sound as this
    set, so a second pass confirms it, and a set that does not settle within
    the cap widens to every name the body could reach."""
    header = _loop_header_seed(stmt, exit_live)
    for _ in range(_LOOP_PASSES):
        nxt = _loop_header_pass(stmt, header, after, w)
        if nxt == header:
            return header
        header = nxt
    return (header | after | w.pinned
            | {n.name for n in _all_read_names(stmt.body)})


def _in_loop(ex: _Exits, after: frozenset[Holder],
             header: frozenset[Holder]) -> _Exits:
    return ex._replace(loops=ex.loops + (_LoopTargets(after, header),))


def _loop_head(stmt: TpyWhile | TpyForEach) -> TpyExpr:
    return stmt.iterable if isinstance(stmt, TpyForEach) else stmt.condition


def _loop_head_names(stmt: TpyForEach) -> list[str]:
    head = stmt.body[0] if stmt.is_tuple_unpack and stmt.body else None
    if (isinstance(head, TpyTupleUnpack) and isinstance(head.value, TpyName)
            and head.value.name == stmt.var):
        return [stmt.var, *(t for t in head.targets if t is not None)]
    return [stmt.var]


def _analyze_loop(stmt: TpyWhile | TpyForEach, live: set[Holder],
                  w: _Walk) -> None:
    after = frozenset(live)
    if stmt.orelse:
        _analyze_stmts_backward(stmt.orelse, live, w)
    exit_live = frozenset(live)
    if w.mark and isinstance(stmt, TpyForEach):
        # An unpacking head's variables are its targets.
        names = _loop_head_names(stmt)
        stmt.var_live_after = any(n in after or n in exit_live
                                  for n in names)
    header = _loop_header(stmt, exit_live, after, w)
    if not w.mark:
        live.clear()
        live |= header
        if isinstance(stmt, TpyForEach):
            live.discard(loop_iterator(stmt))
        _process_reads(_loop_head(stmt), live, w)
        return
    # Every name live at the header comes back to it from the body's end
    # and every `continue`: a read reaching one with no binding between may
    # run again on the same binding.
    loop_id = id(stmt)
    carries = {LoopCarry(loop_id, h) for h in header if isinstance(h, str)}
    saved = w.ex
    saved_carry = w.carry_loops
    w.ex = _in_loop(w.ex, after, header | carries)
    w.carry_loops = saved_carry + (loop_id,)
    live.clear()
    live |= header | carries
    _analyze_stmts_backward(stmt.body, live, w)
    w.ex = saved
    # A for loop binds its variable at the header on every iteration, and
    # the head either enters the body or takes the normal exit straight away.
    # Its iterator is made by the loop statement itself.
    if isinstance(stmt, TpyForEach):
        _kill(stmt.var, live)
        live.discard(loop_iterator(stmt))
    live |= _loop_zero_trip_live(stmt, exit_live)
    # A `while` condition runs again after the body; a `for` head's source
    # is read once, before the first iteration.
    if isinstance(stmt, TpyForEach):
        w.carry_loops = saved_carry
        live -= carries
        _process_reads(_loop_head(stmt), live, w)
    else:
        _process_reads(_loop_head(stmt), live, w)
        w.carry_loops = saved_carry
        live -= carries


def _all_read_names(stmts: list[TpyStmt]) -> list[TpyName]:
    """May over-collect defined names (e.g. a plain assign target renders as a
    TpyName); callers only consult node identity against `last_uses`, where
    those surplus nodes never appear, so the surplus is harmless.
    """
    result: list[TpyName] = []
    for stmt in stmts:
        for expr in stmt.exprs():
            result.extend(_collect_reads_expr(expr))
        for body in stmt.sub_bodies():
            result.extend(_all_read_names(body))
    return result


def collect_finally_return_candidates(stmts: list[TpyStmt]) -> IdentitySet:
    """The TpyName nodes that are the direct `return <name>` value inside
    a try with a non-suspending finally -- EVERY such return, regardless of
    whether the finally body mentions the name. The finally can reach the
    local's storage through channels no syntactic read-scan can enumerate
    (aliases, closures, Ptr), and deferring an untouched local is
    semantically identical to the eager move -- so candidacy is structural,
    not read-based; only the suspending-finally subtree is excluded (the
    CFG pending-return slot has no deferred-capture recipe, and a stamp
    there would silently accept shapes that must keep their loud
    diagnostics).

    Such a read is consumable at the return site despite any later finally
    access: on the return path codegen defers the materialization until
    after the inline finally chain, and on the exception path the return
    never executed. Sema consults this set to restore the auto-move mark
    (which the finally's reads, live at the return's landing, withhold) and
    to stamp TpyReturn.finally_deferred_capture for eligible reference-type
    shapes. A name a closure captures is a candidate too: the move happens
    after the finally, which is where CPython's pending return reads it; a
    closure run after that (from a local's `__del__`) is
    BUGS.md#closure-run-after-finally-reads-moved-return.
    """
    out: IdentitySet = IdentitySet()
    rebound = collect_nested_def_nonlocal_rebinds(stmts)
    _walk_finally_returns(stmts, 0, out, rebound, IdentitySet(),
                          suppressed=False)
    return out


def collect_finally_rebound_returns(stmts: list[TpyStmt]) -> IdentitySet:
    """The returned name members that a finally REBINDS -- the ones kept on
    the eager capture, which copies them before the chain."""
    kept: IdentitySet = IdentitySet()
    rebound = collect_nested_def_nonlocal_rebinds(stmts)
    _walk_finally_returns(stmts, 0, IdentitySet(), rebound, kept,
                          suppressed=False)
    return kept


def collect_nested_def_nonlocal_rebinds(stmts: list[TpyStmt], *,
                                        include_del: bool = False) -> set[str]:
    """Nonlocal names a nested def REBINDS (assigns the name itself, not a
    field). Such a rebind overwrites the outer local's storage in place (the
    reassigned-var scan does not see nested-def writes, so the local has no
    slot indirection -- BUGS.md), which would clobber a deferred return's
    borrow; those names keep the eager capture. Mutation-only nonlocal use
    (`b.n += 1`) does NOT exclude -- that is the aliasing deferral exists
    for. Name-level aug-assign counts as a rebind conservatively.
    `include_del` also counts a nested `nonlocal x; del x`; the finally
    return candidacy leaves it out, since its own closure-del guard rejects
    that shape.
    """
    rebound: set[str] = set()

    def scan_def(func: TpyFunction) -> None:
        nonlocals: set[str] = set()
        assigned: set[str] = set()

        def walk(body: list[TpyStmt]) -> None:
            for s in body:
                if isinstance(s, TpyNonlocal):
                    nonlocals.update(s.names)
                elif isinstance(s, TpyVarDecl):
                    assigned.add(s.name)
                elif isinstance(s, TpyAugAssign) and isinstance(s.target, TpyName):
                    assigned.add(s.target.name)
                elif isinstance(s, TpyTupleUnpack):
                    assigned.update(n for n in s.targets if n is not None)
                elif isinstance(s, TpyForEach):
                    assigned.add(s.var)
                elif include_del and isinstance(s, TpyDelVar):
                    assigned.update(s.names)
                for b in s.sub_bodies():
                    walk(b)

        walk(func.body)
        rebound.update(nonlocals & assigned)

    def find_defs(body: list[TpyStmt]) -> None:
        for s in body:
            if isinstance(s, TpyNestedDef):
                scan_def(s.func)
            for b in s.sub_bodies():
                find_defs(b)

    find_defs(stmts)
    return rebound


def collect_deleted_names(stmts: list[TpyStmt]) -> set[str]:
    """Names a `del` in this body (not a nested def's) unbinds."""
    out: set[str] = set()

    def walk(body: list[TpyStmt]) -> None:
        for s in body:
            if isinstance(s, TpyDelVar):
                out.update(s.names)
            if isinstance(s, TpyNestedDef):
                continue
            for b in s.sub_bodies():
                walk(b)

    walk(stmts)
    return out


def tuple_literal_leaves(expr: TpyExpr, path: tuple[int, ...] = ()
                         ) -> 'list[tuple[tuple[int, ...], TpyExpr]]':
    """The non-tuple members of a (possibly nested) tuple literal with their
    index paths, left to right -- the order the literal evaluates them."""
    if not isinstance(expr, TpyTupleLiteral):
        return [(path, expr)]
    out: list[tuple[tuple[int, ...], TpyExpr]] = []
    for i, e in enumerate(expr.elements):
        out.extend(tuple_literal_leaves(e, path + (i,)))
    return out


def _finally_rebinds(body: list[TpyStmt]) -> set[str]:
    """Names a finally body rebinds at name level (a nested def's body is its
    own scope). A deferred return aliases the local's storage, so a rebind
    there would overwrite the pending object in place -- CPython's pending
    return keeps the object it named -- and such a name keeps the eager
    capture. `del` stays out: it is rejected against a deferred return."""
    out: set[str] = set()
    for s in body:
        names = written_names(s) if not isinstance(s, TpyDelVar) else set()
        if isinstance(s, TpyAugAssign) and isinstance(s.target, TpyName):
            # Left to sema: only it knows whether the operator updates in
            # place or rebinds (`__iadd__` vs `__add__`).
            names.discard(s.target.name)
        out |= names
        if isinstance(s, TpyNestedDef):
            continue
        for b in s.sub_bodies():
            out |= _finally_rebinds(b)
    return out


def _walk_finally_returns(stmts: list[TpyStmt], finally_depth: int,
                          out: IdentitySet, rebound: set[str],
                          kept: IdentitySet, *, suppressed: bool) -> None:
    for stmt in stmts:
        if isinstance(stmt, TpyReturn):
            if not suppressed and finally_depth > 0:
                # A returned tuple literal's name members are the same
                # pending-return aliases, one per element.
                for _, leaf in tuple_literal_leaves(stmt.value):
                    if isinstance(leaf, TpyNamedExpr):
                        # A walrus returns the read of its name (sema
                        # analyzes it where the walrus rebinds).
                        leaf = walrus_binding_read(leaf)
                    if not isinstance(leaf, TpyName):
                        continue
                    if leaf.name in rebound:
                        kept.add(leaf)
                    else:
                        out.add(leaf)
        elif isinstance(stmt, TpyNestedDef):
            # A nested def's returns exit the inner function; the enclosing
            # finallies never run for them. Its own analysis pass covers it.
            continue
        elif isinstance(stmt, TpyTry) and stmt.finally_body:
            sub_suppressed = (suppressed
                              or stmts_have_any_suspension(stmt.finally_body))
            inner = rebound | _finally_rebinds(stmt.finally_body)
            _walk_finally_returns(stmt.try_body, finally_depth + 1, out,
                                  inner, kept, suppressed=sub_suppressed)
            for h in stmt.handlers:
                _walk_finally_returns(h.body, finally_depth + 1, out,
                                      inner, kept, suppressed=sub_suppressed)
            _walk_finally_returns(stmt.else_body, finally_depth + 1, out,
                                  inner, kept, suppressed=sub_suppressed)
            # A return in the finally body itself overrides at chain position
            # (no deferral); only outer finallies apply to it.
            _walk_finally_returns(stmt.finally_body, finally_depth, out,
                                  rebound, kept, suppressed=sub_suppressed)
        else:
            for body in stmt.sub_bodies():
                _walk_finally_returns(body, finally_depth, out,
                                      rebound, kept, suppressed=suppressed)


def _analyze_with(stmt: TpyWith, live: set[Holder], w: _Walk) -> None:
    """Analyze a with statement. `__exit__` runs after the body on every path
    and reads the context manager, so the manager's root names are live
    across the whole body -- a consume of the manager inside its own body
    must never be a last use (the epilogue would call `__exit__` on a
    moved-from object). The body is otherwise a plain sequential block:
    recurse it, kill the `as` targets (bound at entry), then process the
    context-manager expressions (evaluated at entry). An exception from the
    body lands on what is live after the `with` too: its `__exit__` may
    swallow it.

    `live` on entry is liveness AFTER the statement, which is exactly the
    question `TpyWithItem.target_read_after` asks, so stamp it here rather
    than re-deriving it from source order: this walk already knows that a
    closure capture keeps a name live everywhere, that a loop body runs
    again, that an exception can leave the try mid-body, and that a rebind
    only kills from its own position.
    """
    # A jump out of the body leaves the statement too, and so do a return and
    # an exception, to an enclosing finally or handler.
    if w.mark:
        after = (live | _jump_targets([stmt.body], w.ex.loops) | w.ex.ret
                 | w.ex.exc)
        for item in stmt.items:
            if item.target is not None:
                item.target_read_after = item.target in after
    mgr_roots: set[str] = set()
    for item in stmt.items:
        mgr_roots |= _read_names(_collect_reads_expr(item.context_expr))
    live |= mgr_roots
    saved = w.ex
    # The manager may swallow an exception from the body and fall through to
    # the code after the `with`: sema decides whether `__exit__` can, after
    # this prescan, so every `with` is taken to.
    w.ex = w.ex._replace(exc=w.ex.exc | frozenset(live))
    _analyze_stmts_backward(stmt.body, live, w)
    w.ex = saved
    # A body-internal kill (reassignment of the manager var) drops the seed
    # above; retract any marks the body walk still handed to manager reads --
    # __exit__ reads the manager on every path, so none can be a last use.
    if w.mark and mgr_roots:
        for node in _all_read_names(stmt.body):
            if node.name in mgr_roots:
                w.last_uses.discard(node)
    for item in reversed(stmt.items):
        if item.target is not None:
            _kill(item.target, live)
        _process_reads(item.context_expr, live, w)


def _jump_targets(bodies: list[list[TpyStmt]], loops: _Loops) -> set[Holder]:
    """What the `break` / `continue` statements leaving `bodies` for the
    enclosing loop keep live at their targets."""
    out: set[Holder] = set()
    if not loops:
        return out
    if any(_has_loop_jump(b, TpyBreak) for b in bodies):
        out |= loops[-1].brk
    if any(_has_loop_jump(b, TpyContinue) for b in bodies):
        out |= loops[-1].cont
    return out


def _try_exit_bodies(stmt: TpyTry) -> list[list[TpyStmt]]:
    return [stmt.try_body, stmt.else_body, *(h.body for h in stmt.handlers)]


def _finally_seed(stmt: TpyTry, live: set[Holder], w: _Walk) -> set[Holder]:
    """What is live after the finally on every way out but a return's own
    value: the fall-through, and the landings of the jumps, returns and
    exceptions that leave through it."""
    seed = live | _jump_targets(_try_exit_bodies(stmt), w.ex.loops)
    if stmt.finally_body:
        seed |= w.ex.ret | w.ex.exc
    return seed


def _returned_names_by_try(stmts: list[TpyStmt]) -> IdentityMap:
    """For each try with a finally, the names the returns leaving through it
    return -- from its try body, handlers or else, at any depth, but not
    from its own finally or a nested def. A deferred return reads them after
    the finally; an eagerly captured one before it, where keeping them live
    only costs a copy the finally would not need."""
    out: IdentityMap = IdentityMap()

    def walk(body: list[TpyStmt], enclosing: list[TpyTry]) -> None:
        for s in body:
            if isinstance(s, TpyNestedDef):
                continue
            if isinstance(s, TpyReturn) and s.value is not None:
                names = {leaf.name for _, leaf in tuple_literal_leaves(s.value)
                         if isinstance(leaf, TpyName)}
                for t in enclosing:
                    out[t] = out.get(t, frozenset()) | names
            if isinstance(s, TpyTry) and s.finally_body:
                for b in _try_exit_bodies(s):
                    walk(b, enclosing + [s])
                walk(s.finally_body, enclosing)
                continue
            for b in s.sub_bodies():
                walk(b, enclosing)

    walk(stmts, [])
    return out


def _through_finally(stmt: TpyTry, through: frozenset[Holder],
                     returned: frozenset[str], ex: _Exits) -> _Exits:
    """Where a jump, return or exception inside the try, a handler or the
    else lands: with a finally, on its live-in (`through`, the finally
    walked from every way out), and a return also keeps the names it
    returns, which a deferred return reads after the finally. Without a
    finally, they go straight to the enclosing landings."""
    if not stmt.finally_body:
        return ex
    # The finally's live-in is shared by every way through it, but a break,
    # a return or an exception only reaches a next iteration if its own
    # landing does -- unless the finally itself may continue. A `break` in
    # the finally redirects any of them to the innermost loop's exit, which
    # reaches the enclosing loops' next iterations but not its own.
    if _has_loop_jump(stmt.finally_body, TpyContinue):
        loops = ex.loops[:-1] + ((_LoopTargets(through, through),)
                                 if ex.loops else ())
        return _Exits(loops, through | returned, through)
    plain = frozenset(h for h in through if not isinstance(h, LoopCarry))
    if not ex.loops:
        return _Exits((), plain | returned | _carries(ex.ret),
                      plain | _carries(ex.exc))
    exit_carries = _carries(ex.loops[-1].brk)
    redirected = (exit_carries
                  if _has_loop_jump(stmt.finally_body, TpyBreak)
                  else frozenset())
    loops = ex.loops[:-1] + (_LoopTargets(plain | exit_carries, through),)
    return _Exits(loops, plain | returned | _carries(ex.ret) | redirected,
                  plain | _carries(ex.exc) | redirected)


def _carries(live: frozenset[Holder]) -> frozenset[Holder]:
    return frozenset(h for h in live if isinstance(h, LoopCarry))


def _analyze_try(stmt: TpyTry, live: set[Holder], w: _Walk) -> None:
    """Analyze a try statement.

    finally runs last on every path; handlers run on the exception path; else
    runs on the normal path after the try body. The walk sets where an
    exception lands for each part -- the try body's is the handlers and what
    the handlers' own exceptions reach, a handler's or the else's is the
    finally, the finally's is the enclosing landing -- and every statement
    keeps its landing live, so a consume anywhere in the try cannot move a
    value an exception path still reads.

    The same landing is live ENTERING the statement: a terminator in the try
    body clears the live set (nothing follows it on the normal path), which
    would otherwise report a name read only on the exception path as dead
    before the try.
    """
    # The finally's marks must hold on every way into it, the names a
    # deferred return reads after it included. The ways through it share one
    # live-in without those names -- one more walk, and only when marking, so
    # nested finallies stay linear -- and the return adds them back.
    seed = _finally_seed(stmt, live, w)
    returned = w.returned_through.get(stmt, frozenset())
    # A name the finally rebinds is captured before it (the eager return), so
    # only its reads in the finally keep it live on the way out.
    deferred = (returned - _finally_rebinds(stmt.finally_body)
                if stmt.finally_body else returned)
    through = set(seed)
    if stmt.finally_body:
        if w.mark:
            _analyze_stmts_backward(stmt.finally_body, seed | returned, w)
            _analyze_stmts_backward(stmt.finally_body, through,
                                    _live_only(w, w.ex))
        else:
            _analyze_stmts_backward(stmt.finally_body, through, w)
    normal = through

    saved = w.ex
    w.ex = after_handlers = _through_finally(
        stmt, frozenset(through), frozenset(deferred), w.ex)
    handler_union: set[Holder] = set()
    for h in stmt.handlers:
        h_live = normal.copy()
        _analyze_stmts_backward(h.body, h_live, w)
        if h.binding is not None:
            _kill(h.binding, h_live)
        handler_union |= h_live

    else_live = normal.copy()
    if stmt.else_body:
        _analyze_stmts_backward(stmt.else_body, else_live, w)

    # Try body: normal exit flows to else, an exception at any point to a
    # handler, or past them to where an exception from a handler goes.
    body_exc = frozenset(handler_union) | after_handlers.exc
    w.ex = after_handlers._replace(exc=body_exc)
    live.clear()
    live.update(else_live | handler_union)
    _analyze_stmts_backward(stmt.try_body, live, w)
    w.ex = saved
    live |= body_exc


# -- Read collection ----------------------------------------------------------

def _kill_unless_read(name: str, read_exprs: list[TpyExpr],
                      live: set[Holder]) -> None:
    """Apply a definition's kill of `name`, honouring the reads in the same
    statement: the backward transfer is (live_after - kills) | reads, so a
    self-referential definition (`g = g.next()`, `a, b = b, a`) leaves the
    name live entering the statement.

    Marking still happens against live_after (the reads are processed before
    this call), so which sites auto-move is unchanged -- only what the
    statements above see.
    """
    live.discard(DelReach(name))
    _kill_carry(name, live)
    if any(n.name == name
           for expr in read_exprs
           for n in _collect_reads_expr(expr)):
        return
    live.discard(name)


def _process_reads(expr: TpyExpr, live: set[Holder], w: _Walk,
                   sure: 'list[TpyExpr] | None' = None) -> None:
    """Collect name reads in an expression, mark last uses, update live set
    (`sure`: as `_process_reads_multi`'s)."""
    _process_reads_multi([expr], live, w, sure)


def _process_reads_multi(exprs: list[TpyExpr], live: set[Holder],
                         w: _Walk,
                         sure: 'list[TpyExpr] | None' = None) -> None:
    """Like _process_reads, but over all of one statement's expressions at
    once. The multi-occurrence suppression below must see every read the
    statement emits into a single C++ full-expression -- splitting value and
    target reads into separate calls let a consume in the value be marked
    last-use while the target read of the same variable was sequenced
    indeterminately around it (e.g. `d[len(b.items)] = k.take(b)`).
    """
    if not w.mark:
        for expr in exprs:
            live.update(_read_names(_collect_reads_expr(expr)))
        return
    walruses: list[TpyNamedExpr] = []
    reads: list[TpyName] = []
    own: list[tuple[TpyName, TpyExpr]] = []
    repeated = IdentitySet()
    for expr in exprs:
        reads.extend(_collect_reads_expr(expr, None, repeated, walruses,
                                         own))
    if w.carry_loops:
        for node in reads:
            if any(LoopCarry(loop, node.name) in live
                   for loop in w.carry_loops):
                repeated.add(node)
    if not reads and not walruses and not own:
        return
    # A walrus evaluates to a read of its target, after its write: that read
    # is classified as every other (sema analyzes it where the walrus
    # rebinds), but keeps nothing live before the statement.
    implied: list[TpyName] = []
    for wal in walruses:
        read = walrus_binding_read(wal)
        implied.append(read)
        if wal in repeated:
            repeated.add(read)
    w.repeated_reads |= repeated
    # Each comprehension's own variables are bindings of their own: neither
    # the enclosing scope's reads of the same spelling nor what that scope
    # keeps live, pins or aliases bear on them.
    by_comp: dict[int, list[TpyName]] = {}
    for node, comp in own:
        by_comp.setdefault(id(comp), []).append(node)
    for comp_reads in by_comp.values():
        _mark_last_uses(exprs, comp_reads, repeated, set(), w, outer=False)
    written = reads
    reads = reads + implied
    _mark_last_uses(exprs, reads, repeated, live, w)

    # The walrus targets the statement surely writes (`sure_walrus_targets`
    # over `sure`, the expressions it always evaluates) are definitions, and
    # the statement's reads are live before it whichever side of a walrus
    # they sit on (`(x := x + "!")` reads the old `x`). A pending `del`
    # survives one: liveness runs before analysis, so it cannot tell
    # whether a walrus surely runs.
    for name in sure_walrus_targets(exprs if sure is None else sure):
        live.discard(name)
        _kill_carry(name, live)
    live.update(_read_names(written))


def _mark_last_uses(exprs: list[TpyExpr], reads: list[TpyName],
                    repeated: IdentitySet, live: set[Holder], w: _Walk, *,
                    outer: bool = True) -> None:
    """Mark the last uses among `reads`, all of one statement's
    expressions `exprs`: a name read once there (C++ argument evaluation
    order is unspecified), at a read that does not run again, not live
    after, and with no live `T&` alias (a dangling reference); a pinned
    name is live even where a `return` / `raise` / jump reset the set. Not
    `outer`: the reads of one comprehension's own variables, which the
    enclosing scope's captures, pins and aliases do not reach."""
    name_counts: dict[str, int] = {}
    for node in reads:
        name_counts[node.name] = name_counts.get(node.name, 0) + 1
    if "super" in name_counts and "self" in name_counts:
        # `super()` reads `self`.
        name_counts["self"] += name_counts["super"]
    for node in reads:
        if name_counts[node.name] != 1 or node in repeated:
            continue
        if outer and (node.name in w.captured or node.name in live
                      or node.name in w.pinned
                      or _has_live_alias(node.name, live, w.source_aliases,
                                         w.detached_aliases)):
            continue
        w.last_uses.add(node)
        if outer:
            _note_same_stmt_aliases(node, name_counts, w)
    _mark_distinct_field_reads(exprs, reads, name_counts, repeated, live, w,
                               outer=outer)


def _read_names(reads: list[TpyName]) -> set[str]:
    """The names `reads` keep live: each read's, and `self` for a `super`
    read (`super()` reads `self`)."""
    names = {n.name for n in reads}
    if "super" in names:
        names.add("self")
    return names


def _mark_distinct_field_reads(exprs: list[TpyExpr], reads: list[TpyName],
                               name_counts: dict[str, int],
                               repeated: IdentitySet, live: set[Holder],
                               w: _Walk, *, outer: bool = True) -> None:
    """`_Walk.distinct_field_reads` for one statement's reads: a name
    read several times, each time as `name.f`, under the conditions a last
    use takes otherwise. `super()` reads `self` whole. Not `outer`: the
    reads of one comprehension's own variables, which the enclosing
    scope's captures, pins and aliases do not reach."""
    fields = IdentityMap()
    stack = list(exprs)
    while stack:
        e = stack.pop()
        if isinstance(e, TpyLambda):
            continue
        if isinstance(e, TpyFieldAccess) and isinstance(e.obj, TpyName):
            fields[e.obj] = e.field
        stack.extend(e.children())
    by_name: dict[str, list[TpyName]] = {}
    for node in reads:
        if name_counts[node.name] > 1:
            by_name.setdefault(node.name, []).append(node)
    for name, nodes in by_name.items():
        got = [fields.get(n) for n in nodes]
        if (None in got or (name == "self" and "super" in name_counts)
                or any(n in repeated for n in nodes)):
            continue
        if outer and (name in w.captured or name in live
                      or name in w.pinned
                      or _has_live_alias(name, live, w.source_aliases,
                                         w.detached_aliases)):
            continue
        for n in nodes:
            w.distinct_field_reads[n] = tuple(got)
            if outer:
                _note_same_stmt_aliases(n, name_counts, w)


def _note_same_stmt_aliases(node: TpyName, name_counts: dict[str, int],
                            w: _Walk) -> None:
    """`_Walk.same_stmt_alias_reads` for a read marked dead here: the
    aliases of its object the same statement also reads."""
    read_aliases = (w.source_aliases.get(node.name, set())
                    - w.detached_aliases) & set(name_counts)
    if read_aliases:
        w.same_stmt_alias_reads[node] = frozenset(read_aliases)


def _collect_reads_expr(expr: TpyExpr,
                        walrus_defs: set[str] | None = None,
                        repeat_reads: IdentitySet | None = None,
                        walruses: list[TpyNamedExpr] | None = None,
                        own_reads: 'list[tuple[TpyName, TpyExpr]] | None' = None,
                        lambda_reads: list[TpyName] | None = None,
                        ) -> list[TpyName]:
    """Collect TpyName nodes read (not defined) in an expression.

    Uses TpyExpr.children() for iterative traversal.
    If walrus_defs is provided, also records walrus (:=) target names into it
    (those are definitions, not reads, and are excluded from the returned list).
    `walruses`, when given, collects every walrus outside a lambda.
    A lambda's free-name reads are reads here too (`_lambda_free_reads`).
    `repeat_reads`, when given, records the reads (and walruses) that may run
    more than once per evaluation of `expr`, so none of them is a last use: a
    lambda's free-name reads, and a comprehension's reads outside its first
    iterable (the element, the filters and the later iterables run once per
    item) of any name but the clause variables bound once per that item.
    A read of a comprehension's own variable is no read of the scope `expr`
    is written in: it is left out, and collected into `own_reads` when
    given, paired with the comprehension that binds it (a last use of that
    comprehension's variable). `lambda_reads`, when given, collects the
    returned reads a lambda makes.
    """
    result: list[TpyName] = []
    own_out: list[tuple[TpyName, TpyExpr]] = (
        own_reads if own_reads is not None else [])
    # Each entry carries, inside a comprehension's per-item part, the clause
    # variables bound there (None outside one), and the names a
    # comprehension around it binds, each to the innermost such
    # comprehension: a read of one is a read of that comprehension's own
    # variable, not of the scope `expr` is written in.
    stack: list[tuple[TpyExpr, frozenset[str] | None,
                      dict[str, TpyExpr]]] = [(expr, None, {})]
    while stack:
        node, bound, own = stack.pop()
        if isinstance(node, TpyName):
            if node.name in own:
                own_out.append((node, own[node.name]))
            else:
                result.append(node)
            if (bound is not None and node.name not in bound
                    and repeat_reads is not None):
                repeat_reads.add(node)
            continue
        if isinstance(node, TpyNamedExpr):
            if walrus_defs is not None:
                walrus_defs.add(node.target)
            if walruses is not None:
                walruses.append(node)
                if bound is not None and repeat_reads is not None:
                    repeat_reads.add(node)
        if isinstance(node, TpyLambda):
            for n in _lambda_free_reads(node):
                if n.name in own:
                    own_out.append((n, own[n.name]))
                else:
                    result.append(n)
                    if lambda_reads is not None:
                        lambda_reads.append(n)
                if repeat_reads is not None:
                    repeat_reads.add(n)
            continue
        scope = comp_scope(node)
        if scope is not None:
            # What runs once per item of clause i may take a last use only
            # of what clause i binds.
            gens = node.generators
            stack.append((scope.outer, bound, own))
            inner = own | {n: node for n in scope.bound}
            stack.extend((e, frozenset(gens[i].targets), inner)
                         for e, i in scope.inner)
            continue
        stack.extend((c, bound, own) for c in node.children())
    return result


def _lambda_free_reads(lam: TpyLambda) -> list[TpyName]:
    """The enclosing names a lambda body reads: the body minus the lambda's
    params and the names it binds. The lambda may run any time after it is
    built, so those names stay live where it is built -- but a read inside it
    is never a last use (the body may run again)."""
    bound: set[str] = set()
    reads = _collect_reads_expr(lam.body, bound)
    bound.update(lam.param_names)
    return [n for n in reads if n.name not in bound]
