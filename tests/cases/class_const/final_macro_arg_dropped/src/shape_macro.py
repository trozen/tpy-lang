"""A call macro that discards its argument and answers whether it was an
operator node."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import call_macro, ast, TpyBinOp


@call_macro
def is_binop(ctx, arg):
    return ast.int_lit(1 if isinstance(arg.expr, TpyBinOp) else 0)
