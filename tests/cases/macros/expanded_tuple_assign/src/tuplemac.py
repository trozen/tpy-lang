"""Macros that see a written tuple assignment as one statement: it is
lowered after them, so what they leave decides its form."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (CallMacroContext, MacroArgs, TupleLiteral,
                            TupleUnpack, TypeInfo, ast, builder_macro,
                            builder_method, builder_terminal, call_macro,
                            class_macro, function_macro, types)


def _first_unpack(stmts):
    for stmt in stmts:
        if (isinstance(stmt, TupleUnpack)
                and isinstance(stmt.value, TupleLiteral)):
            return stmt
    return None


@function_macro
def read_target(ctx):
    # `a, b = 1, 2` becomes `a, b = 1, a`: the second element now reads the
    # first target, so the RHS must be evaluated before `a` is bound.
    stmt = _first_unpack(ctx.body)
    ctx.replace_expr(stmt.value.elements[1], ast.name(stmt.targets[0]))


@function_macro
def annotate_first(ctx):
    # The first target of the first tuple assign gets a declared type.
    stmt = _first_unpack(ctx.body)
    ctx.annotate_local(stmt.targets[0], ctx.return_type)


def _swap(a, b):
    return ast.tuple_unpack([a, b], ast.tuple_lit([ast.name(b), ast.name(a)]))


@function_macro
def swap_before_last(ctx, *, a: str, b: str, before: int = 1):
    # Inserts `a, b = b, a` built from nodes `before` statements from the end.
    ctx.body.insert(len(ctx.body) - before, _swap(a, b))


@function_macro
def repeat_unpack(ctx):
    # Repeats the first tuple assign right after itself.
    stmt = _first_unpack(ctx.body)
    i = next(i for i, s in enumerate(ctx.body) if s is stmt)
    ctx.body.insert(i + 1, stmt)


@function_macro
def retarget_second_unpack(ctx, *, a: str, b: str):
    # The second tuple assign (a copy of the first) now swaps `a` and `b`,
    # locals of another type.
    unpacks = [s for s in ctx.body if isinstance(s, TupleUnpack)]
    second = unpacks[1]
    second.targets[:] = [a, b]
    second.value.elements[:] = [ast.name(b), ast.name(a)]


@function_macro
def unpack_from_call(ctx, *, callee: str):
    # The first tuple assign's literal becomes a call: `x, y = callee()`.
    stmt = _first_unpack(ctx.body)
    stmt.value = ast.call(callee)


@function_macro
def fresh_tuple_target(ctx):
    # The body becomes a tuple assign to a generated name, which then gets
    # the declared type: 3000000000 needs the `int64`.
    t = ast.fresh_tmp("t")
    ctx.body[:] = ast.quote("t, y = 3000000000, 1\nreturn t + y",
                            names={"t": t})
    ctx.annotate_local(t, ctx.return_type)


@function_macro
def annotate_last(ctx):
    # The last target of the first tuple assign gets a declared type.
    stmt = _first_unpack(ctx.body)
    ctx.annotate_local(stmt.targets[-1], ctx.return_type)


@function_macro
def reverse_unpack(ctx, *, callee: str = ""):
    # The first tuple assign's targets are reversed; with `callee` its
    # literal becomes `callee()`, else the literal is reversed with them.
    stmt = _first_unpack(ctx.body)
    stmt.targets[:] = list(reversed(stmt.targets))
    if callee:
        stmt.value = ast.call(callee)
    else:
        stmt.value.elements[:] = list(reversed(stmt.value.elements))


@function_macro
def keep_first_target(ctx, *, callee: str):
    # The first tuple assign keeps its first target only: `x, = callee()`.
    stmt = _first_unpack(ctx.body)
    stmt.targets[:] = stmt.targets[:1]
    stmt.value = ast.call(callee)


@call_macro
def same(ctx, x=None):
    # `same(x)` expands to `x`.
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return x.expr


@call_macro
def swap_helper(ctx, x=None, y=None):
    # A helper whose parameters are generated names swaps them in a tuple
    # assign: `x, y = y, x; return x * 10 + y`.
    if not isinstance(ctx, CallMacroContext):
        return ctx
    px, py = ast.fresh_tmp("x"), ast.fresh_tmp("y")
    h = ctx.emit_function(
        "swap_helper_fn", [(px, types.int32), (py, types.int32)], types.int32,
        [_swap(px, py),
         ast.return_(ast.binop(ast.binop(ast.name(px), "*", ast.int_lit(10)),
                               "+", ast.name(py)))])
    return ast.call(h, [x.expr, y.expr])


@function_macro
def quote_swap_before_last(ctx):
    # The quoted spelling of the same swap, beside a written one.
    ctx.body[len(ctx.body) - 1:len(ctx.body) - 1] = ast.quote("a, b = b, a")


@builder_macro
class Make:
    def __init__(self, ctx, args):
        self.extra = 0

    # Adds `n` to what `build` returns.
    @builder_method
    def add(self, ctx, args):
        self.extra += ctx.kwarg_int(args, "n")

    @builder_terminal
    def build(self, ctx, args):
        name = ctx.fresh_module_name("made")
        ctx.emit_function(name, [], types.int32,
                          ast.quote(f"return {42 + self.extra}"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)

    @builder_terminal
    def reads_target(self, ctx, args):
        # The emitted def's quoted body reads a target in its tuple assign.
        name = ctx.fresh_module_name("reads")
        ctx.emit_function(name, [], types.int32, ast.quote(
            "a = 9\na, b = 1, a\nreturn a * 10 + b"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


    @builder_terminal
    def swap_records(self, ctx, args):
        # The emitted def swaps two record locals with a node-built tuple
        # assign, then writes through `a`.
        name = ctx.fresh_module_name("swapped")
        body = ast.quote("a = Rec(1)\nb = Rec(2)\nx = a")
        body.append(_swap("a", "b"))
        body += ast.quote("a.n += 10\nreturn a.n * 100 + b.n * 10 + x.n")
        ctx.emit_function(name, [], types.int32, body)
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


@class_macro
def add_swapper(cls):
    # The added method swaps two record locals with a node-built tuple
    # assign, then writes through `a`.
    body = ast.quote("a = Rec(3)\nb = Rec(4)\nx = a")
    body.append(_swap("a", "b"))
    body += ast.quote("a.n += 10\nreturn a.n * 100 + b.n * 10 + x.n")
    cls.add_method(ast.function("swap", [], types.int32, body, is_method=True))


@class_macro
def add_reader(cls):
    cls.add_method_from_source(
        "def read(self) -> int32:\n"
        "    a = 9\n"
        "    a, b = 1, a\n"
        "    return a * 10 + b")
