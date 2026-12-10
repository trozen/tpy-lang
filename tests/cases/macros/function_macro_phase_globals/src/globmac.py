"""Macros that make a function rebind a module global."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, function_macro, types)


@function_macro
def set_none(ctx, *, name: str):
    ctx.body[0:0] = ast.quote(f"global {name}\n{name} = None")


@builder_macro
class Reset:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        name = ctx.fresh_module_name("reset")
        ctx.emit_function(name, [], types.int32, ast.quote(
            "global g_builder\ng_builder = None\nreturn 0"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
