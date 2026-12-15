"""Function macro annotating local `r` with the module's own class named
`Range`. Under CPython the decorator returns the function unchanged."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import FunctionMacroContext, function_macro


@function_macro
def annotate_range(ctx):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    ctx.annotate_local("r", ctx.lookup_imported_name("Range"))
