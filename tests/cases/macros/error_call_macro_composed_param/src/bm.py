__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def first_tag(ctx):
    ref, _t = ctx.first_param
    return ast.field_access(ref, "tag")


@call_macro
def composed_param(ctx):
    """Expands to `first_tag()`, which refers to a caller parameter."""
    return ast.method_call(ctx.module(), "first_tag", [])
