__tpy__ = {"mod": "macro"}
# Macros that hand one cached definition to several places, and macros that keep
# what a later one reads in this module.
from cmac import KEPT
from kmac import TEMPLATES
from tpyc.macro_api import (Assign, MacroArg, MacroArgs, TypeInfo, ast,
                            builder_macro, builder_terminal, call_macro,
                            class_macro, function_macro, resolver_macro, types)

# Built once, for every class, function and module they are placed in.
GET = ast.quote_fun("def get(self, n: int32 = VAL) -> int32:\n    return n")
SPELL = ast.return_(ast.call("spell", [ast.name("x")]))
IS_INT = ast.quote("def is_int() -> bool:\n    return isinstance(x, int32)")[0]
TOTAL = ast.quote("""\
def total() -> int32:
    out: int32 = 0
    for a, b in xs:
        out += a * b
    return out
return total()""")
SIZE = ast.quote("def size() -> int32:\n    return len(xs)")[0]
SENT = []
SENT_ARGS = []
WIDTHS = {}


@class_macro
def rebuild(cls):
    """A new node of the default's class over its fields."""
    d = cls.fields[0].default_expr
    cls.fields[0].set_default(type(d)(**vars(d)))


@function_macro
def add_size(ctx):
    """One def for two functions."""
    ctx.body[1:1] = [SIZE]


@function_macro
def keep_else(ctx):
    """The `if`'s own, empty, `else` body."""
    SENT.append(ctx.body[0].else_body)


@function_macro
def fill_else(ctx):
    SENT[0].append(ast.return_(ast.int_lit(89)))


@function_macro
def double_returned(ctx):
    """One node at two places."""
    e = ctx.body[0].value
    ctx.body[0].value = ast.binop(e, "+", e)


@function_macro
def assign_later(ctx):
    """`Assign(Name, v)` becomes a declaration: `x` as it is handed over, `y`
    as its type is set."""
    for name, width in ("x", 5), ("y", 8):
        s = Assign(ast.name(name), ast.int_lit(0))
        WIDTHS[name] = width
        ctx.body.insert(-1, s)
    ctx.annotate_local("y", TypeInfo.from_tpy_type(types.int32))


@function_macro
def fill_assigned(ctx):
    for s in ctx.body[1:-1]:
        s.init = ast.int_lit(WIDTHS[s.name])


@call_macro
def call_member(ctx, x):
    """A call of an attribute, which becomes a method call."""
    e = ast.call(ast.field_access(x.expr, "size"), [])
    return ast.method_call(ctx.module(), "node_kind", [e])


@call_macro
def node_kind(ctx, x):
    return ast.str_lit(type(x.expr).__name__)


@function_macro
def empty(ctx):
    ctx.body.clear()


@function_macro
def refill(ctx):
    ctx.body.append(ast.return_(ast.int_lit(17)))


@function_macro
def with_check(ctx):
    ctx.body[:] = [IS_INT, ast.return_(ast.call("is_int", []))]


@resolver_macro
def spell(ctx, x):
    return ctx.function("spell_" + x.type.name)


@function_macro
def with_spell(ctx):
    ctx.body[:] = [SPELL]


@function_macro
def with_total(ctx):
    ctx.body[:] = TOTAL


@class_macro
def add_get(cls):
    cls.add_method(GET)


@class_macro
def return_kept(cls):
    """The default another macro kept, in a method beside the field."""
    cls.add_method(ast.function("first", [], types.int32, [ast.return_(KEPT[cls.name])],
                                is_staticmethod=True))


@class_macro
def keep_wrapped(cls):
    """The part of `field(default=...)` that `@dataclass` makes the default."""
    KEPT[cls.name] = cls.fields[0].default_expr.kwargs["default"]


@class_macro
def set_both(cls):
    """One clone, set back on the inherited field and on an own one."""
    inherited = cls.get_parent_fields()[0]
    d = ast.clone(inherited.default_expr)
    inherited.set_default(d)
    cls.fields[0].set_default(d)


@builder_macro
class Send:
    """`finish(x, how)` calls a function with arguments of its own making."""

    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def finish(self, ctx, args):
        e, how = args.positional[0].expr, ctx.positional_str(args, 1)
        result = types.int32
        if how == "loop":
            name = ctx.fresh_module_name("total")
            pairs = types.list(types.tuple((types.int32, types.int32)))
            ctx.emit_function(name, [("xs", pairs)], types.int32, TOTAL[0].func.body)
            ctx.replace_call(name, MacroArgs([args.positional[0]]))
        elif how == "deep":
            # Inside the `1 + 2` a macro call in the argument expanded to.
            e.args[0].left.value = 7
            ctx.replace_call("as_text", MacroArgs([args.positional[0]]))
            result = types.str
        elif how == "keyword":
            for sent in SENT_ARGS:
                sent.value = 999
            SENT_ARGS.append(ast.int_lit(4))
            ctx.replace_call("scaled", MacroArgs([args.positional[0]],
                                                 {"by": MacroArg(SENT_ARGS[-1], None)}))
        elif how == "name":
            # A generated name a function macro made.
            ctx.replace_call("applied", MacroArgs([MacroArg(TEMPLATES["lambda"], None)]))
        else:
            # One lambda as both arguments, each of a type of its own.
            ctx.replace_call("both", MacroArgs([args.positional[0]] * 2))
        return TypeInfo.from_tpy_type(result)
