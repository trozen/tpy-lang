__tpy__ = {"mod": "macro"}
# A call macro expanding to a resolver of its own module.
from tpyc.macro_api import CallMacroContext, ast, call_macro, resolver_macro


@resolver_macro
def query(ctx, x):
    return ctx.function("target")


@call_macro
def forward(ctx, a=None):
    if not isinstance(ctx, CallMacroContext):
        # The resolver's fallback calls into its caller's module, which is
        # this one here: call the caller's `target` the selection names.
        import sys
        return sys._getframe(1).f_globals["target"](ctx)
    return ast.method_call(ctx.module(), "query", [a.expr])
