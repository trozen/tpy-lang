"""Function macro: type-deduce string-literal bool locals.

A local introduced as `x = "true"/"false"` -- alone or as a target of a
tuple assignment `x, y = "true", "false"` -- is retyped as bool and its
initializer rewritten to a bool literal. Proves annotate_local +
replace_expr end-to-end.
"""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (
    function_macro, FunctionMacroContext, ast,
    VarDecl, StrLiteral, TupleUnpack, TupleLiteral,
)


def _is_bool_text(expr) -> bool:
    return isinstance(expr, StrLiteral) and expr.value in ("true", "false")


@function_macro
def bool_locals(ctx: FunctionMacroContext) -> None:
    # Reuse the function's declared bool return type as the target type; a
    # full resolver would resolve `bool` via the downstream slot.
    bool_t = ctx.return_type
    for stmt in list(ctx.body):
        if (isinstance(stmt, VarDecl) and stmt.type is None
                and _is_bool_text(stmt.init)):
            ctx.replace_expr(stmt.init, ast.bool_lit(stmt.init.value == "true"))
            ctx.annotate_local(stmt.name, bool_t)
        elif (isinstance(stmt, TupleUnpack)
                and isinstance(stmt.value, TupleLiteral)):
            for target, elt in zip(stmt.targets, list(stmt.value.elements)):
                if target is not None and _is_bool_text(elt):
                    ctx.replace_expr(elt, ast.bool_lit(elt.value == "true"))
                    ctx.annotate_local(target, bool_t)
