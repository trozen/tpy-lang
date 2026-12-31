"""`print` as statements: every argument runs, then each value is written."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (
    MacroError, MacroNotSupportedYet, NoneLiteral, ast, call_macro, macro_deps, types,
)

macro_deps("tpy._builtins._print")


@call_macro
def print(ctx, /, *args, sep=None, end=None, **others):
    for name in others:
        if name in ("file", "flush"):
            raise MacroNotSupportedYet(f"print() with '{name}='")
        raise MacroError(f"print() does not support keyword argument '{name}'")
    out = ctx.module("tpy._builtins._print")

    def call(name, *given):
        return ast.expr_stmt(ast.method_call(out, name, list(given)))

    def text(arg, default):
        if arg is None or isinstance(arg.expr, NoneLiteral):
            return ast.str_lit(default)
        return ctx.bind(arg, types.str)

    values = [ctx.in_place(a) for a in args]
    body = []
    if len(args) > 1:
        between = text(sep, " ")
    elif sep is not None and not isinstance(sep.expr, NoneLiteral):
        # Nothing to separate: evaluated, and a text all the same.
        ctx.bind(sep, types.str)
    last = text(end, "\n")
    if not values:
        body.append(call("_print_item", last, ast.str_lit("")))
    for i, value in enumerate(values, 1):
        body.append(call("_print_item", value, last if i == len(values) else between))
    return ast.block([*body, call("_print_done")])
