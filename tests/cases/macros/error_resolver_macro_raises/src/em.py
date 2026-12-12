__tpy__ = {"mod": "macro"}
# Macros and resolvers that each break one rule of the call-macro API.
from tpyc.macro_api import (CallMacroContext, Expr, TpyCall, ast, call_macro,
                            resolver_macro, types)


@call_macro
def m_id(ctx, a=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr


@call_macro
def ref_unbound(ctx) -> Expr:
    return TpyCall(func=ctx.caller_ref("nowhere"), args=[])


@call_macro
def ref_local(ctx) -> Expr:
    return ast.name("total")


@call_macro
def ref_missing(ctx) -> Expr:
    return ast.name("undefined_helper")


@call_macro
def rec(ctx) -> Expr:
    return ast.quote_expr("1 + m.rec()", names={"m": ctx.module()})


@call_macro
def huge(ctx) -> Expr:
    return ast.list_lit([ast.int_lit(i) for i in range(210_000)])


@call_macro
def const_of(ctx, a) -> Expr:
    n = ctx.emit_function("const", [], types.int32,
                          [ast.return_(ast.int_lit(a.expr.value))])
    return ast.call(n)


@resolver_macro
def q_missing(ctx, x):
    return ctx.function("no_such_function")


@resolver_macro(metadata=("digest",))
def q_meta(ctx, x):
    return ctx.function("echo")


@resolver_macro
def q_recv(ctx, x):
    return ctx.method("get", receiver=3)


@resolver_macro
def q_bad(ctx, x):
    return "echo"


@resolver_macro
def q_raise(ctx, x):
    raise ValueError("no candidate")
