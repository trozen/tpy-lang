"""A builder whose terminal emits a function that calls the builder again,
so expansion never settles."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import MacroArgs, ast, builder_macro, builder_terminal, types


@builder_macro
class Make:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def step(self, ctx, args):
        name = "step_" + ctx.function_being_traced
        more = ast.quote("b = Make()\nx = b.step()\nreturn x")
        more[0].init.resolved_import = ("roundmac", "Make")
        ctx.emit_function(name, [], types.int32, more)
        ctx.replace_call(name, MacroArgs())
