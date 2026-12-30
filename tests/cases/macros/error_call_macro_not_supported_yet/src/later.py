__tpy__ = {"mod": "macro"}
from tpyc.macro_api import MacroNotSupportedYet, call_macro


@call_macro
def log(ctx, text, level):
    raise MacroNotSupportedYet("log() with a level")
