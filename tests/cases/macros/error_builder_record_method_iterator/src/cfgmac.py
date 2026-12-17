"""A builder whose emitted record takes a quoted nested def as a method."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (BuilderContext, MacroArgs, TypeInfo, ast,
                            builder_macro, builder_terminal, types)


@builder_macro
class Config:
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        pass

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        rn = ctx.fresh_module_name("config")
        # The quoted def is a nested def as written; emitted, it is a method.
        m = ast.quote("def items() -> Iterator[int32]:\n"
                      "    return iter(range(3))")[0].func
        rt = ctx.emit_record(rn, [("host", types.str_view)], [m])
        fn = ctx.fresh_module_name("mk")
        ctx.emit_function(fn, [], rt.raw_type,
                          [ast.return_(ast.call(rn, [ast.str_lit("h")]))])
        ctx.replace_call(fn, MacroArgs())
        return rt
