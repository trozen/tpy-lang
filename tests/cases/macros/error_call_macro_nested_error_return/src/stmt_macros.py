__tpy__ = {"mod": "macro"}
# Call macros whose expansion is a call to a name in the caller's scope.
# The compiler calls `log(ctx, msg)` for `log("x")`: `ctx` is the macro
# context and `msg` wraps the argument `"x"`. CPython imports this module as a
# plain one and calls `log("x")` directly, so there `"x"` lands in `ctx` and
# the macro makes the call itself (the `isinstance(ctx, ...)` fallback).
from tpyc.macro_api import (CallMacroContext, Expr, MacroArg, TpyCall,
                            TpyName, ast, call_macro)


def _in_caller(name, args, kwargs):
    # Imported here: a macro module may import only macro modules at load
    # time, and only CPython runs this.
    import builtins
    import sys
    frame = sys._getframe(1)
    while frame.f_globals is globals():
        frame = frame.f_back
    fn = frame.f_globals.get(name) or getattr(builtins, name)
    return fn(*args, **kwargs)


@call_macro
def log(ctx: CallMacroContext, msg: MacroArg | None = None) -> Expr:
    """`log(msg)` expands to `sink(msg)`."""
    if not isinstance(ctx, CallMacroContext):
        return _in_caller("sink", (ctx,), {})
    return TpyCall(func=ctx.caller_ref("sink"), args=[msg.expr])


@call_macro
def log_chain(ctx: CallMacroContext, msg: MacroArg | None = None) -> Expr:
    """`log_chain(msg)` expands to the macro call `log_to(sink, msg)`, the
    caller's `sink` passed as an argument."""
    if not isinstance(ctx, CallMacroContext):
        return _in_caller("sink", (ctx,), {})
    return ast.method_call(ctx.module(), "log_to",
                           [ctx.caller_ref("sink"), msg.expr])


@call_macro
def log_to(ctx: CallMacroContext, fn: MacroArg | None = None,
           msg: MacroArg | None = None) -> Expr:
    """`log_to(f, msg)` expands to `f(msg)`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx(fn)
    return TpyCall(func=fn.expr, args=[msg.expr])


@call_macro
def invoke(ctx: CallMacroContext, *args: MacroArg, **kwargs: MacroArg) -> Expr:
    """`invoke("f", a, k=b)` expands to `f(a, k=b)`."""
    if not isinstance(ctx, CallMacroContext):
        return _in_caller(ctx, args, kwargs)
    name, *rest = args
    return TpyCall(func=ctx.caller_ref(name.expr.value),
                   args=[a.expr for a in rest],
                   kwargs={k: v.expr for k, v in kwargs.items()})


@call_macro
def send(ctx: CallMacroContext, *args: MacroArg) -> Expr:
    """`send(obj, "m", a)` expands to the method call `obj.m(a)`."""
    if not isinstance(ctx, CallMacroContext):
        obj, name, *rest = (ctx, *args)
        return getattr(obj, name)(*rest)
    obj, name, *rest = args
    return ast.method_call(obj.expr, name.expr.value, [a.expr for a in rest])

