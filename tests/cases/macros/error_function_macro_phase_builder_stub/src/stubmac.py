"""A builder that emits a regular class with a bodyless method."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, types)


@builder_macro
class Make:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        stub = ast.quote_fun("def value(self) -> int32:\n    ...")
        ctx.emit_record("Made", [("a", types.int32)], [stub])
        name = ctx.emit_function("made_marker", [], types.int32,
                                 [ast.return_(ast.int_lit(0))])
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
