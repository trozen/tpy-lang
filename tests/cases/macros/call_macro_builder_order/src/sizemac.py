__tpy__ = {"mod": "macro"}
# A class macro whose added method calls a call macro its module reaches
# only through its macro_deps (`sizes` re-exports struct.calcsize).
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, class_macro, macro_deps, types)

macro_deps("sizes")


@class_macro
def with_size(cls):
    cls.add_method_from_source(
        "def size(self) -> int:\n    return sizes.calcsize('<ii')")


@builder_macro
class SizeOf:
    """Emits a function calling the call macro `sizes.calcsize`."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        name = ctx.fresh_module_name("size_of")
        ctx.emit_function(name, [], types.int32, ast.quote(
            "return sizes.calcsize('<iii')"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
