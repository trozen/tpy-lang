__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import call_macro


@call_macro
def sink_ref(ctx):
    return ctx.caller_ref("sink")
