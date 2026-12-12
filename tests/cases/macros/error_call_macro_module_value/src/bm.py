__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import call_macro


@call_macro
def module_value(ctx):
    return ctx.module()
