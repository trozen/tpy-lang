__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro


@call_macro
def bump(ctx):
    ctx.get_record_fields("P")[0].set_default(ast.int_lit(89))
    return ast.int_lit(0)
