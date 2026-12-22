__tpy__ = {"mod": "macro"}
from tpyc.macro_api import MacroError, function_macro


@function_macro
def mark(ctx):
    d = ctx.body[0].value
    # A field of the node may be set.
    d.value = 8
    try:
        d.note = "mine"
    except MacroError as e:
        ctx.warning(str(e))
    d.vlaue = 89
