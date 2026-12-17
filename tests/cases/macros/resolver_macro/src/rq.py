__tpy__ = {"mod": "macro"}
# Resolver macros: each picks a plain function or method call over its
# written operands. Under CPython the decorator runs the same selection over
# stand-in types (the value's class name) and makes the call itself.
from tpyc.macro_api import resolver_macro


def _tname(a):
    return a.type.name if a.type is not None else None


@resolver_macro
def q_inc(ctx, x):
    """A Counter answers its method `inc`, an int (an integer literal
    included) the function `inc_int`."""
    if (x.type is None or _tname(x) in ("int32", "int")
            or _tname(x).startswith("IntLiteral")):
        return ctx.function("inc_int")
    return ctx.method("inc", receiver=0)


@resolver_macro
def q_get(ctx, c):
    """`c.get()`: a borrowed reference to a field."""
    return ctx.method("get", receiver=0)


@resolver_macro
def find_q(ctx, needle, s):
    """`s.find(needle)`: the receiver is operand 1."""
    return ctx.method("find", receiver=1)


@resolver_macro
def q_add(ctx, lst, x):
    """`lst.add(x)`: a target that mutates its receiver."""
    return ctx.method("add", receiver=0)


@resolver_macro
def q_target(ctx, x):
    """The caller module's function `target`."""
    return ctx.function("target")


@resolver_macro
def q_kw(ctx, a, *, scale, bias):
    """A function picked by a's type, keywords forwarded as written."""
    if _tname(a) in ("float", "float64"):
        return ctx.function("affine_f")
    return ctx.function("affine_i")


@resolver_macro
def q_put(ctx, box, v):
    """`box.put(v)`: `v` may be typed only by its slot."""
    return ctx.method("put", receiver=0)


@resolver_macro
def q_apply(ctx, f, x):
    """`apply_i(f, x)` / `apply_s(f, x)` by x's type."""
    if _tname(x) in ("str", "StrView"):
        return ctx.function("apply_s")
    return ctx.function("apply_i")


@resolver_macro
def q_name(ctx, x):
    """`name_<type>(x)`, by x's type."""
    return ctx.function("name_" + (_tname(x) or "none").lower())


@resolver_macro
def q_empty(ctx):
    """`make_empty()`: a target typed by its slot."""
    return ctx.function("make_empty")


@resolver_macro
def q_first(ctx, xs):
    """`first(xs)`: a generic target."""
    return ctx.function("first")


@resolver_macro(metadata=("digest",))
def q_tag(ctx, x):
    """`tag_<digest>(x)`: the leading literal is metadata, not an operand."""
    return ctx.function("tag_" + ctx.metadata["digest"])


@resolver_macro
def q_bump(ctx, x):
    """`bump(x)`: a target that takes its argument by address."""
    return ctx.function("bump")


@resolver_macro
def q_yes(ctx, x):
    """`known(x)` when x has a type (an open `T` included), else
    `unknown(x)`."""
    return ctx.function("known" if x.type is not None else "unknown")


@resolver_macro
def q_ext(ctx, lst, x):
    """`lst.append(x)`."""
    return ctx.method("append", receiver=0)


@resolver_macro
def q_two(ctx, a, b):
    """`two(a, b)`."""
    return ctx.function("two")


@resolver_macro
def q_listed(ctx, x):
    """`count_ints(x)` for a list operand; else a located error."""
    if x.type is not None and x.type.name.startswith("list"):
        return ctx.function("count_ints")
    ctx.error(f"expected a list, got {x.type.name if x.type else None}")


@resolver_macro
def q_rows(ctx, x):
    """`row_count(x)` for a dict of lists (the CPython run sees `dict`);
    else a located error."""
    if x.type is not None and x.type.name in ("dict[int32, list[int32]]",
                                              "dict"):
        return ctx.function("row_count")
    ctx.error(f"expected a dict of lists, got {x.type.name if x.type else None}")


@resolver_macro
def q_timer(ctx, n):
    """`timer(n)`, a function with a per-call default."""
    return ctx.function("timer")


@resolver_macro
def q_typed_add(ctx, a, b):
    """`add(a, b)` chosen by the operands' analyzed type (`int` under the
    CPython run); else a located error."""
    if a.type is not None and a.type.name in ("int32", "int"):
        return ctx.function("add")
    ctx.error(f"q_typed_add: unsupported operand type {_tname(a)}")


@resolver_macro
def q_typed_bump(ctx, c):
    """`c.bump()` chosen by the receiver's analyzed type."""
    if _tname(c) == "Counter":
        return ctx.method("bump", receiver=0)
    ctx.error(f"q_typed_bump: unsupported operand type {_tname(c)}")
