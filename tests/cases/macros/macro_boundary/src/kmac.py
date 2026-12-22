__tpy__ = {"mod": "macro"}
# Call, resolver, builder and function macros.
from tpyc.macro_api import (MacroArg, MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, call_macro, function_macro,
                            resolver_macro, types)

KEPT = []
SENT = []
TEMPLATES = {}


def spoil_kept():
    """Edits every body kept so far; one spoiled before starts with its last
    statement."""
    for body in KEPT:
        for s in body:
            if hasattr(s, "init"):
                s.init = ast.int_lit(999)
        body.reverse()


@call_macro
def one_item(ctx):
    return ast.list_lit([ast.int_lit(6)])


def is_call(arg):
    return type(arg.expr).__name__ in ("TpyCall", "TpyMethodCall")


@call_macro
def unit(ctx):
    return ast.int_lit(6)


@call_macro
def sum_1_2(ctx):
    return ast.binop(ast.int_lit(1), "+", ast.int_lit(2))


@call_macro
def returned(ctx, x):
    """Its argument; one returned before is edited too late."""
    for sent in SENT:
        sent.value = 999
    SENT.append(x.expr)
    return x.expr


@call_macro
def same(ctx, x):
    return x.expr


@call_macro
def bumped(ctx, x):
    x.expr.value += 1
    return x.expr


@call_macro
def wrap(ctx, x):
    return ast.method_call(ctx.module(), "classify", [x.expr, ast.int_lit(2)])


@call_macro
def pack(ctx, x):
    return ast.method_call(ctx.module(), "shape", [x.expr, ast.int_lit(5)])


@call_macro
def field_default(ctx):
    """A field's default with another value, placed at the call."""
    d = ctx.get_record_fields("Row")[0].default_expr
    d.value = 89
    return d


@call_macro
def retext(ctx, text):
    text.as_fstring()[1][0].expr.value = 8
    return text.expr


@call_macro
def unroll(ctx, fn, n):
    """`fn`'s body, `i * <literal>`, at i = 0 .. n-1, summed."""
    out = ast.int_lit(0)
    for k in range(n.expr.value):
        step = ast.clone(fn.expr.body)
        step.left = ast.int_lit(k)
        out = ast.binop(out, "+", step)
    return out


@call_macro
def recall(ctx, call):
    """The pasted call, its callee and argument replaced."""
    c = ast.clone(call.expr)
    c.func = ctx.caller_ref("tripled")
    c.args[0].value = 6
    return c


@resolver_macro
def classify(ctx, x, n):
    name = "as_call" if is_call(x) else "as_literal"
    if type(n.expr).__name__ == "TpyIntLiteral":
        n.expr.value = 77
    return ctx.function(name)


@resolver_macro
def select(ctx, v):
    field = type(v.expr).__name__ == "TpyFieldAccess"
    return ctx.function("from_property" if field else "from_other")


@resolver_macro
def shape(ctx, *vs):
    return ctx.function("_".join(["shape"] + ["call" if is_call(v) else "lit"
                                              for v in vs]))


@resolver_macro(metadata=("tag",))
def tagged(ctx, x):
    """Spoils what it was handed: the next run gets it fresh."""
    tag = "spent" if x.expr.name == "spent" else ctx.metadata["tag"]
    ctx.metadata["tag"] = "spent"
    x.expr.name = "spent"
    return ctx.function("tag_" + tag)


@resolver_macro(metadata=("tag", "tag"))
def twice_tagged(ctx, x):
    return ctx.function("tag_seven" if x.expr.value == 7 else "tag_other")


@resolver_macro
def argument(ctx, x):
    """Picks by the value of the literal it is handed."""
    return ctx.function(f"argument_{x.expr.value}")


@resolver_macro
def add(ctx, x):
    """Picks by the code alone: a list literal has no type yet."""
    is_list = type(x.expr).__name__ == "TpyArrayLiteral"
    return ctx.function("add_all" if is_list else "add_one")


@builder_macro
class Emit:
    """Emits the statements `keep_handle` kept, in a function and a method."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        body = TEMPLATES["handle"]
        read = ast.function("read", [], types.int32, body, is_method=True)
        made = ctx.emit_record(ctx.fresh_module_name("rec"), [], [read])
        func = ctx.fresh_module_name("emit")
        ctx.emit_function(func, [], types.int32, body)
        total = ast.binop(ast.call(func, []), "+",
                          ast.method_call(ast.call(made.name, []), "read", []))
        name = ctx.fresh_module_name("total")
        ctx.emit_function(name, [], types.int32, [ast.return_(total)])
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.int32)


@builder_macro
class Plan:
    """`finish(call, how)` returns the resolver call it is given from a
    function it emits, changed as `how` says."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        e, how = args.positional[0].expr, ctx.positional_str(args, 1)
        if how == "classify" or how == "same":
            # The macro call is the builder's own.
            given = [MacroArg(e, None)]
            # An argument handed over before stays as it was then.
            for sent in SENT:
                sent.value = 999
            if how == "classify":
                SENT.append(ast.int_lit(2))
                given.append(MacroArg(SENT[-1], None))
            ctx.replace_call(how, MacroArgs(given))
            return TypeInfo.from_tpy_type(types.str)
        if how == "edit":
            e.args[1] = ast.int_lit(9)
        elif how == "edit operand":
            e.args[0].value = 7
        elif how == "extend":
            e.args.append(ast.int_lit(3))
        elif how == "reorder":
            e.args.reverse()
        elif how == "clone":
            e = ast.clone(e)
            e.args[1] = ast.int_lit(9)
        elif how == "extract":
            # The operand in a call of its own, beside an edited sibling.
            e = ast.call("classify", [e.args[0], ast.int_lit(4)])
        name = ctx.fresh_module_name("plan")
        ctx.emit_function(name, [], types.str, [ast.return_(e)])
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(types.str)


@function_macro
def template(ctx):
    TEMPLATES[ctx.function_name] = [ast.clone(s) for s in ctx.body]


@function_macro
def keep_handle(ctx):
    """Keeps statements, and a lambda, binding a name only this macro could
    make."""
    h = ast.fresh_tmp("kept")
    TEMPLATES["lambda"] = ast.lambda_([h], ast.binop(ast.name(h), "+", ast.int_lit(2)))
    TEMPLATES["handle"] = ast.quote("T = 5\nreturn T", names={"T": h})


@function_macro
def paste(ctx, *, of: str):
    ctx.body[:] = [*TEMPLATES[of], *ctx.body]


@function_macro
def keep(ctx):
    KEPT.append(ctx.body)


@function_macro
def poke(ctx):
    spoil_kept()


@function_macro
def by_type(ctx):
    """Adds 10 to the first local when it is an int32, keeps the body, and
    edits every body kept before."""
    first = ctx.body[0]
    if first.type == types.int32:
        first.init = ast.binop(first.init, "+", ast.int_lit(10))
    spoil_kept()
    KEPT.append(ctx.body)


@function_macro
def unchanged(ctx):
    pass
