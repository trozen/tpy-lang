"""Macros for the import-cycle case."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, ast, builder_macro, builder_terminal,
                            function_macro, types)


@function_macro
def swap(ctx):
    ctx.body[:] = reversed(ctx.body)


@function_macro
def enter_self(ctx):
    ctx.body[:] = ast.quote("return self.p")


@builder_macro
class MakeExported:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        ctx.emit_record("Exported", [("x", types.int32)], [])
        name = ctx.emit_function("exported_fn", [], types.int32,
                                 [ast.return_(ast.int_lit(7))])
        ctx.replace_call(name, MacroArgs())


@function_macro
def yield_pair(ctx):
    ctx.body[:] = ast.quote("yield 1\nyield 2")


@function_macro
def peek_iter_returns(ctx):
    # Reads the cycle peer's `__iter__` returns while expanding: a
    # generator's and a plain one's answer alike, at any phase.
    for rec in ("GenSeq", "PlainSeq"):
        ti = ctx.lookup_imported_name(rec)
        rt = ctx.get_method_return_type(ti, "__iter__")
        ctx.warning(f"peer {rec}.__iter__ returns {rt.name}")
