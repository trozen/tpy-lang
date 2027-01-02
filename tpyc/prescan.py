"""Pre-scan utilities for TurboPython function bodies.

Pure AST walking -- no type registry or analysis context needed.
Run once in sema; results consumed by both sema and codegen.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields as dc_fields, replace
from itertools import chain

from .parse import (
    TpyStmt, TpyExpr, TpyVarDecl, TpyTupleUnpack, TpyAssign, TpyAugAssign,
    TpyForEach, TpyWith, TpyName, TpySubscript,
    TpyCall, TpyBinOp, TpyChainedCompare, TpyUnaryOp, TpyMethodCall,
    TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral,
    TpyBoolLiteral, TpyNoneLiteral,
    TpyCoerce, TpyFieldAccess, TpyIfExpr, TpyNamedExpr,
    TpyNestedDef, TpyFunction,
    TpyFStringValue, TpyComprehensionGenerator,
    TpyTupleLiteral, TpyFString,
    TpyDelVar, TpyDelAttr, TpyDelItem, TpyNonlocal, TpyGlobal, TpyTry,
    TpyLambda, TpyMatch, TpyWhile, TpyAwait, TpyIf,
    TpyPattern, TpyCapturePattern, TpyAsPattern, TpyOrPattern,
    TpyGeneratorExpression,
)
from .parse.nodes import (SourceLocation, as_name_read, bound_names_in, comp_scope,
                          is_property_getter_read,
                          iter_capture_bindings,
                          stmts_have_any_suspension, walk_body_stmts,
                          walk_expr_tree, walrus_bindings, written_names)
from .identity_map import IdentityMap
from .scc import strongly_connected_components
from .typesys import LiteralTag, LiteralValue, TpyType
from .storage_trace import MEMBER_PATH, path_root
from .value_category import CONTAINER_LITERAL_NODES, peel_coerce


@dataclass
class ScanResult:
    """Result of pre-scanning a function body for reassigned variables."""
    reassigned: set[str] = field(default_factory=set)
    rvalue_reassigned: set[str] = field(default_factory=set)
    lvalue_reassigned: set[str] = field(default_factory=set)
    aug_assigned: set[str] = field(default_factory=set)
    # alias_name -> source_name for lvalue-initialized, non-reassigned variables
    # with simple TpyName init (T& reference candidates).
    alias_sources: dict[str, str] = field(default_factory=dict)
    # alias_name -> root_name for locals initialized from a field/subscript
    # chain (a = o.inner, n = xs[0]): the borrowers INTO the root's storage
    # that last-use liveness models.
    chain_alias_sources: dict[str, str] = field(default_factory=dict)
    # name -> location of its first binding in the body (params excluded).
    first_bind_loc: dict[str, SourceLocation | None] = field(default_factory=dict)
    # Bindings whose scope is narrower than the body (comprehension and
    # genexpr loop vars, lambda params, `except ... as`, `match` arm
    # captures); kept apart so they never displace a body binding.
    scoped_bind_loc: dict[str, SourceLocation | None] = field(default_factory=dict)
    # Per local, the statements that are together its first binding
    # (`scan_first_bindings`), and the literal-seeded locals among them
    # (`scan_pending_num_locals`); both filled only on request.
    first_bindings: dict[str, tuple[TpyStmt, ...]] = field(default_factory=dict)
    literal_locals: LiteralLocals | None = None

    def bound_names(self) -> set[str]:
        """Every name the body binds, wherever it binds it: locals declared
        inside a branch or loop, `with`/`for` targets, walrus targets and
        nested-def names, plus every narrower-scoped binding
        (`scoped_bind_loc`: comprehension and genexpr loop vars, lambda
        params, `except ... as`, `match` arm captures). Params are NOT here
        (they are never `_declare`d); a caller that needs the whole binding
        set unions them in.

        A synthesized name must avoid ALL of these, not only the ones
        bound before it: a later binding at the same C++ scope redeclares,
        and one at an inner scope shadows."""
        return set(self.first_bind_loc) | set(self.scoped_bind_loc)


def _declare(name: str, loc: SourceLocation | None, declared: set[str],
             result: ScanResult) -> None:
    declared.add(name)
    result.first_bind_loc.setdefault(name, loc)


@dataclass(frozen=True)
class LiteralConstant:
    """A constant over numeric literals only (`15`, `-3`, `10 + 5`,
    `1 << 40`, `0.1 * 1`): a value with no width of its own. `value` is the
    folded integer, None when not folded (a float, or an operation the
    fold refuses)."""
    is_float: bool
    value: int | None


_CONST_OPS = frozenset(("+", "-", "*", "//", "%", "**", "<<", ">>", "&",
                        "|", "^", "div"))


def literal_constant(
        expr: TpyExpr | None,
        known: 'IdentityMap[TpyExpr, LiteralConstant | None] | None' = None,
) -> LiteralConstant | None:
    """`expr` as a constant over numeric literals only, else None -- the
    one test of a literal store, in the prescan and in sema alike. `known`
    answers for the operands a bottom-up caller already asked about: asking
    at every operator of a long constant is otherwise quadratic."""
    if isinstance(expr, TpyIntLiteral):
        return LiteralConstant(False, expr.value)
    if isinstance(expr, TpyFloatLiteral):
        return LiteralConstant(True, None)
    if isinstance(expr, TpyUnaryOp) and expr.op in ("-", "+", "~"):
        inner = (known[expr.operand] if known and expr.operand in known
                 else literal_constant(expr.operand, known))
        if inner is None or inner.value is None:
            return inner
        value = {"-": -inner.value, "+": inner.value, "~": ~inner.value}[expr.op]
        return LiteralConstant(False, value)
    if isinstance(expr, TpyBinOp) and expr.op in _CONST_OPS:
        # Looked up here and not in a helper: the recursion is as deep as the
        # constant is long, and a second frame per level halves what compiles.
        left = (known[expr.left] if known and expr.left in known
                else literal_constant(expr.left, known))
        right = (known[expr.right] if known and expr.right in known
                 else literal_constant(expr.right, known))
        if left is None or right is None:
            return None
        if left.is_float or right.is_float or expr.op == "div":
            return LiteralConstant(True, None)
        return LiteralConstant(False, fold_int_constant(expr.op, left.value, right.value))
    return None


# Past this many bits a constant is left to run time rather than folded:
# a chain of powers or shifts would otherwise exhaust memory at compile time.
_FOLD_MAX_BITS = 4096


def int_constant_too_wide(op: str, a: int | None, b: int | None) -> bool:
    """Whether `a op b` is left unfolded for its width alone: a known,
    valid operation whose value is past `_FOLD_MAX_BITS` (so an `int`)."""
    if a is None or b is None:
        return False
    if a.bit_length() > _FOLD_MAX_BITS or b.bit_length() > _FOLD_MAX_BITS:
        return True
    if op == "**" and b >= 0:
        return a.bit_length() * b > _FOLD_MAX_BITS
    if op == "<<" and b >= 0:
        return a.bit_length() + b > _FOLD_MAX_BITS
    return op == "*" and a.bit_length() + b.bit_length() > _FOLD_MAX_BITS


def fold_int_constant(op: str, a: int | None, b: int | None) -> int | None:
    """An integer constant `a op b` folded, None where it is not (unknown
    operands, a zero divisor, a negative power or shift, or a value wider
    than `_FOLD_MAX_BITS`). The one folder of the prescan and sema."""
    if a is None or b is None:
        return None
    if a.bit_length() > _FOLD_MAX_BITS or b.bit_length() > _FOLD_MAX_BITS:
        return None
    if op in ("//", "%") and b == 0:
        return None
    if op in ("**", "<<", ">>") and b < 0:
        return None
    if op == "**" and a.bit_length() * b > _FOLD_MAX_BITS:
        return None
    if op == "<<" and a.bit_length() + b > _FOLD_MAX_BITS:
        return None
    folders = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
               "//": lambda: a // b, "%": lambda: a % b, "**": lambda: a ** b,
               "<<": lambda: a << b, ">>": lambda: a >> b, "&": lambda: a & b,
               "|": lambda: a | b, "^": lambda: a ^ b}
    fold = folders.get(op)
    if fold is None:
        return None
    value = fold()
    return value if value.bit_length() <= _FOLD_MAX_BITS else None


def collect_nonlocals(stmts: list[TpyStmt], out: set[str]) -> None:
    """Every name a `nonlocal` statement in `stmts` (nested defs included)
    names."""
    for s in stmts:
        if isinstance(s, TpyNonlocal):
            out.update(s.names)
        if isinstance(s, TpyNestedDef):
            collect_nonlocals(s.func.body, out)
            continue
        for body in s.sub_bodies():
            collect_nonlocals(body, out)


_INT32_MIN, _INT32_MAX = -2**31, 2**31 - 1


@dataclass(frozen=True)
class LiteralLocals:
    """The unannotated locals of a function body whose first binding is a
    bare numeric literal (`seeded`), the pending ones among them
    (`pending`), and the literals each local is assigned (`literals`)."""
    pending: frozenset[str] = frozenset()
    # Per local, the distinct literals (integer, bool or str constants) its
    # plain stores bind; an augmented store binds an operation's value.
    literals: dict[str, tuple[LiteralValue, ...]] = field(default_factory=dict)
    seeded: frozenset[str] = frozenset()
    # Names also bound through a form a pending local may not be (a `with`
    # target, a nested `def`, a `nonlocal` store...): none of them gets a cell.
    excluded: frozenset[str] = frozenset()
    # The other locals bound more than once, by any form whose value sema
    # records into the local's cell (a plain or augmented assignment, a loop
    # head, an unpack target, a `match` capture, a walrus): one first bound
    # to a fixed-width integer value takes the join of all its bindings
    # (`b = d[0]; b += 1` is an int32).
    rebound: frozenset[str] = frozenset()
    # The locals bound exactly once, by a plain store (`x = v`, `x: T = v`),
    # that neither this body nor a nested def declares `global` / `nonlocal`
    # and whose address no call takes (`address_taken`): the value each
    # holds wherever it is bound. A comprehension's or nested def's own
    # binding of the name is another variable, which this does not describe.
    single_stores: dict[str, TpyExpr] = field(default_factory=dict)
    # The locals every binding of which is a plain store of a literal, so
    # `literals` are all the values it may hold anywhere. An augmented
    # store, a closure's `nonlocal` store, a `global` and any other binding
    # form leave it out, as does a taken address: a write through the
    # pointer is a store no binding shows.
    literal_only: frozenset[str] = frozenset()
    # The names some call takes by address (`scan_pending_num_locals`).
    address_taken: frozenset[str] = frozenset()

    def seeded_ints(self, name: str) -> tuple[int, ...] | None:
        """The integer literals a literal-seeded local is assigned, None
        for any other local or one assigned none."""
        if name not in self.seeded:
            return None
        ints = tuple(v.value for v in self.literals.get(name, ())
                     if v.tag is LiteralTag.INT)
        return ints or None

    def bound_values(self, name: str) -> tuple[LiteralValue, ...] | None:
        """Every value a `literal_only` local may hold."""
        return self.literals[name] if name in self.literal_only else None

    def without(self, names: frozenset[str]) -> 'LiteralLocals':
        """What this says of every local but `names` (a scope of its own
        binding them, where they are other variables). Every field is
        keyed by a local's name."""
        def drop(v: 'frozenset[str] | dict[str, object]') -> object:
            if isinstance(v, dict):
                return {n: x for n, x in v.items() if n not in names}
            return v - names
        return replace(self, **{f.name: drop(getattr(self, f.name))
                                for f in dc_fields(self)})


def literal_store_value(e: TpyExpr | None) -> LiteralValue | None:
    """The literal a plain store of `e` binds (`LiteralLocals.literals`)."""
    if isinstance(e, TpyCoerce):
        e = e.expr
    if isinstance(e, TpyStrLiteral):
        return LiteralValue(LiteralTag.STR, e.value)
    if isinstance(e, TpyBoolLiteral):
        return LiteralValue(LiteralTag.BOOL, e.value)
    lit = literal_constant(e)
    if lit is None or lit.is_float or lit.value is None:
        return None
    return LiteralValue(LiteralTag.INT, lit.value)


def _store_value(s: TpyStmt) -> tuple[str, TpyExpr | None] | None:
    """The name and value of a plain unannotated store into a name."""
    if isinstance(s, TpyVarDecl) and s.type is None:
        return s.name, s.init
    return None


def scan_first_bindings(stmts: list[TpyStmt], params: Iterable[str] = (),
                        decide: Callable[[TpyExpr], bool | None] | None
                        = None,
                        ) -> dict[str, tuple[TpyStmt, ...]]:
    """Per local of a function body, the statements that are together its
    first binding: the first one in source order, except that the sibling
    arms of one `if` / `elif` / `else` or `match`, and the `except`
    handlers and `else` of one `try`, each binding a name the statement
    did not see bound, are together its first binding. A `try` body binds
    before its handlers; a loop, `with` or `finally` body is read in source
    order; a nested def's body is its own scope. Parameters are bound on
    entry, so they have none. `decide(test)` is the value an `if` test
    always has (None when it varies): the arm it rules out binds nothing."""

    def live(test: TpyExpr) -> tuple[bool, bool]:
        taken = decide(test) if decide is not None else None
        return taken is not False, taken is not True

    def walk(body: list[TpyStmt], bound: set[str]) -> dict[str, list[TpyStmt]]:
        # The first bindings `body` makes of names not in `bound`, which it
        # extends with them.
        out: dict[str, list[TpyStmt]] = {}

        def note(name: str, s: TpyStmt) -> None:
            if name not in bound:
                bound.add(name)
                out[name] = [s]

        def sequential(sub: list[TpyStmt]) -> None:
            out.update(walk(sub, bound))

        def arms(bodies: list[list[TpyStmt]]) -> None:
            # Each arm starts from what the statement saw bound; the names
            # an arm binds are taken back out rather than copying the set
            # per arm, which would be quadratic in a long body.
            joined: dict[str, list[TpyStmt]] = {}
            for arm in bodies:
                sub = walk(arm, bound)
                bound.difference_update(sub)
                for name, sites in sub.items():
                    joined.setdefault(name, []).extend(sites)
            bound.update(joined)
            out.update(joined)

        for s in body:
            if not isinstance(s, TpyDelVar):
                for name in sorted(written_names(s)):
                    note(name, s)
            if isinstance(s, TpyNestedDef):
                continue
            if isinstance(s, TpyIf):
                then_live, else_live = live(s.condition)
                arms([b for b, ok in ((s.then_body, then_live),
                                      (s.else_body, else_live)) if ok])
            elif isinstance(s, TpyMatch):
                arms([case.body for case in s.cases
                      if case.guard is None or live(case.guard)[0]])
            elif isinstance(s, TpyTry):
                sequential(s.try_body)
                arms([h.body for h in s.handlers] + [s.else_body])
                sequential(s.finally_body)
            else:
                for sub in s.sub_bodies():
                    sequential(sub)
        return out

    found = walk(stmts, set(params))
    return {name: tuple(sites) for name, sites in found.items()}


def scan_pending_num_locals(
    stmts: list[TpyStmt], params: Iterable[str],
    first: dict[str, tuple[TpyStmt, ...]],
    takes_address: Callable[[TpyCall | TpyMethodCall, int | str], bool]
    = lambda call, at: True,
) -> LiteralLocals:
    """The unannotated locals of a function body whose first binding
    (`first`, from `scan_first_bindings`) is a bare integer or float literal and some
    other statement assigns a value that is not one (or an integer literal
    no 32-bit default int holds). Their type is their literal family's
    default widened by what is stored in them, decided once the whole body
    has been analyzed. A local whose first binding is a value has that
    value's type instead, whatever is stored later. An augmented assignment
    stores the value of an operation, which is no literal whatever its
    operand: with a literal operand the value has the local's type, so it
    is no store that widens -- unless the literal is an integer no 32-bit
    default holds, which makes the value an `int`. A local every store of
    which is a literal the default holds is plainly the default type and is
    left out, as is a name also bound through a form whose value no cell
    records (a `with` / `except` target, a nested `def`, `nonlocal` /
    `global`), and a parameter. A loop head, an unpack target, a `match`
    capture and a walrus are stores like an assignment, the walrus of its
    own value and the others of a value that is no literal. The same count
    gives the locals one store binds (`LiteralLocals.single_stores`).
    A name passed as an argument a call takes by address (`takes_address`
    of the call and where the argument is written: its callee takes a
    value at the `Ptr` parameter the argument binds; by default every
    argument, as nothing here resolves a callee) is `address_taken`."""
    widening: set[str] = set()
    excluded: set[str] = set(params)
    # Every binding of each name, by any form, each walrus on its own.
    bindings: Counter[str] = Counter()
    # Bound through a form whose value no cell records (a `with` / `except`
    # target, a nested `def`), annotated, or not the function's own local
    # (`global`, `nonlocal`, a parameter): no join decides its type.
    opaque: set[str] = set(params)
    # The value of each plain store into a name, and the names that no
    # single store describes (`LiteralLocals.single_stores`).
    stored: dict[str, TpyExpr] = {}
    unstable: set[str] = set(params)
    address_taken: set[str] = set()
    # The literal each binding stores, and the names some binding of which
    # is no literal store (`LiteralLocals.literal_only`).
    bound_literals: dict[str, list[LiteralValue]] = {}
    unliteral: set[str] = set()

    def bind(name: str, value: TpyExpr | None) -> None:
        v = literal_store_value(value)
        if v is not None:
            bound_literals.setdefault(name, []).append(v)
        else:
            unliteral.add(name)

    def note_args(e: TpyExpr) -> bool:
        if isinstance(e, (TpyCall, TpyMethodCall)):
            for at, a in [*enumerate(e.args), *e.kwargs.items()]:
                a = peel_coerce(a)
                if isinstance(a, TpyName) and takes_address(e, at):
                    address_taken.add(a.name)
        return True

    def on_expr(e: TpyExpr) -> None:
        walk_expr_tree(e, note_args)

    def store(name: str, value: TpyExpr | None) -> None:
        lit = literal_constant(value)
        if lit is None:
            widening.add(name)
            return
        # An integer constant no 32-bit default holds (or one not folded
        # here) makes an `int`, stored as such or as an operation's operand.
        wide = (not lit.is_float
                and (lit.value is None
                     or not _INT32_MIN <= lit.value <= _INT32_MAX))
        if wide:
            widening.add(name)

    def on_stmt(s: TpyStmt) -> None:
        if isinstance(s, TpyMatch):
            # Each arm's capture is a binding of its own.
            for case in s.cases:
                bindings.update({c.name for c in
                                 iter_capture_bindings(case.pattern)})
        elif not isinstance(s, TpyDelVar):
            bindings.update(written_names(s, walrus=False))
        for ne in walrus_bindings(s):
            bindings[ne.target] += 1
            store(ne.target, ne.value)
            bind(ne.target, ne.value)
        plain = _store_value(s) if not isinstance(s, TpyVarDecl) else (
            s.name, s.init)
        if plain is not None and plain[1] is not None:
            stored[plain[0]] = plain[1]
        if isinstance(s, TpyNestedDef):
            # A closure's `nonlocal` store rebinds this body's local.
            collect_nonlocals(s.func.body, unstable)
            collect_nonlocals(s.func.body, unliteral)
            _walk_nested_def_exprs(s.func.body, on_expr)
        if isinstance(s, TpyVarDecl):
            if s.type is not None:
                excluded.add(s.name)
                opaque.add(s.name)
            elif s.init is not None:
                store(s.name, s.init)
                bind(s.name, s.init)
        elif (isinstance(s, TpyAugAssign) and isinstance(s.target, TpyName)):
            store(s.target.name, s.value)
            unliteral.add(s.target.name)
        elif isinstance(s, (TpyGlobal, TpyNonlocal)):
            excluded.update(s.names)
            opaque.update(s.names)
            unstable.update(s.names)
        elif isinstance(s, (TpyForEach, TpyTupleUnpack, TpyMatch)):
            # A loop head, an unpack target or a capture records its value
            # into the local's cell as a store does; none is a literal one.
            widening.update(written_names(s, walrus=False))
        elif not isinstance(s, TpyDelVar):
            excluded.update(written_names(s, walrus=False))
            opaque.update(written_names(s, walrus=False))

    walk_body_stmts(stmts, on_expr, on_stmt)
    # Seeded: some statement of the first binding stores a literal.
    seeded = {name for name, sites in first.items()
              if any((sv := _store_value(s)) is not None
                     and literal_constant(sv[1]) is not None for s in sites)}
    seeded -= excluded
    pending = seeded & widening
    rebound = {n for n, count in bindings.items() if count > 1}
    return LiteralLocals(
        frozenset(pending),
        {n: tuple(dict.fromkeys(vs)) for n, vs in bound_literals.items()},
        frozenset(seeded),
        frozenset(excluded),
        frozenset(rebound - pending - opaque),
        {n: v for n, v in stored.items()
         if bindings[n] == 1 and n not in unstable
         and n not in address_taken},
        frozenset(n for n, vs in bound_literals.items()
                  if n not in unliteral and n not in opaque
                  and n not in excluded and n not in address_taken
                  and len(vs) == bindings[n]),
        frozenset(address_taken))


def _walk_nested_def_exprs(stmts: list[TpyStmt],
                           on_expr: Callable[[TpyExpr], None]) -> None:
    """`on_expr` over every expression of a nested def's body, its own
    nested defs included."""
    def on_stmt(s: TpyStmt) -> None:
        if isinstance(s, TpyNestedDef):
            _walk_nested_def_exprs(s.func.body, on_expr)
    walk_body_stmts(stmts, on_expr, on_stmt)


def scan_reassigned_vars(stmts: list[TpyStmt],
                         pre_declared: set[str] | None = None, *,
                         pending_nums: bool = False,
                         takes_address: Callable[
                             [TpyCall | TpyMethodCall, int | str], bool]
                         = lambda call, at: True,
                         decide: Callable[[TpyExpr], bool | None] | None
                         = None) -> ScanResult:
    """Pre-scan a function body to find variables that are reassigned after first declaration.

    Args:
        stmts: The statements to scan.
        pre_declared: Names already in scope (e.g. function parameters).
            Assignment to these names counts as reassignment.

    Returns a ScanResult with:
    - reassigned: variables with a second TpyVarDecl after first declaration
    - rvalue_reassigned: subset of reassigned with at least one rvalue reassignment
    - lvalue_reassigned: subset of reassigned with at least one lvalue reassignment
    - aug_assigned: variables targeted by augmented assignment (+=, -=, etc.)
    - first_bindings, literal_locals: with `pending_nums`,
      `scan_first_bindings` and `scan_pending_num_locals`
    """
    declared: set[str] = set(pre_declared) if pre_declared else set()
    result = ScanResult()
    if pending_nums:
        params = pre_declared or ()
        result.first_bindings = scan_first_bindings(stmts, params, decide)
        result.literal_locals = scan_pending_num_locals(
            stmts, params, result.first_bindings, takes_address)
    _scan_stmts(stmts, declared, result, frozenset(declared))
    # Reassigned vars become T* pointers, not T& refs -- remove from alias map
    for name in result.reassigned:
        result.alias_sources.pop(name, None)
        result.chain_alias_sources.pop(name, None)
    return result


def _note_binding_alias(result: ScanResult, name: str, value: TpyExpr, *,
                        element: bool) -> None:
    """Record the first binding of `name` to `value` (`element`: to an
    element of it) in the alias maps: a plain name bound whole is a name
    alias; a path off a name -- an element of a value one more subscript
    step -- roots a chain alias."""
    if not element and isinstance(value, TpyName):
        if value.name != name:
            result.alias_sources[name] = value.name
        return
    # A call result is the borrow tracker's, not this alias map's; a
    # `@property` hop names storage its receiver owns, whether that hop
    # outlives it being each reader's question.
    root = path_root(value, MEMBER_PATH)
    if root is not None and root != name:
        result.chain_alias_sources[name] = root


def liveness_alias_sources(result: ScanResult) -> dict[str, str]:
    """Alias map for last-use liveness: name-to-name aliases plus
    field/subscript-chain root aliases (both reference the source's storage,
    so both must suppress auto-move of the source while live).
    """
    if not result.chain_alias_sources:
        return result.alias_sources
    return {**result.chain_alias_sources, **result.alias_sources}


def expr_to_narrowing_key(expr: TpyExpr) -> str | None:
    """Convert an expression to a narrowing key string.

    Returns a simple name for TpyName, or a dotted path for multi-level
    TpyFieldAccess (e.g. "obj.field", "obj.inner.field").
    Returns None for unsupported expressions.

    A `@property` read is deliberately NOT one: it is a getter CALL, and a
    call's result is not narrowable storage. Nothing kills the fact when the
    getter's backing changes (a global reassigned between the guard and the
    read keeps the key "proven"), and the reads under a narrow would still
    need the storage-form lift the positions do not carry. The spelled
    method twin is not narrowed either; see TODO.md for what narrowing a
    pure zero-arg getter would need.
    """
    if isinstance(expr, TpyName):
        return expr.name
    if isinstance(expr, TpyNamedExpr):
        return expr.target
    if isinstance(expr, TpyFieldAccess):
        obj_key = expr_to_narrowing_key(expr.obj)
        if obj_key is not None:
            return f"{obj_key}.{expr.field}"
    return None


def isinstance_narrowing_key(subject: TpyExpr) -> str | None:
    """The name an `isinstance` check narrows: its subject's when the
    subject is a bare name or a walrus target, else None. A field path is
    not one: the branch reads of `o.u` would need the extraction a name gets
    (BUGS.md#isinstance-field-path-narrowing)."""
    if isinstance(subject, TpyName):
        return subject.name
    if isinstance(subject, TpyNamedExpr):
        return subject.target
    return None


def storage_spelling(expr: TpyExpr) -> str | None:
    """How a diagnostic names a storage operand back to the user -- a name,
    a field path, or an accessor read spelled `h.i` and not as its getter
    call; None for anything else, whose source text the tree does not keep."""
    key = expr_to_narrowing_key(expr)
    if key is not None:
        return key
    if is_property_getter_read(expr):
        obj_key = expr_to_narrowing_key(expr.obj)
        if obj_key is not None:
            return f"{obj_key}.{expr.method}"
    return None


def int_literal_spelling(e: TpyExpr) -> str | None:
    """The source spelling of an int literal (`1`, `-1`) under any
    coercions; None for anything else, a folded `2 + 3` included."""
    e = peel_coerce(e)
    if isinstance(e, TpyIntLiteral):
        return str(e.value)
    if isinstance(e, TpyUnaryOp) and e.op == "-":
        operand = peel_coerce(e.operand)
        if isinstance(operand, TpyIntLiteral):
            return f"-{operand.value}"
    return None


def match_is_none(expr: TpyExpr) -> tuple[str, bool] | None:
    """Match `v is None`, `v is not None`, `None is v`, `None is not v`.

    Also matches dotted field access at any depth: `obj.field is None`,
    `obj.a.b is None`, etc.
    Returns (key, is_not_none) or None if the pattern doesn't match.
    The key is a simple name or a dotted path ("obj.field", "obj.a.b").
    """
    if not isinstance(expr, TpyBinOp) or expr.op not in ("is", "is not"):
        return None
    key: str | None = None
    if isinstance(expr.right, TpyNoneLiteral):
        key = expr_to_narrowing_key(expr.left)
    elif isinstance(expr.left, TpyNoneLiteral):
        key = expr_to_narrowing_key(expr.right)
    if key is None:
        return None
    return key, expr.op == "is not"


def is_scan_rvalue(expr: TpyExpr | None) -> bool:
    """Conservative rvalue check for pre-scan (no type registry needed)."""
    if expr is None:
        return False
    if isinstance(expr, TpyCoerce):
        # The rule is on the node, so the untyped scan reads the same fact the
        # typed twin does: a fresh-value rule renders a prvalue whatever the
        # source was, every other rule passes its inner through.
        if expr.coercion.builds_fresh_value:
            return True
        return is_scan_rvalue(expr.expr)
    if isinstance(expr, (TpyName, TpySubscript)):
        return False
    if isinstance(expr, TpyFieldAccess):
        return is_scan_rvalue(expr.obj)
    if isinstance(expr, TpyNamedExpr):
        # A rebinding walrus is a read of its name; a declaring one, its
        # value.
        return (as_name_read(expr) is expr
                and is_scan_rvalue(expr.value))
    # These are the shapes the typed twin `value_category.is_rvalue_source`
    # admits too (the container/generator-shaped rvalues, comprehensions
    # included), so a comp-rebound name lands in `rvalue_reassigned` on both
    # sides. The twin then NARROWS a call/subscript/dunder result to an
    # lvalue when the callee returns `T&` -- a resolved-signature fact this
    # scan cannot see, so it answers True for the whole shape.
    return isinstance(expr, (TpyCall, TpyBinOp, TpyChainedCompare, TpyUnaryOp, TpyMethodCall,
                             TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral,
                             TpyBoolLiteral, TpyNoneLiteral,
                             TpyTupleLiteral, TpyFString,
                             TpyIfExpr) + CONTAINER_LITERAL_NODES)


def _note_rebind(result: ScanResult, name: str,
                 value: TpyExpr | None) -> None:
    """Record a rebind `name = value` of a declared name."""
    result.reassigned.add(name)
    if is_scan_rvalue(value):
        result.rvalue_reassigned.add(name)
    else:
        result.lvalue_reassigned.add(name)


def _scan_walrus_in_expr(expr: TpyExpr | None, declared: set[str],
                         result: ScanResult) -> None:
    """Walk an expression tree to find walrus operator bindings.

    Uses generic dataclass field introspection so new expression types
    are handled automatically without manual enumeration.
    """
    if expr is None:
        return
    if isinstance(expr, TpyNamedExpr):
        if expr.target in declared:
            # A rebinding walrus is its binding statement `target = value`.
            _note_rebind(result, expr.target, expr.value)
        else:
            _declare(expr.target, expr.loc, declared, result)
    if isinstance(expr, TpyLambda):
        # Lambda-scoped, like a comprehension var: it never displaces a body
        # binding, but a synthesized name must still avoid it (`bound_names`).
        for pname in expr.param_names:
            result.scoped_bind_loc.setdefault(pname, expr.loc)
    for f in dc_fields(expr):
        val = getattr(expr, f.name)
        if isinstance(val, TpyExpr):
            _scan_walrus_in_expr(val, declared, result)
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, TpyExpr):
                    _scan_walrus_in_expr(item, declared, result)
                elif isinstance(item, TpyComprehensionGenerator):
                    # Comprehension-scoped, so not a body declaration -- but
                    # still a name a synthesized one must avoid (`bound_names`).
                    for name in item.targets:
                        result.scoped_bind_loc.setdefault(name, expr.loc)
                    _scan_walrus_in_expr(item.iterable, declared, result)
                    for cond in item.conditions:
                        _scan_walrus_in_expr(cond, declared, result)
                elif isinstance(item, TpyFStringValue):
                    _scan_walrus_in_expr(item.expr, declared, result)
        elif isinstance(val, dict):
            for v in val.values():
                if isinstance(v, TpyExpr):
                    _scan_walrus_in_expr(v, declared, result)


def _scan_walrus_in_stmt(stmt: TpyStmt, declared: set[str],
                          result: ScanResult) -> None:
    """Scan expressions within a statement for walrus bindings."""
    for expr in stmt.exprs():
        _scan_walrus_in_expr(expr, declared, result)


def _scan_nonlocal_writes(func: TpyFunction, params: frozenset[str],
                          result: ScanResult) -> None:
    """Record the writes nested def `func` makes to the enclosing body's
    parameters through `nonlocal`, as the enclosing body's own writes: the
    parameter's storage is the caller's, so a write needs storage of the
    body's own. A local the closure rebinds is written in place, through
    the reference the closure captures."""
    nonlocals: set[str] = set()
    collect_nonlocals(func.body, nonlocals)
    outer = nonlocals & params
    if not outer:
        return
    inner = ScanResult()
    _scan_stmts(func.body, set(outer), inner)
    result.reassigned |= inner.reassigned & outer
    result.rvalue_reassigned |= inner.rvalue_reassigned & outer
    result.lvalue_reassigned |= inner.lvalue_reassigned & outer
    result.aug_assigned |= inner.aug_assigned & outer


def _scan_stmts(stmts: list[TpyStmt], declared: set[str],
                result: ScanResult,
                params: frozenset[str] = frozenset()) -> None:
    for stmt in stmts:
        # Scan for walrus bindings inside expressions before normal stmt scanning
        _scan_walrus_in_stmt(stmt, declared, result)
        if isinstance(stmt, TpyVarDecl):
            if stmt.name in declared:
                _note_rebind(result, stmt.name, stmt.init)
            else:
                _declare(stmt.name, stmt.loc, declared, result)
                if stmt.init is not None:
                    _note_binding_alias(result, stmt.name, stmt.init,
                                        element=False)
        elif isinstance(stmt, TpyTupleUnpack):
            for name in stmt.targets:
                if name is None:
                    continue
                if name in declared:
                    result.reassigned.add(name)
                    # std::get<i>(tmp) is always an rvalue
                    result.rvalue_reassigned.add(name)
                else:
                    _declare(name, stmt.loc, declared, result)
                    if not stmt.is_loop_head:
                        # A target refers to its element of the value, as
                        # `a = t[0]` does.
                        _note_binding_alias(result, name, stmt.value,
                                            element=True)
        elif isinstance(stmt, TpyAugAssign):
            if isinstance(stmt.target, TpyName) and stmt.target.name in declared:
                result.aug_assigned.add(stmt.target.name)
        elif isinstance(stmt, TpyNestedDef):
            name = stmt.func.name
            if name in declared:
                result.reassigned.add(name)
                result.rvalue_reassigned.add(name)
            else:
                _declare(name, stmt.loc, declared, result)
            # The body is a scope of its own, save the names it declares
            # `nonlocal`. (A generator expression's walrus, which writes the
            # enclosing variable too, is scanned with its statement.)
            _scan_nonlocal_writes(stmt.func, params, result)
        # Recurse into sub-bodies (if/while/for/with)
        if isinstance(stmt, TpyForEach):
            # A for-loop over an existing local REBINDS it (CPython: the
            # var holds the last element after the loop); a fresh var is a
            # declaration. Mirrors the with-as handling below.
            if stmt.var in declared:
                result.reassigned.add(stmt.var)
                result.rvalue_reassigned.add(stmt.var)
            else:
                _declare(stmt.var, stmt.loc, declared, result)
        if isinstance(stmt, TpyWith):
            for item in stmt.items:
                if item.target is not None:
                    if item.target in declared:
                        result.reassigned.add(item.target)
                        result.rvalue_reassigned.add(item.target)
                    else:
                        _declare(item.target, stmt.loc, declared, result)
        if isinstance(stmt, TpyTry):
            # Handler-scoped, like a comprehension var.
            for handler in stmt.handlers:
                if handler.binding is not None:
                    result.scoped_bind_loc.setdefault(handler.binding, handler.loc)
        if isinstance(stmt, TpyMatch):
            # Arm-scoped, like a handler binding: the capture is a real local
            # for the arm body only -- unless the name is already a local,
            # which the capture then rebinds, as a for-loop target does.
            for case in stmt.cases:
                for cap in iter_capture_bindings(case.pattern):
                    if cap.name in declared:
                        result.reassigned.add(cap.name)
                        result.rvalue_reassigned.add(cap.name)
                    else:
                        result.scoped_bind_loc.setdefault(cap.name, case.loc)
        for body in stmt.sub_bodies():
            _scan_stmts(body, declared, result, params)


def object_leaves(e: TpyExpr | None) -> list[tuple[str, TpyExpr]]:
    """The storage keys whose object `e` may evaluate to, each with the node
    that spells it: a name or a pure field chain, through ternary and
    `and` / `or` arms, a walrus, a coercion and tuple-literal elements.
    A call, a subscript or a list literal yields no such key; a property
    hop is keyed as the field it is spelled as."""
    out: list[tuple[str, TpyExpr]] = []
    stack = [e] if e is not None else []
    while stack:
        node = stack.pop()
        if isinstance(node, TpyName):
            out.append((node.name, node))
        elif isinstance(node, TpyFieldAccess):
            key = expr_to_narrowing_key(node)
            if key is not None:
                out.append((key, node))
        elif isinstance(node, TpyCoerce):
            stack.append(node.expr)
        elif isinstance(node, TpyNamedExpr):
            out.append((node.target, node))
            stack.append(node.value)
        elif isinstance(node, TpyIfExpr):
            stack.extend((node.then_expr, node.else_expr))
        elif isinstance(node, TpyBinOp) and node.op in ("&&", "||"):
            stack.extend((node.left, node.right))
        elif isinstance(node, TpyTupleLiteral):
            stack.extend(node.elements)
    return out


def _object_leaf_keys(e: TpyExpr | None, out: set[str]) -> None:
    out.update(k for k, _ in object_leaves(e))


def _subject_captures(pattern: TpyPattern) -> list[str]:
    """The names a `match` arm binds to the WHOLE subject (`case x`,
    `case P() as x`, either side of an or-pattern)."""
    if isinstance(pattern, (TpyCapturePattern, TpyAsPattern)):
        return [pattern.name]
    if isinstance(pattern, TpyOrPattern):
        return [n for alt in pattern.patterns for n in _subject_captures(alt)]
    return []


def fact_key_root(key: str) -> str:
    """The variable a flow-fact or place key is about: the root of a field
    path."""
    return key.split(".", 1)[0]


# The three guards bound the closure's work on layouts the type system
# should already exclude; a place one refuses leaves its name overflowed
# for the place's root, which then answers "may alias" for that root.

# Fields in a held place: only an inline-recursive layout (which the type
# checker rejects) or a binding chain this long builds a deeper one.
_KEY_DEPTH = 8

# Field-path places one name holds under one root: only a ternary descent
# over a wide inline layout multiplies places like this.
_HOLD_BUDGET = 16

# Field-path places one name holds over all its roots: the per-root budget
# does not bound a fan-out (one name copied from many roots, then projected
# by many names).
_NAME_BUDGET = 64


def _comparable(a: str, b: str) -> bool:
    """Whether key `a` equals key `b` or one is a dotted prefix of the
    other: the one overlap test of two storage keys."""
    if len(a) > len(b):
        a, b = b, a
    return b == a or b.startswith(a + ".")


def _beneath(a: str, b: str) -> bool:
    return a.startswith(b + ".")


def _at_or_beneath(a: str, b: str) -> bool:
    return a == b or a.startswith(b + ".")


def _split(key: str) -> tuple[str, str]:
    """`key`'s root and its field tail (`.f.g`, or empty)."""
    root, dot, rest = key.partition(".")
    return root, dot + rest


def _path_prefixes(path: str, itself: bool) -> list[str]:
    """The field-path prefixes of `path` (a root and at least one field),
    `path` itself first when `itself`."""
    out = [path] if itself else []
    first = path.find(".")
    i = path.rfind(".")
    while i > first:
        out.append(path[:i])
        i = path.rfind(".", 0, i)
    return out


def _scc_order(names: Iterable[str],
               edges: dict[str, list[str]]) -> list[list[str]]:
    """Strongly connected components of `edges` (n -> the names n holds),
    every component after the components it reaches."""
    # Successors in reverse: the visit order the components' order was pinned with.
    return strongly_connected_components(names, lambda n: reversed(edges.get(n, ())))


@dataclass(frozen=True, eq=False)
class SetterStore:
    """A field store, which calls a property setter where the receiver's
    class has one: sema's question (`NarrowingTracker.may_run_setter`).
    `closure`: the nested def one of whose own names roots the receiver,
    None when the scanned body's names do."""
    target: TpyFieldAccess
    closure: 'TpyNestedDef | None' = None


def _setter_store(stmt: TpyStmt, closure: 'TpyNestedDef | None' = None,
                  own: 'set[str] | frozenset[str]' = frozenset()
                  ) -> 'tuple[SetterStore, set[str]] | None':
    """`stmt` as the setter call it may be, with the keys of the objects
    that call is handed (its receiver and its value); None when it stores no
    field. `own`: the names of `closure`'s own, when it is in its body."""
    if not (isinstance(stmt, (TpyAssign, TpyAugAssign))
            and isinstance(stmt.target, TpyFieldAccess)):
        return None
    keys: set[str] = set()
    _object_leaf_keys(stmt.target.obj, keys)
    _object_leaf_keys(stmt.value, keys)
    shadowed = path_root(stmt.target.obj, MEMBER_PATH) in own
    return SetterStore(stmt.target, closure if shadowed else None), keys


# How a body may write an object in place: None for a store, a method name
# for a call on it, "<arg>" for a call argument, or a store that may hand it
# to a setter.
WriteKind = str | SetterStore | None


@dataclass
class InPlaceWrites:
    """Which objects a body may write in place, and which storage each name
    may hold, by syntax alone and independent of statement order.

    `writes` maps each operand key (a name or a field chain, through
    `object_leaves`) to how a write reaches it (`WriteKind`). A name holds the
    exact places (a root name and a field path) whose object any binding
    of it may give it: after `b = a; t = b.inner`, `t` holds `b.inner` and
    `a.inner`. Kills are `affected_facts`; the view rule is
    `writes_through`."""
    writes: dict[str, set[WriteKind]] = field(default_factory=dict)
    # Binding-graph components plus edges and composed places over the
    # closure: the work it did, which follows the size of the result.
    close_steps: int = 0
    # Queries plus the places they looked up, over the relation's lifetime.
    query_steps: int = 0
    _names: list[str] = field(default_factory=list)
    _ids: dict[str, int] = field(default_factory=dict)
    # name -> mask of the names it may hold, itself included
    _bare: dict[str, int] = field(default_factory=dict)
    # name -> the field-path places it may hold
    _paths: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # name -> mask of the roots a guard refused one of its places under: it
    # may hold anything beneath them
    _overflow: dict[str, int] = field(default_factory=dict)
    # name -> (`_bare`, that mask plus the roots of its paths and overflow,
    # its overflow, its paths by root): what a query reads
    _shapes: dict[str, tuple[int, int, int, dict[str, frozenset[str]]]] = (
        field(default_factory=dict))
    _share_cache: dict[str, frozenset[WriteKind]] = field(
        default_factory=dict)

    def __deepcopy__(self, memo: dict) -> 'InPlaceWrites':
        # Shared, not copied: past construction only the memo caches, the
        # interning of names first seen by a query and the step counter
        # change, and none of them changes an answer.
        return self

    @classmethod
    def from_bindings(cls, writes: dict[str, set[WriteKind]],
                      bound: dict[str, set[str]]) -> 'InPlaceWrites':
        """Close `bound` (target name -> leaf keys of the values bound to
        it) into the may-hold relation."""
        rel = cls(writes=writes)
        rel._close(bound)
        return rel

    def _bit(self, name: str) -> int:
        i = self._ids.get(name)
        if i is None:
            i = len(self._names)
            self._names.append(name)
            self._ids[name] = i
        return 1 << i

    def _has(self, mask: int, name: str) -> bool:
        i = self._ids.get(name)
        return i is not None and bool(mask >> i & 1)

    def _iter_mask_names(self, mask: int) -> Iterable[str]:
        names = self._names
        while mask:
            low = mask & -mask
            yield names[low.bit_length() - 1]
            mask ^= low

    def _close(self, bound: dict[str, set[str]]) -> None:
        """Compute every name's holdings one strongly connected component
        of the binding graph at a time, each after the components it reads.

        A projection whose root binds its target back (`node = node.next`)
        would spell unbounded paths, so it is dropped first: a walk holds
        its start only (BUGS.md#pointer-structure-aliases-unmodelled)."""
        names: set[str] = set(bound)
        reads: dict[str, list[str]] = {}
        for n, ks in bound.items():
            rs = sorted({fact_key_root(k) for k in ks})
            reads[n] = rs
            names.update(rs)
        order = sorted(names)
        cycle: dict[str, int] = {}
        for i, comp in enumerate(_scc_order(order, reads)):
            for x in comp:
                cycle[x] = i
        kept: dict[str, list[str]] = {}
        for n, ks in bound.items():
            kept[n] = sorted(k for k in ks
                             if "." not in k
                             or cycle[fact_key_root(k)] != cycle[n])
        edges = {n: sorted({fact_key_root(k) for k in ks})
                 for n, ks in kept.items()}
        steps = 0
        for comp in _scc_order(order, edges):
            steps += 1
            members = set(comp)
            mask = 0
            for x in comp:
                mask |= self._bit(x)
            paths: dict[str, None] = {}
            per_root: Counter[str] = Counter()
            overflow = 0

            def admit(place: str) -> bool:
                """Add `place` unless a budget refuses it; False once the
                name budget is spent."""
                nonlocal overflow
                if len(paths) >= _NAME_BUDGET:
                    return False
                root = fact_key_root(place)
                if place in paths:
                    return True
                if per_root[root] < _HOLD_BUDGET:
                    paths[place] = None
                    per_root[root] += 1
                else:
                    overflow |= self._bit(root)
                return True

            for x in comp:
                for k in kept.get(x, ()):
                    steps += 1
                    root, _, suffix = k.partition(".")
                    if root in members:
                        continue
                    # Every component this one reads is closed already.
                    held = self._bare[root]
                    overflow |= self._overflow[root]
                    if not suffix:
                        mask |= held
                        for p in self._paths[root]:
                            steps += 1
                            if not admit(p):
                                overflow |= self._shape(root)[1]
                                break
                        continue
                    if suffix.count(".") >= _KEY_DEPTH:
                        overflow |= self._shape(root)[1]
                        continue
                    for q in chain(self._iter_mask_names(held),
                                   self._paths[root]):
                        steps += 1
                        place = q + "." + suffix
                        if place.count(".") > _KEY_DEPTH:
                            overflow |= self._bit(fact_key_root(q))
                        elif not admit(place):
                            overflow |= self._shape(root)[1]
                            break
            frozen = tuple(paths)
            for x in comp:
                self._bare[x] = mask
                self._paths[x] = frozen
                self._overflow[x] = overflow
        self.close_steps = steps

    def _shape(self, name: str
               ) -> tuple[int, int, int, dict[str, frozenset[str]]]:
        hit = self._shapes.get(name)
        if hit is None:
            bare = self._bare.get(name) or self._bit(name)
            overflow = self._overflow.get(name, 0)
            by_root: dict[str, list[str]] = {}
            for p in self._paths.get(name, ()):
                by_root.setdefault(fact_key_root(p), []).append(p)
            roots = bare | overflow
            for r in by_root:
                roots |= self._bit(r)
            hit = (bare, roots, overflow,
                   {r: frozenset(ps) for r, ps in by_root.items()})
            self._shapes[name] = hit
        return hit

    def holds(self, key: str) -> frozenset[str]:
        """The exact places whose object `key` (a name or a field path) may
        hold, `key` itself among them; past a guard there are more (see
        `overflowed`)."""
        root, tail = _split(key)
        bare, _, _, by_root = self._shape(root)
        return frozenset(q + tail for q in chain(
            self._iter_mask_names(bare),
            (p for ps in by_root.values() for p in ps)))

    def overflowed(self, name: str) -> frozenset[str]:
        """The roots under which a guard refused a place `name` may hold."""
        return frozenset(self._iter_mask_names(self._shape(name)[2]))

    def _meets(self, a_root: str, a_tail: str, b_root: str, b_tail: str,
               test: Callable[[str, str], bool]) -> bool:
        """Whether some place of the object `a_root + a_tail` and some
        place of the object `b_root + b_tail` pass `test`: a place of a
        name extended by the tail."""
        a_bare, a_roots, a_over, a_paths = self._shape(a_root)
        b_bare, b_roots, b_over, b_paths = self._shape(b_root)
        self.query_steps += 1
        if not a_roots & b_roots:
            return False
        # An overflowed root stands for every place beneath it.
        if a_over & b_roots or b_over & a_roots:
            return True
        # A bare name both hold: the two places share that name.
        if a_bare & b_bare and test(a_tail, b_tail):
            return True
        if not a_paths and not b_paths:
            return False
        for root, ps in b_paths.items():
            if self._has(a_bare, root):
                self.query_steps += len(ps)
                for p in ps:
                    if test(root + a_tail, p + b_tail):
                        return True
        for root, ps in a_paths.items():
            if self._has(b_bare, root):
                self.query_steps += len(ps)
                for p in ps:
                    if test(p + a_tail, root + b_tail):
                        return True
            qs = b_paths.get(root)
            if qs:
                # Every test holds only between a key and one of its dotted
                # prefixes, and two places neither of which is a prefix of
                # the other stay so under any tails: only the prefixes of
                # each place need looking up on the other side.
                self.query_steps += len(ps) + len(qs)
                for p in ps:
                    for q in _path_prefixes(p, True):
                        if q in qs and test(p + a_tail, q + b_tail):
                            return True
                for q in qs:
                    for p in _path_prefixes(q, False):
                        if p in ps and test(p + a_tail, q + b_tail):
                            return True
        return False

    def may_share(self, a: str, b: str) -> bool:
        """Whether the objects `a` and `b` may hold meet: the same object,
        or one inside the other."""
        return self._meets(*_split(a), *_split(b), _comparable)

    def affected_facts(self, key: str, fact_keys: Iterable[str], *,
                       own: bool,
                       is_copy: Callable[[str], bool] | None = None
                       ) -> set[str]:
        """The fact keys a write at `key`
        invalidates: those with a place of their object at or beneath a
        place of `key`.

        `own=True` is a store: the binding AT `key` changes, so a fact on
        the slot under any spelling dies too. `own=False` (a receiver, a
        mutable argument) kills only facts strictly beneath. A bare-name
        fact on a name `is_copy` answers True for is about the name's own
        copy of a value, which no write elsewhere reaches."""
        k_root, k_tail = _split(key)
        test = _at_or_beneath if own else _beneath
        out: set[str] = set()
        for fk in fact_keys:
            if not own and fk == key:
                continue
            f_root, f_tail = _split(fk)
            if not f_tail and (not own or (is_copy is not None
                                           and is_copy(f_root))):
                continue
            if self._meets(f_root, f_tail, k_root, k_tail, test):
                out.add(fk)
        return out

    def writes_through(self, name: str) -> frozenset[WriteKind]:
        """How the body may write the object `name` holds: the writes of
        every operand that shares it."""
        hit = self._share_cache.get(name)
        if hit is None:
            acc: set[WriteKind] = set()
            for other, kinds in self.writes.items():
                if other == name or self.may_share(name, other):
                    acc |= kinds
            hit = frozenset(acc)
            self._share_cache[name] = hit
        return hit


@dataclass(frozen=True, eq=False)
class StmtSummary:
    """What one statement binds and declares by its parse shape alone, and
    the summaries of the statement lists under it.

    Nothing sema attaches to an expression is kept: the write views walk
    `stmt`'s CURRENT expressions when asked, because sema rewrites nodes in
    place after the build (a property read becomes a method call, a
    coercion replaces an argument, an expansion is attached)."""
    stmt: TpyStmt
    # Apart from `extra_binds`: a `for` statement's own binds are its loop
    # target, which the loop payload reports separately.
    binds: frozenset[str]
    # Bound by a handler or a match arm, not by the statement's shape that
    # `bound_names_of` reads.
    extra_binds: frozenset[str]
    # Rebound outside the enclosing function: what a def holding the
    # statement may rebind, and for a `global` the block's own rebinds.
    decl_outside: frozenset[str]
    # Aligned with `stmt.sub_bodies()`.
    subs: tuple['BlockSummary', ...]
    # A nested def's body: its own scope, so never one of `subs`.
    closure: 'BlockSummary | None'


class BlockSummary:
    """The summaries of one statement list, with the name sets the views
    ask for memoized on first ask."""
    __slots__ = ("stmts", "_fact_names", "_closure_decls")

    def __init__(self, stmts: tuple[StmtSummary, ...]) -> None:
        self.stmts = stmts
        self._fact_names: frozenset[str] | None = None
        self._closure_decls: frozenset[str] | None = None

    def matches(self, stmts: list[TpyStmt]) -> bool:
        # Sema can append to a summarized list (a trailing `return None`).
        return (len(stmts) == len(self.stmts)
                and all(a.stmt is b for a, b in zip(self.stmts, stmts)))

    def closure_decls(self) -> frozenset[str]:
        """Every `nonlocal` / `global` name declared in the block, nested
        defs' bodies included: what running a def defined here may
        rebind."""
        if self._closure_decls is None:
            out: set[str] = set()
            for ss in self.stmts:
                out |= ss.decl_outside
                if ss.closure is not None:
                    out |= ss.closure.closure_decls()
                for sub in ss.subs:
                    out |= sub.closure_decls()
            self._closure_decls = frozenset(out)
        return self._closure_decls

    def fact_names(self) -> frozenset[str]:
        """The names the block rebinds by statement shape: whole-name
        targets, handler `as` and match capture names, `global` names and
        what a def defined in it may rebind."""
        if self._fact_names is None:
            out: set[str] = set()
            for ss in self.stmts:
                out |= ss.binds | ss.extra_binds
                if isinstance(ss.stmt, TpyGlobal):
                    out |= ss.decl_outside
                if ss.closure is not None:
                    out |= ss.closure.closure_decls()
                for sub in ss.subs:
                    out |= sub.fact_names()
            self._fact_names = frozenset(out)
        return self._fact_names


def stmt_summary(stmt: TpyStmt,
                 table: 'IdentityMap | None' = None) -> StmtSummary:
    """`stmt`'s summary, its statement lists summarized through `table`."""
    closure = None
    subs: tuple[BlockSummary, ...] = ()
    if isinstance(stmt, TpyNestedDef):
        closure = block_summary(stmt.func.body, table)
    else:
        subs = tuple(block_summary(b, table) for b in stmt.sub_bodies())
    extra: set[str] = set()
    if isinstance(stmt, TpyTry):
        extra.update(h.binding for h in stmt.handlers if h.binding is not None)
    elif isinstance(stmt, TpyMatch):
        for case in stmt.cases:
            extra.update(cap.name
                         for cap in iter_capture_bindings(case.pattern))
    decl = (stmt.names if isinstance(stmt, (TpyNonlocal, TpyGlobal))
            else ())
    return StmtSummary(stmt, frozenset(bound_names_of(stmt)),
                       frozenset(extra), frozenset(decl), subs, closure)


def block_summary(stmts: list[TpyStmt],
                  table: 'IdentityMap | None' = None) -> BlockSummary:
    """`stmts`' summary: from `table` (statement list -> summary) when it
    holds a current one, else built and stored there. Each statement is
    summarized once per table, so a nested def's own pre-scan finds its body
    summarized by its parent's."""
    if table is not None:
        hit = table.get(stmts)
        if hit is not None and hit.matches(stmts):
            return hit
    out = BlockSummary(tuple(stmt_summary(s, table) for s in stmts))
    if table is not None:
        table[stmts] = out
    return out


def collect_in_place_writes(stmts: list[TpyStmt],
                            table: 'IdentityMap | None' = None
                            ) -> InPlaceWrites:
    """The pre-scan's may-hold and write relation (see `InPlaceWrites`).
    Nested defs and lambdas are walked too: a closure writes a captured
    object whenever it runs. `table` is the summary table to share."""
    return _in_place_writes(block_summary(stmts, table))


def _in_place_writes(block: BlockSummary) -> InPlaceWrites:
    writes: dict[str, set[WriteKind]] = {}
    # target name -> leaf keys of the values bound to it
    bound_from: dict[str, set[str]] = {}

    def write(operand: TpyExpr | None, kind: WriteKind) -> None:
        keys: set[str] = set()
        _object_leaf_keys(operand, keys)
        for k in keys:
            writes.setdefault(k, set()).add(kind)

    def bind(target: str | None, value: TpyExpr | None) -> None:
        if target is None or value is None:
            return
        keys: set[str] = set()
        _object_leaf_keys(value, keys)
        keys.discard(target)
        if keys:
            bound_from.setdefault(target, set()).update(keys)

    def bind_elements(targets: Iterable[str | None], iterable: TpyExpr) -> None:
        # Only a tuple literal's elements are the named objects themselves;
        # iterating a name yields its elements, never the name's object.
        if isinstance(iterable, TpyTupleLiteral):
            for t in targets:
                for el in iterable.elements:
                    bind(t, el)

    def on_expr(e: TpyExpr | None) -> None:
        stack = [e] if e is not None else []
        while stack:
            node = stack.pop()
            if isinstance(node, TpyNamedExpr):
                bind(node.target, node.value)
            if isinstance(node, TpyMethodCall):
                write(node.obj, node.method)
            if isinstance(node, (TpyCall, TpyMethodCall)):
                # The pre-scan knows no signatures, so every argument is a
                # candidate the reader weighs.
                for a in getattr(node, 'args', ()) or ():
                    write(a, "<arg>")
                for a in (getattr(node, 'kwargs', None) or {}).values():
                    write(a, "<arg>")
            if isinstance(node, TpyLambda):
                stack.append(node.body)
            for gen in getattr(node, 'generators', None) or ():
                if isinstance(gen, TpyComprehensionGenerator):
                    bind_elements(gen.unpack_vars or [gen.var], gen.iterable)
            # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
            stack.extend(node.children())

    def on_store(t: TpyExpr) -> None:
        if isinstance(t, TpyName):
            write(t, None)
        elif isinstance(t, TpySubscript):
            write(t.obj, None)

    def walk(block: BlockSummary, closure: 'TpyNestedDef | None' = None,
             own: 'set[str] | frozenset[str]' = frozenset()) -> None:
        for ss in block.stmts:
            s = ss.stmt
            setter = _setter_store(s, closure, own)
            if setter is not None:
                for k in setter[1]:
                    writes.setdefault(k, set()).add(setter[0])
            if isinstance(s, TpyAssign):
                if isinstance(s.target, TpySubscript):
                    on_store(s.target)
            elif isinstance(s, TpyVarDecl):
                bind(s.name, s.init)
            elif isinstance(s, TpyTupleUnpack):
                for t in s.targets:
                    bind(t, s.value)
            elif isinstance(s, TpyAugAssign):
                on_store(s.target)
            elif isinstance(s, TpyDelItem):
                for t in s.targets:
                    on_store(t)
            elif isinstance(s, TpyForEach):
                bind_elements([s.var], s.iterable)
            elif isinstance(s, TpyWith):
                for item in s.items:
                    bind(item.target, item.context_expr)
            elif isinstance(s, TpyMatch):
                for case in s.cases:
                    for n in _subject_captures(case.pattern):
                        bind(n, s.subject)
            if ss.closure is not None:
                # Unscoped: the closure's names are read as this body's.
                walk(ss.closure, s, _closure_scope(ss)[0])
                continue
            for e in s.exprs():
                on_expr(e)
            for sub in ss.subs:
                walk(sub, closure, own)

    walk(block)
    return InPlaceWrites.from_bindings(writes, bound_from)


@dataclass
class FactKills:
    """Conservative syntactic over-approximation of the flow facts a body
    may invalidate (narrowing, ptr non-null, value ranges).

    Applied at control-flow meets where single-pass analysis would otherwise
    resurrect facts the body kills: loop body entry (back-edge), except
    handler entry (mid-try exception), finally entry (any-path exception).
    """
    # Names that may be rebound: kills the name's own facts, all field facts
    # rooted at it, and its value range.
    names: set[str] = field(default_factory=set)
    # Dotted field paths written directly (obj.field = ...), each with its
    # stores (None: a `del` or an augmented store): kills the path's facts
    # and all deeper paths, but not the root name's own facts. Whether every
    # store keeps the slot non-None is sema's question.
    paths: dict[str, list[TpyAssign | None]] = field(default_factory=dict)
    # Names/paths whose *contents* may be mutated through a call (method
    # receivers, reference-type call args): kills field facts under the key
    # and len-derived ranges, but not the key's own narrowing.
    receivers: set[str] = field(default_factory=set)
    # Field stores by each object a property setter they may run is handed;
    # "" for what it reaches without one.
    setter_writes: dict[str, list[SetterStore]] = field(
        default_factory=dict)
    # The body contains a suspension point (yield / await / async for /
    # async with): re-entering it (back-edge) or leaving it mid-way
    # (handler/finally entry) crosses a suspension, so everything a
    # suspension kills (field paths, len ranges,
    # closure/global names) must die at the meet as well.
    suspends: bool = False
    # The body holds a call (a hidden one included): it may run a closure
    # defined before the body, so the closure-written kills apply at the
    # meet as they do at every call on the live path.
    calls: bool = False
    # The direction each name in `names` is stepped by a whole-name store
    # of the step shape (`i += 1`, `i = i - 2`: a non-negative int literal
    # added or subtracted), and the names bound any other way; see
    # `stepped`.
    steps: dict[str, set[str]] = field(default_factory=dict)
    rebinds: set[str] = field(default_factory=set)
    # Names a `del` statement in the body unbinds.
    deletes: set[str] = field(default_factory=set)
    # The variable of the `for` whose body this is, and its elements' type:
    # the head gives it another object before each pass, so a type it has
    # where the loop is entered is an earlier binding's.
    head: tuple[str, TpyType] | None = None

    def stepped(self) -> dict[str, str]:
        """The names every bind of which in the body is a step in ONE
        direction (`+` or `-`), in a body that does not suspend: a bound on
        the other side of the step survives the meet."""
        if self.suspends:
            return {}
        return {n: next(iter(s)) for n, s in self.steps.items()
                if len(s) == 1 and n not in self.rebinds}

    def __bool__(self) -> bool:
        return bool(self.names or self.paths or self.receivers
                    or self.setter_writes or self.suspends or self.calls)

    def outside(self, names: 'frozenset[str] | set[str]') -> 'FactKills':
        """These kills without what they kill through one of `names` (the
        variables a scope of its own binds)."""
        def out(key: str) -> bool:
            return fact_key_root(key) not in names

        def keep(v: object) -> object:
            # A flag (`suspends`, `calls`) is about no name.
            if isinstance(v, dict):
                return {k: x for k, x in v.items() if out(k)}
            if isinstance(v, set):
                return {k for k in v if out(k)}
            return v
        return replace(self, **{f.name: keep(getattr(self, f.name))
                                for f in dc_fields(self)})

    def update(self, other: 'FactKills') -> None:
        self.names |= other.names
        for path, stores in other.paths.items():
            self.paths.setdefault(path, []).extend(stores)
        for key, sets in other.setter_writes.items():
            self.setter_writes.setdefault(key, []).extend(sets)
        self.receivers |= other.receivers
        self.suspends |= other.suspends
        self.calls |= other.calls
        for name, signs in other.steps.items():
            self.steps.setdefault(name, set()).update(signs)
        self.rebinds |= other.rebinds
        self.deletes |= other.deletes


def _kills_in_expr(expr: TpyExpr | None, kills: FactKills) -> None:
    if expr is None:
        return
    if isinstance(expr, TpyNamedExpr):
        kills.names.add(expr.target)
        kills.rebinds.add(expr.target)
    elif isinstance(expr, TpyMethodCall):
        _object_leaf_keys(expr.obj, kills.receivers)
    if expr.pull_runs_code:
        kills.calls = True
    scope = comp_scope(expr)
    if scope is not None:
        # Its clauses bind names of its own scope: what its inner parts
        # kill through them is not the enclosing bindings'.
        _kills_in_expr(scope.outer, kills)
        inner = FactKills()
        for e, _ in scope.inner:
            _kills_in_expr(e, inner)
        kills.update(inner.outside(scope.bound))
        if isinstance(expr, TpyGeneratorExpression):
            # The frame's creation hands it the enclosing names it captures.
            _kills_in_expr(expr.frame_creation, kills)
        return
    if isinstance(expr, TpyLambda):
        # Its parameters are names of its own scope, as a comprehension's
        # targets are.
        inner = FactKills()
        _kills_in_expr(expr.body, inner)
        kills.update(inner.outside(frozenset(expr.param_names)))
        return
    if isinstance(expr, (TpyCall, TpyMethodCall)):
        # A hidden call (`dunder_call`, a property setter, a `__getattr__`
        # fallback) is a TpyMethodCall field the walk below reaches.
        kills.calls = True
        for arg in expr.args:
            _object_leaf_keys(arg, kills.receivers)
        for kw_val in getattr(expr, "kwargs", {}).values():
            _object_leaf_keys(kw_val, kills.receivers)
    for f in dc_fields(expr):
        val = getattr(expr, f.name)
        if isinstance(val, TpyExpr):
            _kills_in_expr(val, kills)
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, TpyExpr):
                    _kills_in_expr(item, kills)
                elif isinstance(item, TpyComprehensionGenerator):
                    _kills_in_expr(item.iterable, kills)
                    for cond in item.conditions:
                        _kills_in_expr(cond, kills)
                elif isinstance(item, TpyFStringValue):
                    _kills_in_expr(item.expr, kills)
        elif isinstance(val, dict):
            for v in val.values():
                if isinstance(v, TpyExpr):
                    _kills_in_expr(v, kills)


def _kills_assign_target(target: TpyExpr, kills: FactKills,
                         store: TpyAssign | None) -> None:
    if isinstance(target, TpyName):
        kills.names.add(target.name)
    elif isinstance(target, TpyFieldAccess):
        key = expr_to_narrowing_key(target)
        if key is not None:
            kills.paths.setdefault(key, []).append(store)
        else:
            root = path_root(target)
            if root is not None:
                kills.receivers.add(root)
    elif isinstance(target, TpySubscript):
        root = path_root(target.obj)
        if root is not None:
            kills.receivers.add(root)


def _step_of(stmt: TpyStmt) -> tuple[str, str] | None:
    """`(name, "+" | "-")` for a whole-name step by a non-negative int
    literal: `i += 1`, `i -= 2`, `i = i + 1` (unannotated)."""
    def literal(e: TpyExpr) -> bool:
        e = peel_coerce(e)
        return isinstance(e, TpyIntLiteral) and e.value >= 0

    if (isinstance(stmt, TpyAugAssign) and isinstance(stmt.target, TpyName)
            and stmt.op in ("+", "-") and literal(stmt.value)):
        return stmt.target.name, stmt.op
    if not (isinstance(stmt, TpyVarDecl) and stmt.type is None):
        return None
    name, value = stmt.name, stmt.init
    value = peel_coerce(value) if value is not None else None
    if (isinstance(value, TpyBinOp) and value.op in ("+", "-")
            and isinstance(peel_coerce(value.left), TpyName)
            and peel_coerce(value.left).name == name
            and literal(value.right)):
        return name, value.op
    return None


def collect_fact_kills(stmts: list[TpyStmt],
                       extra_exprs: 'tuple[TpyExpr, ...] | list[TpyExpr]' = (),
                       table: 'IdentityMap | None' = None) -> FactKills:
    """Collect the fact kill-set of a statement body (recursive).

    ``extra_exprs`` covers re-evaluated expressions that are part of the
    same control-flow cycle but not of the body (a while-loop condition).
    ``table`` is the statement-list summary table to share.
    """
    block = block_summary(stmts, table)
    kills = FactKills(names=set(block.fact_names()))
    _fact_kills_walk(block, kills)
    for e in extra_exprs:
        _kills_in_expr(e, kills)
    # Condition-position awaits are desugared to statement position before
    # sema, so extra_exprs (re-evaluated conditions) cannot suspend.
    kills.suspends = stmts_have_any_suspension(stmts)
    return kills


def handler_deletes(stmt: TpyTry) -> set[str]:
    """The names a try's handlers delete on their way out: CPython deletes
    a handler's `as` name where the handler ends."""
    return {h.binding for h in stmt.handlers if h.binding}


def _fact_kills_walk(block: BlockSummary, kills: FactKills,
                     closure: 'TpyNestedDef | None' = None,
                     own: 'set[str] | frozenset[str]' = frozenset()) -> None:
    """The store and expression keys of `block`, read off the statements'
    current expressions; a nested def's body is its own scope. `closure`,
    `own`: the nested def whose body `block` is, and its own names."""
    for ss in block.stmts:
        stmt = ss.stmt
        step = _step_of(stmt)
        if step is not None:
            kills.steps.setdefault(step[0], set()).add(step[1])
        else:
            kills.rebinds |= ss.binds | ss.extra_binds | ss.decl_outside
        if ss.closure is not None:
            kills.rebinds |= ss.closure.closure_decls()
        if isinstance(stmt, TpyDelVar):
            kills.deletes.update(stmt.names)
        elif isinstance(stmt, TpyTry):
            kills.deletes |= handler_deletes(stmt)
        if isinstance(stmt, TpyWith):
            for item in stmt.items:
                if item.exit_call is not None:
                    _kills_in_expr(item.enter_call, kills)
                    _kills_in_expr(item.exit_call, kills)
                    continue
                if item.exit_runs_code is not False:
                    # A loop meet runs before its body is analyzed: an exit
                    # not known to be native is a call on the manager.
                    kills.calls = True
                    _object_leaf_keys(item.context_expr, kills.receivers)
        if isinstance(stmt, (TpyAssign, TpyAugAssign)):
            _kills_assign_target(
                stmt.target, kills,
                stmt if isinstance(stmt, TpyAssign) else None)
            setter = _setter_store(stmt, closure, own)
            if setter is not None:
                for key in ("", *setter[1]):
                    kills.setter_writes.setdefault(key, []).append(setter[0])
        elif isinstance(stmt, TpyDelAttr):
            for t in stmt.targets:
                key = expr_to_narrowing_key(t)
                if key is not None:
                    kills.paths.setdefault(key, []).append(None)
        elif isinstance(stmt, TpyDelItem):
            for t in stmt.targets:
                root = path_root(t.obj)
                if root is not None:
                    kills.receivers.add(root)
        elif ss.closure is not None:
            # Defining the closure counts as running it: whoever holds it
            # may call it before the meet.
            exports = _closure_exports(ss)
            for path, stores in exports.paths.items():
                kills.paths.setdefault(path, []).extend(stores)
            for key, sets in exports.setter_writes.items():
                kills.setter_writes.setdefault(key, []).extend(sets)
            kills.receivers |= exports.receivers
            continue
        for expr in stmt.exprs():
            _kills_in_expr(expr, kills)
        for sub in ss.subs:
            _fact_kills_walk(sub, kills, closure, own)


@dataclass
class ClosureExports:
    """The writes running a nested def makes through storage of its
    enclosing scope, keyed in that scope's names: `paths` are field stores
    and `del o.f` (with their stores, as `FactKills.paths`), `receivers`
    method-call receivers, subscript-store roots and call arguments,
    `setter_writes` as `FactKills.setter_writes`."""
    paths: dict[str, list[TpyAssign | None]] = field(default_factory=dict)
    setter_writes: dict[str, list[SetterStore]] = field(
        default_factory=dict)
    receivers: set[str] = field(default_factory=set)


def _names_read(expr: TpyExpr | None, out: set[str]) -> None:
    """Every name `expr` spells, a lambda's body and the hidden calls sema
    attached included."""
    if expr is None:
        return
    if isinstance(expr, TpyName):
        out.add(expr.name)
    for f in dc_fields(expr):
        val = getattr(expr, f.name)
        if isinstance(val, TpyExpr):
            _names_read(val, out)
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, TpyExpr):
                    _names_read(item, out)
                elif isinstance(item, TpyComprehensionGenerator):
                    _names_read(item.iterable, out)
                    for cond in item.conditions:
                        _names_read(cond, out)
                elif isinstance(item, TpyFStringValue):
                    _names_read(item.expr, out)
        elif isinstance(val, dict):
            for v in val.values():
                if isinstance(v, TpyExpr):
                    _names_read(v, out)


def _closure_scope(ss: StmtSummary) -> tuple[set[str], set[str]]:
    """A nested def's own names (its parameters and what it binds by whole
    name, minus its `nonlocal` / `global` names) and its free names (what
    it and the defs nested in it read from outside it, plus the names it
    declares `nonlocal` / `global`)."""
    assert isinstance(ss.stmt, TpyNestedDef) and ss.closure is not None
    bound: set[str] = {name for name, _ in ss.stmt.func.params}
    reads: set[str] = set()
    outside: set[str] = set()

    def scan(block: BlockSummary) -> None:
        for sub_ss in block.stmts:
            s = sub_ss.stmt
            outside.update(sub_ss.decl_outside)
            if sub_ss.closure is not None:
                assert isinstance(s, TpyNestedDef)
                bound.add(s.func.name)
                reads.update(_closure_scope(sub_ss)[1])
                for d in s.func.defaults:
                    _names_read(d, reads)
                continue
            bound.update(sub_ss.binds | sub_ss.extra_binds
                         | walrus_names_of(s))
            for e in s.exprs():
                _names_read(e, reads)
            for sub in sub_ss.subs:
                scan(sub)

    scan(ss.closure)
    own = bound - outside
    return own, (reads - own) | outside


def _closure_exports(ss: StmtSummary) -> ClosureExports:
    """What running the nested def `ss` writes in its enclosing scope.

    A key rooted at a free or `nonlocal` name is the enclosing scope's own
    spelling. A key rooted at one of the def's own names reaches outside
    storage only through what that name may hold: it is mapped through the
    def's may-hold relation, projection kept, and only the places rooted at
    a free name are exported -- a parameter shadowing an outer name exports
    nothing. Past a guard of that relation every free name is a receiver."""
    assert ss.closure is not None and isinstance(ss.stmt, TpyNestedDef)
    raw = FactKills()
    own, free = _closure_scope(ss)
    # Nested defs inside re-export through `_fact_kills_walk` in this def's
    # names, mapped below like its own keys.
    _fact_kills_walk(ss.closure, raw, ss.stmt, own)
    out = ClosureExports()
    if not raw.paths and not raw.receivers and not raw.setter_writes:
        return out
    rel: InPlaceWrites | None = None
    overflow = False

    def resolve(key: str) -> list[str]:
        nonlocal rel, overflow
        root = fact_key_root(key)
        if root not in own:
            return [key]
        if rel is None:
            rel = _in_place_writes(ss.closure)
        if rel.overflowed(root):
            overflow = True
            return []
        return [p for p in rel.holds(key) if fact_key_root(p) in free]

    for key, stores in raw.paths.items():
        for place in resolve(key):
            out.paths.setdefault(place, []).extend(stores)
    for key, sets in raw.setter_writes.items():
        for place in resolve(key):
            out.setter_writes.setdefault(place, []).extend(sets)
    for key in raw.receivers:
        out.receivers.update(resolve(key))
    if overflow:
        out.receivers |= free
    return out


def closure_exports(stmt: TpyNestedDef,
                    table: 'IdentityMap | None' = None) -> ClosureExports:
    """What calling the nested def `stmt` writes in its enclosing scope
    (see `_closure_exports`), read off its body's current expressions.
    `table` is the statement-list summary table to share."""
    return _closure_exports(stmt_summary(stmt, table))


def bound_names_of(stmt: TpyStmt) -> set[str]:
    """Names this ONE statement binds by whole name -- no sub-body walk, no
    nested-def descent, no field / element targets (those write THROUGH a
    binding rather than reseating it).

    `del x` is a binding write: it releases the storage the name held, which
    invalidates an outstanding borrow exactly as a rebind does.
    """
    if isinstance(stmt, TpyVarDecl):
        return {stmt.name}
    if isinstance(stmt, TpyAugAssign):
        return ({stmt.target.name} if isinstance(stmt.target, TpyName)
                else set())
    if isinstance(stmt, TpyTupleUnpack):
        return {n for n in stmt.targets if n is not None}
    if isinstance(stmt, TpyForEach):
        return {stmt.var}
    if isinstance(stmt, TpyWith):
        return {i.target for i in stmt.items if i.target is not None}
    if isinstance(stmt, TpyDelVar):
        return set(stmt.names)
    return set()


def scope_bound_names(body: list[TpyStmt],
                      params: Iterable[str] = ()) -> set[str]:
    """A function's own-scope bindings, the set the lowering seeds: its
    local names (`local_names_of`) with a walrus inside a lambda body
    counted as one of the function's too (see `walrus_names_of`)."""
    return set(local_names_of(body, params, lambda_walrus=True))


def local_names_of(body: list[TpyStmt], params: Iterable[str] = (),
                   excluded: Iterable[str] = (), *,
                   lambda_walrus: bool = False
                   ) -> dict[str, SourceLocation | None]:
    """CPython's local set of a function body (`nodes.bound_names_in`).
    `lambda_walrus` also counts a walrus inside a lambda body, as the
    lowering's own-scope set does (`scope_bound_names`)."""
    return bound_names_in(body, params, excluded,
                          extra=walrus_names_of if lambda_walrus else None)


def walrus_names_of(stmt: TpyStmt) -> set[str]:
    """Names this ONE statement binds through a walrus in its own expressions.

    A walrus is a whole-name binding of the enclosing scope exactly as an
    assignment is (in a comprehension too), but it sits inside an expression
    where `bound_names_of`'s target walk cannot reach it. Reads the same
    enumerator the fact-kill scan uses rather than walking expressions again.

    `_kills_in_expr`'s generic field walk descends into a LAMBDA body, so a
    walrus there counts as a binding of this statement's scope. That is wrong
    for Python -- the lambda is its own scope, which is why the parser's
    `written_names` / `walrus_bindings` stop at `TpyLambda.children() == []`
    -- but it matches what TPy currently EMITS for such a walrus under a
    `global` declaration (a write to the module slot,
    BUGS.md#lambda-body-walrus-binds-enclosing-scope), so counting it keeps
    the rebind facts consistent with the generated code. Swap this for
    `written_names` once the lambda-scope divergence is fixed.
    """
    kills = FactKills()
    for expr in stmt.exprs():
        _kills_in_expr(expr, kills)
    return kills.names


def global_names_in(func: TpyFunction) -> tuple[set[str], set[str]]:
    """The names `func`, or a def nested in it, declares `global`, and those
    of them it also binds there: each def's declarations go with its own
    writes, not with the enclosing body's."""
    declared: set[str] = set()
    written: set[str] = set()

    def walk(stmts: list[TpyStmt], names: set[str]) -> None:
        for s in stmts:
            if isinstance(s, TpyNestedDef):
                written.update(names & {s.func.name})
                enter(s.func)
                continue
            if names:
                written.update(names & (written_names(s, walrus=False)
                                        | walrus_names_of(s)))
            for body in s.sub_bodies():
                walk(body, names)

    def enter(f: TpyFunction) -> None:
        declared.update(f.names_global)
        walk(f.body or [], set(f.names_global))
    enter(func)
    return declared, written


@dataclass(frozen=True)
class LoopBindings:
    """What one `for` / `while` binds and writes. `body`: every name a pass
    can bind -- its body and `else` clause (nested bodies included, nested
    defs not: their locals are the closure's) and a walrus in its own head.
    `target`: the for-each's own variable. Kept apart because readers differ
    on it: a loop over a container that stays put does not refill its
    variable's storage, while a pull from an iterator does. `stores`: the
    places a pass stores into -- a field, an element, an augmented or `del`
    target -- with `deletes` the `del` targets among them, and `effects`:
    every call, `await`, loop, `with` and augmented assignment it runs (its
    own head included); sema resolves what they write. `sites`: every
    statement and expression node it runs, for the calls sema records on
    them (`sema.receiver_calls.implicit_calls`)."""
    body: frozenset[str]
    target: frozenset[str]
    stores: tuple = field(default=(), compare=False)
    effects: tuple = field(default=(), compare=False)
    deletes: tuple = field(default=(), compare=False)
    sites: tuple = field(default=(), compare=False)


def _stmt_stores(s: TpyStmt) -> list[TpyExpr]:
    """The places (not whole names) one statement stores into."""
    if isinstance(s, (TpyAssign, TpyAugAssign)):
        targets: list[TpyExpr] = [s.target]
    elif isinstance(s, (TpyDelAttr, TpyDelItem)):
        targets = list(s.targets)
    else:
        return []
    return [t for t in targets if not isinstance(t, TpyName)]


_CALL_LIKE = (TpyCall, TpyMethodCall, TpyBinOp, TpyUnaryOp, TpyAwait)


def _expr_effects(e: TpyExpr | None, out: list, sites: list) -> None:
    """Every call-shaped node under `e` into `out` (an `await` runs a frame)
    and every node into `sites`, a lambda's body included (it runs whenever
    whoever it is handed to calls it)."""
    if e is None:
        return
    sites.append(e)
    if isinstance(e, _CALL_LIKE):
        out.append(e)
    if isinstance(e, TpyLambda):
        _expr_effects(e.body, out, sites)
        return
    # TODO: walk through parse.nodes.walk_expr_tree (the shared pruning visitor) instead of an own children() loop.
    for child in e.children():
        _expr_effects(child, out, sites)


@dataclass
class _Payload:
    """The node payload of a statement walk, in pre-order: a statement, its
    expression nodes, its statement-level effect, then its sub-bodies.
    `check_loop_hold` reports the FIRST offending store or effect, so the
    order picks the diagnostic."""
    stores: list = field(default_factory=list)
    effects: list = field(default_factory=list)
    deletes: list = field(default_factory=list)
    sites: list = field(default_factory=list)


def _loop_walk(stmts: Iterable[StmtSummary], acc: _Payload,
               table: 'IdentityMap') -> set[str]:
    """Append the payload of `stmts` to `acc` and return the names they
    bind, recording the `LoopBindings` of every loop among them in `table`.
    Expressions are read in their current state: a loop's payload is
    whatever its first ask sees."""
    body: set[str] = set()
    for ss in stmts:
        s = ss.stmt
        if ss.closure is not None:
            continue
        marks = (len(acc.stores), len(acc.effects), len(acc.deletes),
                 len(acc.sites))
        acc.sites.append(s)
        for e in s.exprs():
            _expr_effects(e, acc.effects, acc.sites)
        if isinstance(s, (TpyForEach, TpyWith, TpyAugAssign)):
            acc.effects.append(s)
        stores = _stmt_stores(s)
        acc.stores += stores
        if isinstance(s, (TpyDelAttr, TpyDelItem)):
            acc.deletes += stores
        inner: set[str] = set()
        for sub in ss.subs:
            inner |= _loop_walk(sub.stmts, acc, table)
        walrus = walrus_names_of(s)
        if isinstance(s, (TpyForEach, TpyWhile)):
            table[s] = LoopBindings(
                body=frozenset(inner | walrus),
                target=ss.binds if isinstance(s, TpyForEach) else frozenset(),
                stores=tuple(acc.stores[marks[0]:]),
                effects=tuple(acc.effects[marks[1]:]),
                deletes=tuple(acc.deletes[marks[2]:]),
                sites=tuple(acc.sites[marks[3]:]))
        body |= inner | ss.binds | walrus | ss.extra_binds
    return body


def collect_loop_bindings(stmts: list[TpyStmt], table: 'IdentityMap',
                          summaries: 'IdentityMap | None' = None) -> None:
    """Fill `table` with the `LoopBindings` of every loop in `stmts`, in one
    bottom-up walk, so a nested loop's names are collected once rather than
    once per enclosing loop."""
    _loop_walk(block_summary(stmts, summaries).stmts, _Payload(), table)


def block_writes(stmts: list[TpyStmt]) -> LoopBindings:
    """What a statement list binds and writes, in the shape a loop's facts
    take (no loop variable)."""
    acc = _Payload()
    body = _loop_walk(block_summary(stmts).stmts, acc, IdentityMap())
    return LoopBindings(body=frozenset(body), target=frozenset(),
                       stores=tuple(acc.stores), effects=tuple(acc.effects),
                       deletes=tuple(acc.deletes), sites=tuple(acc.sites))


def loop_bindings_of(table: 'IdentityMap', loop: TpyStmt,
                     summaries: 'IdentityMap | None' = None) -> LoopBindings:
    """`loop`'s bindings, walking it (and every loop inside it) on first
    ask. `summaries` is the statement-list summary table to share."""
    facts = table.get(loop)
    if facts is None:
        _loop_walk((stmt_summary(loop, summaries),), _Payload(), table)
        facts = table[loop]
    return facts
