"""Macros and builders whose output other code reads."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, call_macro, function_macro,
                            types)


@function_macro
def replace_body(ctx, *, source: str):
    ctx.body[:] = ast.quote(source)


@function_macro
def saw_generated(ctx):
    exists = ctx.lookup_function_signatures("generated")
    ctx.body[:] = ast.quote("return " + str(int(bool(exists))))


@builder_macro
class MakeGenerated:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def build(self, ctx, args):
        ctx.emit_function("generated", [], types.int32, ast.quote("return 42"))
        ctx.replace_call("generated", MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


@builder_macro
class MakeWork:
    """Emits `work(x) -> x` whose parameter is a generated name."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        p = ast.fresh_tmp("x")
        name = ctx.fresh_module_name("work")
        ctx.emit_function(name, [(p, types.int32)], types.int32,
                          [ast.return_(ast.name(p))])
        ctx.replace_call(name, args)
        return TypeInfo.from_tpy_type(types.int32)


@builder_macro
class MakeNamed:
    """Emits a record whose field and a function whose name are generated
    names, spelled before they register."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        ctx.emit_record("Gen", [(ast.fresh_tmp("x"), types.int32)], [])
        name = ctx.emit_function(ast.fresh_tmp("generated"), [], types.int32,
                                 [ast.return_(ast.int_lit(7))])
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


@builder_macro
class MakeExported:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        rec = ctx.emit_record("Exported", [("x", types.int32)], [])
        name = ctx.emit_function("exported_fn", [], types.int32,
                                 [ast.return_(ast.int_lit(7))])
        ctx.replace_call(name, MacroArgs())
        return rec


@builder_macro
class MakeSwap:
    """Emits a function whose quoted body swaps two locals."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        body = ast.quote("a = 1\nb = 2\na, b = b, a\nreturn a * 10 + b")
        name = ctx.emit_function("swapped", [], types.int32, body)
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


@call_macro
def read_value(ctx):
    """A helper named `x_1`, spelled `__tpy_m_x_1`."""
    f = ctx.emit_function("x_1", [], types.int32, [ast.return_(ast.int_lit(5))])
    return ast.call(f)


@builder_macro
class MakeTmpFn:
    """Emits a function named by `ast.fresh_tmp("tpy_m_x")`: a builder's
    temporary comes from the module's allocator, apart from a helper's."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def end(self, ctx, args):
        n = ast.fresh_tmp("tpy_m_x")
        f = ctx.emit_function(n, [], types.int32, [ast.return_(ast.int_lit(9))])
        ctx.replace_call(f, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)
