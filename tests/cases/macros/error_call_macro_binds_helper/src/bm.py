__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def bind_helper(ctx):
    h = ctx.emit_function("bh", [], types.int32, [ast.return_(ast.int_lit(1))])
    return ast.list_comprehension(ast.int_lit(1), ast.comprehension_generator(
        h, ast.list_lit([ast.int_lit(1)])))
