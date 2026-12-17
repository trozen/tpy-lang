"""Macros whose output replaces or builds body code (function_macro_discards_body)."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (CallMacroContext, Expr, MacroArgs, TypeInfo, ast,
                            builder_macro, builder_terminal, call_macro,
                            function_macro, types)


@function_macro
def replace_body(ctx, *, source: str):
    ctx.body[:] = ast.quote(source)


@call_macro
def forward(ctx, x=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        return ctx
    # `identity[T](x)`: `T` is the calling function's type parameter.
    quoted = ast.quote_expr("identity[T](x)")
    return ast.call(ctx.caller_ref("identity"), [x.expr],
                    type_args=quoted.type_args)


@builder_macro
class MakeAliasLocal:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def build(self, ctx, args):
        # The emitted def's local is annotated with a generic recursive alias.
        name = ctx.fresh_module_name("alias_local")
        ctx.emit_function(name, [], types.int32, ast.quote(
            "t: Tree[int32] = [4, [5]]\n"
            "match t:\n"
            "    case list() as branches:\n"
            "        return len(branches)\n"
            "    case _:\n"
            "        return 0"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
