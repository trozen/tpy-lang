"""A function macro that writes `cls = 3` as an assignment node
(`ast.assign`) at the top of the body."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import function_macro, FunctionMacroContext, ast


@function_macro
def write_cls(ctx: FunctionMacroContext) -> None:
    ctx.body.insert(0, ast.assign(ast.name("cls"), ast.int_lit(3)))
