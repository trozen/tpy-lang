"""Macros for the constant-read sections: `is_binop` discards its argument
and answers whether it was an operator node; `report` warns, from a deferred
callback, the class constants it sees."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import TpyBinOp, ast, call_macro, class_macro


@call_macro
def is_binop(ctx, arg):
    return ast.int_lit(1 if isinstance(arg.expr, TpyBinOp) else 0)


@class_macro
def report(cls):
    def later(other):
        seen = [(k.name, k.is_final) for k in other.class_constants]
        other.warning("deferred class constants " + str(seen))
    cls.defer_until_macros_complete(later)
