__tpy__ = {"mod": "macro"}
# The macro this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def count(ctx):
    """Counts in a global of the caller."""
    return ast.block(ast.quote("global calls\ncalls = 1"))
