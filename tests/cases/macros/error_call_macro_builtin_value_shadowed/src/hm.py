__tpy__ = {"mod": "macro"}
# Macros whose expansions bind names or refer to the caller. Each has a
# CPython fallback that computes the same value.
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro


@call_macro
def twice_list(ctx, a=None) -> Expr:
    """`[x for i in range(2)]`: `i` is the expansion's own binder."""
    if not isinstance(ctx, CallMacroContext):
        return [ctx, ctx]
    e = ast.quote_expr("[0 for i in range(2)]")
    e.element_expr = a.expr
    return e


@call_macro
def m_keep(ctx, a=None) -> Expr:
    """`(t := x)`: binds `t`, which the fallback never binds."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    e = ast.quote_expr("(t := 0)")
    e.value = a.expr
    return e


@call_macro
def doubled(ctx, a=None) -> Expr:
    """`x + x` built from a clone of the argument: still the caller's `x`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + ctx
    return ast.binop(a.expr, "+", ast.clone(a.expr))


@call_macro
def show_tag(ctx=None) -> Expr:
    """The innermost enclosing definition's first parameter's `tag`."""
    if not isinstance(ctx, CallMacroContext):
        import sys
        f = sys._getframe(1)
        return next(iter(f.f_locals.values())).tag
    ref, _t = ctx.first_param
    return ast.field_access(ref, "tag")


@call_macro
def peek_tag(ctx=None) -> Expr:
    """Asks for the first parameter but does not use it: a literal."""
    if not isinstance(ctx, CallMacroContext):
        return "peek"
    ctx.first_param
    return ast.str_lit("peek")


@call_macro
def count_len(ctx, a=None) -> Expr:
    """`len(x)`: a builtin the macro names."""
    if not isinstance(ctx, CallMacroContext):
        return len(ctx)
    return ast.call("len", [a.expr])


@call_macro
def is_list(ctx, a=None) -> Expr:
    """`isinstance(x, list)`: `list` read as a value."""
    if not isinstance(ctx, CallMacroContext):
        return isinstance(ctx, list)
    return ast.call(ctx.builtin("isinstance"), [a.expr, ctx.builtin("list")])


@call_macro
def say(ctx, a=None) -> Expr:
    """`print(x)`."""
    if not isinstance(ctx, CallMacroContext):
        return print(ctx)
    return ast.call("print", [a.expr])
