"""A builder macro whose terminal emits a function under a fixed name."""
__tpy__ = {"mod": "macro"}

from tpyc.macro_api import (
    builder_macro, builder_terminal, BuilderContext, MacroArgs, TypeInfo,
    types, ast,
)


@builder_macro
class Maker:
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        pass

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        ctx.emit_function("make_value", [], types.int32,
                          [ast.return_(ast.int_lit(7))])
        ctx.replace_call("make_value", MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
