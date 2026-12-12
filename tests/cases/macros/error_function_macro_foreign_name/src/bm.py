__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, function_macro

_kept: dict = {}


@function_macro
def mint(ctx):
    ctx.body.insert(0, ast.var_decl(ast.fresh_tmp("x"), None, ast.int_lit(1)))


@function_macro
def grab(ctx):
    """Keeps the generated name `mint` installed (this module's)."""
    _kept["tok"] = ctx.body[0].name


@function_macro
def reuse(ctx):
    """Writes the kept name into another module's function."""
    ctx.body.insert(0, ast.var_decl(_kept["tok"], None, ast.int_lit(1)))
