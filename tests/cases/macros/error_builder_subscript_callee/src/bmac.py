__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, types)


@builder_macro
class Make:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def build(self, ctx, args):
        name = ctx.fresh_module_name("made")
        ctx.emit_function(name, [], types.int32, ast.quote("return 41"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
