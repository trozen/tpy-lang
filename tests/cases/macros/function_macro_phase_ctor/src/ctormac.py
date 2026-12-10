"""Macros that rewrite a constructor after its class's fields are built."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal,
                            class_macro, function_macro, types)


@function_macro
def swap(ctx):
    ctx.body[:] = reversed(ctx.body)


@function_macro
def swap_targets(ctx):
    # Same statement nodes, their targets exchanged.
    s0, s1 = ctx.body[0], ctx.body[1]
    s0.target.field, s1.target.field = s1.target.field, s0.target.field


@function_macro
def drop_first(ctx):
    del ctx.body[0]


@class_macro
def add_init(cls):
    cls.add_method_from_source(
        "def __init__(self) -> None:\n"
        "    self.b = mark('class_macro', 1)\n"
        "    self.a = mark('class_macro', 2)")


def _ctor(tag: str, reorder: bool):
    ctor = ast.quote_fun(
        "def __init__(self, n: int32) -> None:\n"
        f"    self.a = mark('{tag}', n)\n"
        f"    self.b = mark('{tag}', n + 1)")
    if reorder:
        ctor.pending_macros.append(("ctormac.swap", {}))
    return ctor


@builder_macro
class Make:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        fields = [("b", types.int32), ("a", types.int32)]
        ctx.emit_record("MadeWritten", fields, [_ctor("builder_written", False)])
        ctx.emit_record("MadeSwapped", list(reversed(fields)), [_ctor("builder_swapped", True)])
        name = ctx.emit_function("made_marker", [], types.int32,
                                 [ast.return_(ast.int_lit(0))])
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
