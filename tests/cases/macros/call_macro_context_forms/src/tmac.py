__tpy__ = {"mod": "macro"}
# Call macros reading what a call macro sees besides syntax: the enclosing
# definition's first parameter and whether an argument is static string
# storage; one names a builtin through a macro_deps module named `str`.
from tpyc.macro_api import call_macro, CallMacroContext, ast, Expr, macro_deps

macro_deps("str")


@call_macro
def first_name(ctx: CallMacroContext) -> Expr:
    """The first parameter's name (`cls` in a classmethod)."""
    f = ctx.first_param
    return ast.str_lit(f[0].name if f else "missing")


@call_macro
def str_of(ctx, a=None) -> Expr:
    """`str(a)` through ctx.builtin, though a macro_deps module is named
    `str`."""
    if not isinstance(ctx, CallMacroContext):
        return str(ctx)
    return ast.call(ctx.builtin("str"), [a.expr])


@call_macro
def first(ctx, a=None, b=None) -> Expr:
    """The first argument; the second is dropped (never analyzed)."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr


@call_macro
def is_static(ctx, a=None) -> Expr:
    """Whether the argument reads as a static string part."""
    if not isinstance(ctx, CallMacroContext):
        return isinstance(ctx, str)
    return ast.bool_lit(a.as_fstring() is not None)


@call_macro
def first_type(ctx: CallMacroContext) -> Expr:
    """The first parameter's declared type."""
    f = ctx.first_param
    return ast.str_lit(f[1].name if f and f[1] is not None else "None")
