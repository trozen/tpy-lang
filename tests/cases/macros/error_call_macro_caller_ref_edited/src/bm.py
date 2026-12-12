__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import call_macro


@call_macro
def edited_ref(ctx):
    ref = ctx.caller_ref("x")
    ref.name = "y"
    return ref
