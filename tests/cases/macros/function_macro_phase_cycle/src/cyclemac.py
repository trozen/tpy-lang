"""Macros for the import-cycle case."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, ast, builder_macro, builder_terminal,
                            function_macro, types)


@function_macro
def swap(ctx):
    ctx.body[:] = reversed(ctx.body)


@function_macro
def enter_self(ctx):
    ctx.body[:] = ast.quote("return self.p")


@builder_macro
class MakeExported:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        ctx.emit_record("Exported", [("x", types.int32)], [])
        name = ctx.emit_function("exported_fn", [], types.int32,
                                 [ast.return_(ast.int_lit(7))])
        ctx.replace_call(name, MacroArgs())
