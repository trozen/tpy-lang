"""A declared type on a tuple target, then the literal replaced."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import TupleUnpack, ast, function_macro


def _first_unpack(stmts):
    return next(s for s in stmts if isinstance(s, TupleUnpack))


@function_macro
def annotate_first(ctx):
    # The first target of the first tuple assign gets the return type.
    stmt = _first_unpack(ctx.body)
    ctx.annotate_local(stmt.targets[0], ctx.return_type)


@function_macro
def unpack_from_call(ctx, *, callee: str):
    # The first tuple assign's literal becomes a call: `x, y = callee()`.
    _first_unpack(ctx.body).value = ast.call(callee)
