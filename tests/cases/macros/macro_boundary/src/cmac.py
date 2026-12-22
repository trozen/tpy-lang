__tpy__ = {"mod": "macro"}
# Class macros over field defaults. What a macro saw is reported through a
# generated static method, so it lands in the program's output.
from tpyc.macro_api import ast, class_macro, function_macro, types

KEPT = {}
VIEWS = {}


def report(cls, name, *seen):
    text = " ".join(str(s) for s in seen)
    cls.add_method(ast.function(name, [], types.str, [ast.return_(ast.str_lit(text))],
                                is_staticmethod=True))


@class_macro
def keep(cls):
    KEPT[cls.name] = cls.fields[0].default_expr


@class_macro
def keep_deferred(cls):
    KEPT[cls.name] = cls.fields[0].default_expr
    cls.defer_until_macros_complete(lambda c: None)


@class_macro
def place(cls, *, source: str):
    cls.fields[0].set_default(KEPT[source])


@class_macro
def keep_inherited(cls):
    KEPT[cls.name] = cls.get_parent_fields()[0].default_expr


@class_macro
def clear(cls):
    cls.fields[0].clear_default()


@class_macro
def make_pair(cls):
    cls.fields[0].set_default(
        ast.call("Pair", [ast.name("VAL"), ast.name("VAL")]), is_factory=True)


@class_macro
def place_first_renamed(cls, *, source: str):
    """The first of the two names of the kept default edited."""
    d = ast.clone(KEPT[source])
    d.args[0].name = "OTHER"
    cls.fields[0].set_default(d)


@function_macro
def paste_default(ctx, *, source: str):
    ctx.body[:] = [ast.return_(ast.clone(KEPT[source]))]


@function_macro
def read_v_of(ctx, *, name: str):
    read = ctx.body[0].value
    read.obj, read.field = ast.name(name), "v"


@class_macro
def attach(cls):
    """dep.P's default as it was, with its name edited, and with a new node
    of the same spelling."""
    d = KEPT["P"]
    other, same = ast.clone(d), ast.clone(d)
    other.args[0].name = "OTHER"
    same.args[0] = ast.name("VAL")
    for f, e in zip(cls.fields, [d, other, same]):
        f.set_default(e)


@class_macro
def place_call_edited(cls, *, source: str):
    """Another argument in the kept call: its callee stays as given."""
    KEPT[source].args[0] = ast.int_lit(3)
    cls.fields[0].set_default(KEPT[source])


@class_macro
def place_member(cls, *, source: str, member: str, rebuilt: bool = False):
    """Another member of what the kept default starts with."""
    d = ast.clone(KEPT[source])
    if rebuilt:
        d = ast.field_access(d.obj, member)
    else:
        setattr(d, "method" if hasattr(d, "method") else "field", member)
    cls.fields[0].set_default(d)


@class_macro
def place_inherited(cls):
    cls.fields[0].set_default(cls.get_parent_fields()[0].default_expr)


@class_macro
def add_getter(cls, *, source: str, renamed: str = "", type_param: str = ""):
    """`get(p=<the kept default>)`, generic over `type_param`."""
    d = ast.clone(KEPT[source])
    if renamed:
        d.name = renamed
    head = f"get[{type_param}](self, t: {type_param}, " if type_param else "get(self, "
    cls.add_method(ast.quote_fun(f"def {head}p: int32 = D) -> int32:\n    return p",
                                 names={"D": d}))


@class_macro
def add_param(cls, *, source: str, member: str = ""):
    """`get(p=<the kept default>)` with `p` of the first field's type."""
    d = ast.clone(KEPT[source])
    if member:
        d.field = member
    typ, p = cls.fields[0].type.raw_type, ast.name("p")
    factory = cls.fields[0].type.name == "Item"
    cls.add_method(ast.function(
        "get", [("p", typ)], types.int32 if factory else typ,
        [ast.return_(ast.field_access(p, "v") if factory else p)],
        is_method=True, defaults=[d]))


@class_macro
def place_recalled(cls, *, source: str, name: str):
    """Another function, or method, called by the argument of the kept call."""
    d = ast.clone(KEPT[source])
    call = d.args[0]
    if hasattr(call, "method"):
        call.method = name
    else:
        call.func.name = name
    cls.fields[0].set_default(d)


@class_macro
def make_from(cls, *, source: str):
    cls.fields[0].set_default(ast.quote_expr(source), is_factory=True)


@class_macro
def make_generic(cls, *, name: str, module: str = ""):
    """The field's class over `name[int64](4)`, of `module` if given."""
    args = [ast.call("int32", [ast.int_lit(4)])]
    if module:
        made = ast.method_call(ast.name(module), name, args, type_args=[types.int64])
        item = ast.method_call(ast.name(module), "Item", [made])
    else:
        item = ast.call("Item", [ast.call(name, args, type_args=[types.int64])])
    cls.fields[0].set_default(item, is_factory=True)


@class_macro
def edit_kept(cls):
    KEPT["Late"].value = 89


@class_macro
def edit(cls):
    cls.fields[0].default_expr.value = 89


@class_macro
def edit_deferred(cls):
    def later(c):
        c.fields[0].default_expr.value = 89
    cls.defer_until_macros_complete(later)


@class_macro
def init_then_edit(cls):
    d = cls.fields[0].default_expr
    cls.add_method(ast.quote_fun("def __init__(self, x: int32 = D) -> None:\n    self.x = x",
                                 names={"D": d}))
    d.value = 89


@class_macro
def edit_parts(cls):
    text, rows, pair = (f.default_expr for f in cls.fields)
    text.parts[1].expr.value = 8
    rows.element_expr.right.value = 10
    # One node at both places of the default.
    pair.right = pair.left
    pair.left.value = 5


@class_macro
def to_methods(cls):
    """Moves the defaults no field may have into methods returning them."""
    for f, returned in ((cls.fields[0], types.str),
                        (cls.fields[1], types.own(cls.fields[1].type.raw_type))):
        body = [ast.return_(f.default_expr)]
        f.clear_default()
        cls.add_method(ast.function("make_" + f.name, [], returned, body, is_staticmethod=True))


@class_macro
def set_inherited_back(cls, *, how: str):
    view = cls.get_parent_fields()[0]
    if how == "refetched":
        view.set_default(cls.get_parent_fields()[0].default_expr)
    elif how == "cloned":
        view.set_default(ast.clone(view.default_expr))
    else:
        view.set_default(view.default_expr)


@class_macro
def copy_factory(cls):
    made = cls.get_parent_fields()[0].default_expr
    first, second, third = cls.fields
    first.set_default(made)
    second.set_default(first.default_expr)
    third.set_default(ast.clone(made))
    report(cls, "flags", *(f.is_factory_default for f in cls.fields))


@class_macro
def flag_on(cls):
    own, inherited = cls.fields
    own.set_default(own.default_expr, is_factory=True)
    inherited.set_default(cls.get_parent_fields()[0].default_expr, is_factory=True)


@class_macro
def flag_off(cls):
    seen = [f.is_factory_default for f in cls.fields]
    for f in cls.fields:
        f.set_default(f.default_expr, is_factory=False)
    report(cls, "flags", *seen, *(f.is_factory_default for f in cls.fields))


@class_macro
def share_then_replace(cls):
    a, b = cls.fields
    d = ast.int_lit(9)
    a.set_default(d)
    b.set_default(d)
    b.set_default(ast.int_lit(5))


@class_macro
def match_second(cls):
    cls.set_match_args(["b"])


@class_macro
def passes(cls):
    pass


@class_macro
def keep_views(cls):
    VIEWS[cls.name] = cls.fields


@class_macro
def list_views(cls, *, source: str):
    report(cls, "views", *(f.name for f in VIEWS[source]),
           VIEWS[source][0].default_expr.value)
