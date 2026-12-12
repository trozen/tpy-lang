__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def sink_ref(ctx):
    return ctx.caller_ref("sink")


@call_macro
def composed_ref(ctx):
    """Expands to `sink_ref()`, which takes a caller reference."""
    return ast.method_call(ctx.module(), "sink_ref", [])
