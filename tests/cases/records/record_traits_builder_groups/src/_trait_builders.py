"""Builder macros emitting records whose traits are solved as one group
when the builder expansion ends (tests/cases/records/*builder_group*)."""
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
    """Emits a record with a method whose parameter spells a bounded generic
    over the record itself (`Parcel[list[Wrap]]`, `Parcel[T: Copyable]`)."""
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries: list = []
        # The class whose static `get()` spells the bounded generic.
        self.recipe = ctx.positional_str(args, 0) if args.positional else "Recipe"

    @builder_method
    def add(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries.append((ctx.positional_str(args, 0), ctx.positional_str(args, 1)))

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        sample = ctx.get_static_method_return_type(TypeInfo(self.recipe), "get").raw_type
        wrap = ctx.fresh_module_name("wrap")
        argtype = sample.with_inner_types((types.list(types.named(wrap)),))
        method = ast.function("take", [("x", argtype)], types.int32,
                              [ast.return_(ast.int_lit(0))], is_method=True)
        ctx.emit_record(wrap, [("n", types.int32)], methods=[method])
        return _finish(ctx, self.entries)


@builder_macro
class NamedConfig:
    """Emits a record whose field names a source class by bare name
    (`types.named("Plain")`): the field is promoted before the solve."""
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries: list = []

    @builder_method
    def add(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries.append((ctx.positional_str(args, 0), ctx.positional_str(args, 1)))

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        bare = ctx.emit_record(ctx.fresh_module_name("bare"), [("p", types.named("Plain"))])
        ctx.emit_function("make_bare", [], bare.raw_type,
                          [ast.return_(ast.call(bare.raw_type.name,
                                                [ast.call("Plain", [])]))])
        return _finish(ctx, self.entries)


@builder_macro
class HolderConfig:
    """Emits, in its first `add`, a holder whose field names a record its
    terminal emits later, which holds a @nocopy `Res`, and a function
    copying the holder: the group spans the expansion's handlers."""
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries: list = []
        self.later = ""

    @builder_method
    def add(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries.append((ctx.positional_str(args, 0), ctx.positional_str(args, 1)))
        if not self.later:
            self.later = ctx.fresh_module_name("later")
            holder = ctx.emit_record(ctx.fresh_module_name("holder"),
                                     [("item", types.named(self.later))])
            ctx.emit_function("duplicate", [("x", holder.raw_type)], holder.raw_type,
                              [ast.return_(ast.call("copy", [ast.name("x")]))])

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        ctx.emit_record(self.later,
                        [("value", ctx.resolve_type_info(TypeInfo("Res")).raw_type)])
        return _finish(ctx, self.entries)


@builder_macro
class MarkerConfig:
    """Emits `Part`, then holders of it spelled through what `Marked.get()`
    and `Treed.get()` return: a Send marker kept over a class of the module
    (`Send[tuple[Plain, int32]]`, its argument replaced by the bare `Part`, promoted when the
    group ends) and a recursive alias over `Send[T]` (`Tree[Part]`, expanded
    when the holder's constructor is synthesized, inside the group)."""
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries: list = []

    @builder_method
    def add(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries.append((ctx.positional_str(args, 0), ctx.positional_str(args, 1)))

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        part = ctx.fresh_module_name("part")
        part_type = ctx.emit_record(part, [("v", types.int32)]).raw_type
        marked = ctx.get_static_method_return_type(TypeInfo("Marked"), "get").raw_type
        kept = marked.with_inner_types((types.named(part),))
        ctx.emit_record(ctx.fresh_module_name("marked"), [("m", kept)])
        treed = ctx.get_static_method_return_type(TypeInfo("Treed"), "get").raw_type
        tree = treed.with_inner_types((part_type,))
        ctx.emit_record(ctx.fresh_module_name("treed"), [("t", tree)])
        return _finish(ctx, self.entries)



@builder_macro
class StagedConfig:
    """Per kind, emits `EarlyRec` (one int field), or a holder of it and a
    function building one: a record an earlier expansion emitted, solved
    when that expansion ended, named by a later one."""
    def __init__(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.kind = ctx.positional_str(args, 0)
        self.entries: list = []

    @builder_method
    def add(self, ctx: BuilderContext, args: MacroArgs) -> None:
        self.entries.append((ctx.positional_str(args, 0), ctx.positional_str(args, 1)))

    @builder_terminal
    def build(self, ctx: BuilderContext, args: MacroArgs) -> TypeInfo:
        if self.kind == "early":
            ctx.emit_record("EarlyRec", [("a", types.int32)])
        else:
            early = ctx.resolve_type_info(TypeInfo("EarlyRec")).raw_type
            held = ctx.emit_record("LateHolder", [("e", early)])
            ctx.emit_function("make_late", [], held.raw_type,
                              [ast.return_(ast.call("LateHolder", [
                                  ast.call("EarlyRec", [ast.int_lit(7)])]))])
        return _finish(ctx, self.entries)
