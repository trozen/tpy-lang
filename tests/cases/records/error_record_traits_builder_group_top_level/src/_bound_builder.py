"""A builder macro emitting a record that holds a source class `Raw`, with a
method whose parameter spells a bounded generic over the record itself."""
__tpy__ = {"mod": "macro"}

from tpyc.macro_api import (
    builder_macro, builder_method, builder_terminal,
    BuilderContext, MacroArgs, TypeInfo, types, ast,
)


def _finish(ctx: BuilderContext, entries: list) -> TypeInfo:
    record_type = ctx.emit_record(ctx.fresh_module_name("config"),
                                  [(name, types.str_view) for name, _ in entries])
    fn_name = ctx.fresh_module_name("build_config")
    body = [ast.return_(ast.call(record_type.raw_type.name,
                                 [ast.str_lit(value) for _, value in entries]))]
    ctx.emit_function(fn_name, [], record_type.raw_type, body)
    ctx.replace_call(fn_name, MacroArgs())
    return record_type


@builder_macro
class BoundConfig:
    """Emits a record holding `Raw` with a method whose parameter spells
    `Parcel[list[Wrap]]`."""
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries: list = []

    @builder_method
    def add(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries.append((ctx.positional_str(args, 0), ctx.positional_str(args, 1)))

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        sample = ctx.get_static_method_return_type(TypeInfo("Recipe"), "get").raw_type
        wrap = ctx.fresh_module_name("wrap")
        argtype = sample.with_inner_types((types.list(types.named(wrap)),))
        method = ast.function("take", [("x", argtype)], types.int32,
                              [ast.return_(ast.int_lit(0))], is_method=True)
        ctx.emit_record(wrap, [("raw", types.named("Raw"))], methods=[method])
        return _finish(ctx, self.entries)
