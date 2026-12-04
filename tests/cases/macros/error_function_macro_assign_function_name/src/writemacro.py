"""A function macro that turns the call statement `print(a, b)` into the
assignment node `a = b` (`Assign`), the target keeping its own location."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import Assign, function_macro, FunctionMacroContext


@function_macro
def call_to_assign(ctx: FunctionMacroContext) -> None:
    call = ctx.body[-1]
    target, value = call.expr.args
    ctx.body[-1] = Assign(target=target, value=value, loc=call.loc)
