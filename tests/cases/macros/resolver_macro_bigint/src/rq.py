__tpy__ = {"mod": "macro"}
# Resolver macros: each picks a plain function or method call over its
# written operands. Under CPython the decorator runs the same selection over
# stand-in types (the value's class name) and makes the call itself.
from tpyc.macro_api import resolver_macro


def _tname(a):
    return a.type.name if a.type is not None else None


@resolver_macro
def q_inc(ctx, x):
    """A Counter answers its method `inc`, an int the function `inc_int`."""
    if x.type is None or _tname(x) in ("int32", "int"):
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
