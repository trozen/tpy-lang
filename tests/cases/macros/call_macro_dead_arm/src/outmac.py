"""Macros and builders whose output other code reads."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, function_macro, types)


@function_macro
def replace_body(ctx, *, source: str):
    ctx.body[:] = ast.quote(source)


@function_macro
def saw_generated(ctx):
    exists = ctx.lookup_function_signatures("generated")
    ctx.body[:] = ast.quote("return " + str(int(bool(exists))))


@builder_macro
class MakeGenerated:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def build(self, ctx, args):
        ctx.emit_function("generated", [], types.int32, ast.quote("return 42"))
        ctx.replace_call("generated", MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


@builder_macro
class MakeExported:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        rec = ctx.emit_record("Exported", [("x", types.int32)], [])
        name = ctx.emit_function("exported_fn", [], types.int32,
                                 [ast.return_(ast.int_lit(7))])
        ctx.replace_call(name, MacroArgs())
        return rec
