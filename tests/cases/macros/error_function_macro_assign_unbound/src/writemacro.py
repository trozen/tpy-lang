"""A function macro that writes `missing = 1` as an assignment node
(`ast.assign`) at the top of the body."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import function_macro, FunctionMacroContext, ast


@function_macro
def write_missing(ctx: FunctionMacroContext) -> None:
    ctx.body.insert(0, ast.assign(ast.name("missing"), ast.int_lit(1)))
