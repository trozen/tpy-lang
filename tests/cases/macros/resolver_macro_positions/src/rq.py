__tpy__ = {"mod": "macro"}
# Resolver macros: each picks a plain function or method call over its
# written operands. Under CPython the decorator runs the same selection over
# stand-in types (the value's class name) and makes the call itself.
from tpyc.macro_api import resolver_macro


@resolver_macro
def q_target(ctx, x):
    """The caller module's function `target`."""
    return ctx.function("target")


@resolver_macro
def q_async(ctx, x):
    """`atarget(x)`, an async function of the caller."""
    return ctx.function("atarget")


@resolver_macro
def q_box(ctx, x):
    """`make_box(x)`: a class with `__bool__`."""
    return ctx.function("make_box")


@resolver_macro
def q_dup(ctx, x):
    """`dup_list(x)`."""
    return ctx.function("dup_list")


@resolver_macro
def q_make(ctx):
    """`make_list()`: a generic factory its slot types."""
    return ctx.function("make_list")


@resolver_macro
def q_named(ctx, *xs):
    """The caller's function of the name the first operand's type picks:
    `is_pos(x)` for a number, else `count_list(x)`."""
    t = xs[0].type.name if xs and xs[0].type is not None else None
    return ctx.function("is_pos" if t in ("int32", "int64", "int")
                        else "count_list")


@resolver_macro
def q_total(ctx, o, it):
    """`o.total(it)`, an async method of the receiver."""
    return ctx.method("total", receiver=0)


@resolver_macro(metadata=("sign",))
def q_sign(ctx, x):
    """`neg(x)` for a negative `sign` metadata literal, else `pos(x)`."""
    return ctx.function("neg" if ctx.metadata["sign"] < 0 else "pos")
