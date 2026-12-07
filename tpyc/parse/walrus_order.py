"""Refuse a walrus target used where its order against the walrus store is
not fixed, and raise CPython's own compile errors for a walrus.

The check runs on Python's `ast` as written, before the parser splits or
desugars a statement. Names match by spelling after private-name mangling.
The positions are listed in docs/LANGUAGE_FEATURES.md "Walrus order"; an
ordered `and` / `or` join has one known exception there,
BUGS.md#cond-walrus-before-hoisted-temp (a held operand's temporary is
still hoisted above the store).
"""
from __future__ import annotations

import ast
import symtable
import textwrap
from dataclasses import dataclass, field

from .genexpr_walrus import mangle
from .nodes import ParseError, SourceLocation

_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


@dataclass
class _Uses:
    """The names an expression stores with `:=`, the names it reads, and
    the plain names a target, a lambda parameter or a comprehension variable
    binds (which conflict with a walrus store only), each with the first
    node that does so, keyed by the name as mangled."""
    stores: dict[str, ast.AST] = field(default_factory=dict)
    reads: dict[str, ast.AST] = field(default_factory=dict)
    binds: dict[str, ast.AST] = field(default_factory=dict)

    def size(self) -> int:
        return len(self.stores) + len(self.reads) + len(self.binds)

    def absorb(self, other: _Uses) -> None:
        """Add `other`, which comes later (an entry of `self` wins), in time
        linear in the smaller of the two: the larger one's maps are kept, so
        `other` must not be used afterwards."""
        if other.size() > self.size():
            for mine, theirs in ((self.stores, other.stores), (self.reads, other.reads),
                                 (self.binds, other.binds)):
                theirs.update(mine)
            self.stores, self.reads, self.binds = other.stores, other.reads, other.binds
            return
        for n, s in other.stores.items():
            self.stores.setdefault(n, s)
        for n, r in other.reads.items():
            self.reads.setdefault(n, r)
        for n, b in other.binds.items():
            self.binds.setdefault(n, b)


def _spelled(use: ast.AST) -> str:
    if isinstance(use, ast.NamedExpr):
        return use.target.id  # type: ignore[attr-defined]
    return use.arg if isinstance(use, ast.arg) else use.id  # type: ignore[attr-defined]


def _clash(use: ast.AST, stored: bool) -> ParseError:
    what = "assigned again" if stored else "used"
    return ParseError(
        f"'{_spelled(use)}' is assigned with ':=' and {what} in the same statement, "
        f"where TPy does not fix the order of evaluation; put the assignment "
        f"and the use in separate statements", use)


def _guard_clash(store: ast.AST) -> ParseError:
    name = _spelled(store)
    return ParseError(
        f"'{name}' is assigned with ':=' in a guard of a 'match' whose subject reads "
        f"'{name}'; TPy may compare later cases against the new value; save the "
        f"subject in another variable and match on that", store)


def _check_after(earlier: _Uses, later: _Uses) -> None:
    """Raise when `later`, unordered against `earlier`, stores a name
    `earlier` uses."""
    for name, store in later.stores.items():
        if name in earlier.reads:
            raise _clash(earlier.reads[name], False)
        if name in earlier.stores or name in earlier.binds:
            raise _clash(store, True)


def _join_unordered(out: _Uses, p: _Uses) -> None:
    """Absorb `p`, unordered after `out`, into `out`, raising where they
    conflict; linear in the smaller of the two."""
    if p.size() <= out.size():
        _check_after(out, p)
        for name, read in p.reads.items():
            if name in out.stores:
                raise _clash(read, False)
        for name, bind in p.binds.items():
            if name in out.stores:
                raise _clash(bind, True)
    else:
        for name, read in out.reads.items():
            if name in p.stores:
                raise _clash(read, False)
        for name in list(out.stores) + list(out.binds):
            if name in p.stores:
                raise _clash(p.stores[name], True)
        for name in out.stores:
            if name in p.reads:
                raise _clash(p.reads[name], False)
            if name in p.binds:
                raise _clash(p.binds[name], True)
    out.absorb(p)


def _unordered(parts: list[_Uses]) -> _Uses:
    """The join of freshly built summaries; it reuses the first as the
    accumulator so a deep left-nested expression stays linear."""
    if not parts:
        return _Uses()
    out = parts[0]
    for p in parts[1:]:
        _join_unordered(out, p)
    return out


def _ordered(parts: list[_Uses]) -> _Uses:
    """The ordered join of freshly built summaries (the first is reused as
    the accumulator)."""
    if not parts:
        return _Uses()
    out = parts[0]
    for p in parts[1:]:
        out.absorb(p)
    return out


def _ordered_unless_await(items: list[tuple[ast.AST, _Uses]]) -> _Uses:
    """`with` items and `del` targets run in order, except that the async
    lowering lifts an `await` in a later one ahead of the ones before it."""
    out = _Uses()
    for node, u in items:
        if any(isinstance(n, ast.Await) for n in ast.walk(node)):
            _join_unordered(out, u)
        else:
            out.absorb(u)
    return out


def _has_walrus(nodes: list[ast.AST]) -> bool:
    return any(isinstance(n, ast.NamedExpr) for e in nodes for n in ast.walk(e))


class _Checker:
    def __init__(self, private: str | None) -> None:
        self.private = private  # the class whose name mangles `__x`

    def key(self, name: ast.Name | ast.arg) -> str:
        return mangle(name.id if isinstance(name, ast.Name) else name.arg, self.private)

    def lambda_uses(self, lam: ast.Lambda) -> _Uses:
        """A lambda's body runs later; what it reads it captures where it is
        created, beside its defaults. Its parameters bind before its body."""
        a = lam.args
        defaults = [self.uses(d) for d in a.defaults + a.kw_defaults if d is not None]
        params = _Uses()
        for p in _lambda_params(a):
            params.binds.setdefault(self.key(p), p)
        return _unordered(defaults + [_ordered([params, self.uses(lam.body)])])

    def comprehension_uses(self, comp: ast.expr) -> _Uses:
        """The clauses in order -- each one's iterable, target parts and
        filters -- then the element."""
        parts: list[_Uses] = []
        for gen in comp.generators:  # type: ignore[attr-defined]
            parts.append(self.uses(gen.iter))
            parts.append(self.binding_target_uses(gen.target))
            parts += [self.uses(f) for f in gen.ifs]
        if isinstance(comp, ast.DictComp):
            parts.append(_unordered([self.uses(comp.key), self.uses(comp.value)]))
        else:
            parts.append(self.uses(comp.elt))  # type: ignore[attr-defined]
        return _ordered(parts)

    def compare_uses(self, cmp: ast.Compare) -> _Uses:
        """`a < b < c` is `a < b and b < c` with `b` evaluated once: each
        comparator after the first runs after the link before it, but the
        comparator before it is read again in that link, so a store there
        must not touch what it reads."""
        parts = [self.uses(e) for e in [cmp.left] + cmp.comparators]
        for k in range(2, len(parts)):
            _check_after(parts[k - 1], parts[k])
        out = _unordered(parts[:2])
        for p in parts[2:]:
            out.absorb(p)
        return out

    def children(self, e: ast.AST) -> list[_Uses]:
        if isinstance(e, ast.Dict):
            # Key, then value, pair by pair, so a later store is the later one.
            return [self.uses(c) for k, v in zip(e.keys, e.values)
                    for c in (k, v) if c is not None]
        out: list[_Uses] = []
        for c in ast.iter_child_nodes(e):
            if isinstance(c, ast.expr):
                out.append(self.uses(c))
            elif isinstance(c, ast.keyword):
                out.append(self.uses(c.value))
        return out

    def uses(self, e: ast.expr) -> _Uses:
        if isinstance(e, ast.Name):
            return (_Uses(reads={self.key(e): e}) if isinstance(e.ctx, ast.Load)
                    else _Uses())
        if isinstance(e, ast.NamedExpr):
            # The value runs before the store.
            out = self.uses(e.value)
            out.stores.setdefault(self.key(e.target), e)  # type: ignore[arg-type]
            return out
        if isinstance(e, ast.Lambda):
            return self.lambda_uses(e)
        if isinstance(e, _COMPREHENSIONS):
            return self.comprehension_uses(e)
        if isinstance(e, ast.BoolOp):
            return _ordered([self.uses(v) for v in e.values])
        if isinstance(e, ast.IfExp):
            # The test runs first; only one arm runs after it.
            return _ordered([self.uses(e.test), self.uses(e.body), self.uses(e.orelse)])
        if isinstance(e, ast.Compare):
            return self.compare_uses(e)
        return _unordered(self.children(e))

    def target_uses(self, target: ast.expr) -> _Uses:
        """What an assignment, `for` or `del` target evaluates besides its
        store: nothing for a plain name, the receiver and index of an element
        or attribute, each element's of a tuple target."""
        if isinstance(target, ast.Name):
            return _Uses()
        if isinstance(target, (ast.Tuple, ast.List)):
            return _unordered([self.target_uses(t) for t in target.elts])
        if isinstance(target, ast.Starred):
            return self.target_uses(target.value)
        return _unordered(self.children(target))

    def binding_target_uses(self, target: ast.expr) -> _Uses:
        """A target's evaluated parts plus the plain names it binds, element
        by element, since a tuple target's elements are unordered too."""
        if isinstance(target, ast.Name):
            return _Uses(binds={self.key(target): target})
        if isinstance(target, (ast.Tuple, ast.List)):
            return _unordered([self.binding_target_uses(t) for t in target.elts])
        if isinstance(target, ast.Starred):
            return self.binding_target_uses(target.value)
        return self.target_uses(target)

    def header(self, exprs: list[ast.expr | None]) -> None:
        _unordered([self.uses(e) for e in exprs if e is not None])

    def statement(self, stmt: ast.stmt) -> None:
        if isinstance(stmt, ast.Assign):
            # The targets are unordered against each other and their parts
            # against the value; the value feeds every target's own store,
            # so only the binds nested in a target's parts meet the value.
            _unordered([self.binding_target_uses(t) for t in stmt.targets])
            _unordered([self.target_uses(t) for t in stmt.targets] + [self.uses(stmt.value)])
        elif isinstance(stmt, ast.AnnAssign):
            target = self.target_uses(stmt.target)
            if stmt.value is not None:
                _unordered([target, self.uses(stmt.value)])
        elif isinstance(stmt, ast.AugAssign):
            # The target is read as well as stored.
            t = stmt.target
            target = (_Uses(reads={self.key(t): t}) if isinstance(t, ast.Name)
                      else self.uses(t))
            _unordered([target, self.uses(stmt.value)])
        elif isinstance(stmt, (ast.Expr, ast.Return)):
            if stmt.value is not None:
                self.uses(stmt.value)
        elif isinstance(stmt, (ast.If, ast.While)):
            self.uses(stmt.test)
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            _ordered([self.uses(stmt.iter), self.binding_target_uses(stmt.target)])
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            # Each item's context expression, then its target.
            _ordered_unless_await([
                (item, _ordered([self.uses(item.context_expr)]
                                + ([self.binding_target_uses(item.optional_vars)]
                                   if item.optional_vars is not None else [])))
                for item in stmt.items])
        elif isinstance(stmt, ast.Delete):
            _ordered_unless_await([(t, self.target_uses(t)) for t in _flat_targets(stmt.targets)])
        elif isinstance(stmt, ast.Assert):
            _ordered([self.uses(stmt.test)]
                     + ([self.uses(stmt.msg)] if stmt.msg is not None else []))
        elif isinstance(stmt, ast.Match):
            # Subject before each guard, guards in case order -- but the
            # lowering may hold the subject by reference and compare it again
            # in later cases (which subjects it aliases is decided there:
            # BUGS.md#match-subject-alias-under-guard-mutation), so a guard
            # must not store any name the subject reads.
            out = self.uses(stmt.subject)
            subject_reads = set(out.reads)
            for c in stmt.cases:
                if c.guard is not None:
                    guard = self.uses(c.guard)
                    for name, store in guard.stores.items():
                        if name in subject_reads:
                            raise _guard_clash(store)
                    out.absorb(guard)
        elif isinstance(stmt, ast.Raise):
            self.header([stmt.exc, stmt.cause])
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Annotations are left out: whether they are evaluated depends on
            # `from __future__ import annotations` and type parameters.
            a = stmt.args
            self.header(stmt.decorator_list + a.defaults + a.kw_defaults)
        elif isinstance(stmt, ast.ClassDef):
            # A generic class's bases are evaluated in its type-parameter
            # scope, where `__x` mangles with the class's own name.
            inner = _Checker(stmt.name) if stmt.type_params else self
            _unordered([self.uses(d) for d in stmt.decorator_list]
                       + [inner.uses(e) for e in stmt.bases + [k.value for k in stmt.keywords]])
        elif isinstance(stmt, ast.TypeAlias):
            # A walrus directly in it is CPython's error (python_walrus_errors);
            # one in a lambda is valid.
            self.uses(stmt.value)
        else:
            raise AssertionError(f"walrus order: unhandled statement {type(stmt).__name__}")


def _flat_targets(targets: list[ast.expr]) -> list[ast.expr]:
    """`del (a, b)` deletes `a`, then `b`, as `del a, b` does."""
    out: list[ast.expr] = []
    for t in targets:
        out += _flat_targets(t.elts) if isinstance(t, (ast.Tuple, ast.List)) else [t]
    return out


def _own_parts(stmt: ast.stmt) -> list[ast.AST]:
    """The nodes of `stmt` other than the statements nested in it."""
    out: list[ast.AST] = []
    for c in ast.iter_child_nodes(stmt):
        if isinstance(c, ast.match_case):
            out += [p for p in (c.pattern, c.guard) if p is not None]
        elif not isinstance(c, (ast.stmt, ast.ExceptHandler)):
            out.append(c)
    return out


def check_walrus_order_tree(tree: ast.Module, private: str | None = None) -> None:
    """Raise a ParseError at the first walrus-target use in a statement of
    `tree` (nested ones and `except` handler types included) whose order
    against the walrus store is not fixed. `private` is the class a macro
    fragment's top-level statements are written in."""
    stack: list[tuple[ast.AST, str | None]] = [(s, private) for s in reversed(tree.body)]
    while stack:
        node, cls = stack.pop()
        if isinstance(node, ast.stmt):
            if _has_walrus(_own_parts(node)):
                _Checker(cls).statement(node)
        elif isinstance(node, ast.ExceptHandler) and node.type is not None \
                and _has_walrus([node.type]):
            _Checker(cls).uses(node.type)
        inner = node.name if isinstance(node, ast.ClassDef) else cls
        stack.extend(reversed([(c, inner) for c in ast.iter_child_nodes(node)
                               if isinstance(c, (ast.stmt, ast.ExceptHandler,
                                                 ast.match_case))]))


def python_walrus_errors(tree: ast.Module, source: str, in_class: str | None = None,
                         *, fragment: bool = False) -> None:
    """Raise the compile error CPython's symtable reports for `source`, the
    text `tree` was parsed from, when it has a walrus, as a ParseError at its
    line; `in_class` checks `source` as written in the body of a class of
    that name. A `fragment` raises only the walrus errors: it may lack the
    binding a `nonlocal` in it names."""
    if not _has_walrus([tree]):
        return
    # `_` keeps the header valid when the name normalizes to a keyword;
    # mangling strips leading underscores, so `__x` mangles alike.
    text = source if in_class is None \
        else f"class _{in_class}:\n" + textwrap.indent(source, "    ")
    try:
        symtable.symtable(text, "<module>", "exec")
    except SyntaxError as e:
        if not fragment or "assignment expression" in e.msg or "named expression" in e.msg:
            line = (e.lineno or 1) - (in_class is not None)
            raise ParseError(e.msg, loc=SourceLocation(line=line)) from None


def _lambda_params(a: ast.arguments) -> list[ast.arg]:
    return a.posonlyargs + a.args + ([a.vararg] if a.vararg else []) + a.kwonlyargs \
        + ([a.kwarg] if a.kwarg else [])
