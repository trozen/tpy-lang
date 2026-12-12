__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import call_macro

_kept: dict = {}


@call_macro
def kept_arg(ctx, a=None):
    """The argument syntax of an earlier call."""
    _kept.setdefault("a", a.expr)
    return _kept["a"]
