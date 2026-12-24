"""Macros asking a receiver's member types and comparing each answer, by its
type name, with the table below; a difference is a compile error. Under
CPython they hand the decorated function back."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (CallMacroContext, Expr, FunctionMacroContext,
                            ast, call_macro, function_macro)

ELEMENT = "<element>"

# function -> parameter ("self" for the enclosing class, else a name the
# module imports) -> asked -> answer.
# `m()` asks a method's return type, `f` a field's type, ELEMENT the type
# iterating yields; None is "no answer".
EXPECTED = {
    "subclass": {"b": {
        "items()": "list[int32]", "first()": "int32", "opt()": "int32 | None",
        "own()": "list[int32]", "data": "list[int32]", "val": "int32",
        ELEMENT: "int32"}},
    "size": {"self": {
        "items()": "list[T]", "val": "T", ELEMENT: "T"}},
    "own_param": {"b": {"keyed()": "dict[U_1, list[list[U]]]"}},
    "instance": {"b": {
        "keyed()": "dict[U, list[int32]]",
        "items()": "list[int32]", "first()": "int32", "opt()": "int32 | None",
        "own()": "list[int32]", "data": "list[int32]", "val": "int32",
        ELEMENT: "int32"}},
    "open_instance": {"b": {
        "items()": "list[list[T]]", "first()": "list[T]", "val": "list[T]",
        ELEMENT: "list[T]"}},
    "inside": {"self": {
        "items()": "list[A]", "first()": "A", "val": "A", "other": "T",
        ELEMENT: "A"}},
    "renamed": {"t": {"first()": "str", "val": "str", "other": "float"}},
    "sized": {"r": {"arr()": "Array[int32, 4]", "buf": "Array[int32, 4]"}},
    "sized_subclass": {
        "r": {"arr()": "Array[int32, 4]", "buf": "Array[int32, 4]"}},
    "sized_forwarded": {
        "r": {"arr()": "Array[int32, 4]", "buf": "Array[int32, 4]"}},
    "shadowed": {"n": {"val": "str", "base": "int32"}},
    "builtins": {
        # Several versions answer when they agree; an index and a slice of a
        # list do not.
        "xs": {"pop()": "int32", "__iter__()": "Iterator[int32]",
               "__getitem__()": None, ELEMENT: "int32"},
        "d": {"pop()": "int32", "get()": None, "__getitem__()": "int32",
              "values()": "dict_values[str, int32]", ELEMENT: "str"},
        "p": {"span()": "Span[int32]"}},
    "bare_builtin": {"Mapping": {ELEMENT: "K", "pop()": "V"}},
    "versions": {"v": {
        "same()": "int32", "differ()": None, "access()": None,
        "pair()": "Item", "accessor()": "Item"}},
    "unanswered": {
        "r": {"first()": None, "val": None},
        "b": {"no_such()": None, "no_such": None}},
}


def _ask(ctx, receiver, asked):
    if asked == ELEMENT:
        t = ctx.get_iterable_element_type(receiver)
    elif asked.endswith("()"):
        t = ctx.get_method_return_type(receiver, asked[:-2])
    else:
        t = ctx.get_field_type(receiver, asked)
    return t


def _expect(ctx, where, receiver, asked, want):
    t = _ask(ctx, receiver, asked)
    got = None if t is None else t.name
    if got != want:
        ctx.error(f"{where}: {asked} of {receiver.name} is {got}, "
                  f"expected {want}")


@function_macro
def check_members(ctx: FunctionMacroContext):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    receivers = dict(ctx.params)
    for name, table in EXPECTED[ctx.function_name].items():
        receiver = (ctx.self_type if name == "self"
                    else receivers.get(name) or ctx.lookup_imported_name(name))
        for asked, want in table.items():
            _expect(ctx, f"{ctx.function_name}({name})", receiver, asked, want)


@function_macro
def same_members(ctx: FunctionMacroContext):
    """Both parameters answer every question alike."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    (_, one), (_, two) = ctx.params
    for asked in ("items()", "first()", "opt()", "own()", "many()", "data",
                  "val", ELEMENT):
        want = _ask(ctx, one, asked)
        if want is None:
            ctx.error(f"{asked} of {one.name} has no answer")
        _expect(ctx, ctx.function_name, two, asked, want.name)
    # A tuple's own name spells its elements in an internal form.
    for t in (one, two):
        pair = [e.name for e in ctx.get_method_return_type(
            t, "pair").tuple_element_types]
        if pair != ["Item", "int32"]:
            ctx.error(f"pair() of {t.name} is {pair}")


@function_macro
def value_bound(ctx: FunctionMacroContext):
    """The enclosing class's `T` keeps its `ValueType` bound."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    for asked in ("peek()", "v", ELEMENT):
        if not _ask(ctx, ctx.self_type, asked).is_value_type:
            ctx.error(f"{asked} lost the bound of T")


@function_macro
def through_field(ctx: FunctionMacroContext):
    """A field's type, asked in turn, is the class the field names."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    holder = dict(ctx.params)["h"]
    item = ctx.get_field_type(holder, "item")
    if ctx.qualified_name(item) != "other.Item":
        ctx.error(f"item is {ctx.qualified_name(item)}")
    _expect(ctx, "h.item", item, "tag()", "str")
    _expect(ctx, "h.item", item, "code", "str")
    shelf = ctx.get_field_type(holder, "shelf")
    _expect(ctx, "h.shelf", shelf, "peek()", "int32")
    _expect(ctx, "h.shelf", shelf, "top", "int32")


@function_macro
def x_as_first(ctx: FunctionMacroContext):
    """Declares the local `x` at the type `first()` returns."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    b = dict(ctx.params)["b"]
    ctx.annotate_local("x", ctx.get_method_return_type(b, "first"))


@call_macro
def first_is(ctx: CallMacroContext, want=None) -> Expr:
    """Whether `first()` of the enclosing definition's first parameter
    returns the type named `want`."""
    if not isinstance(ctx, CallMacroContext):
        return True
    _, receiver = ctx.first_param
    _expect(ctx, "first_param", receiver, "first()", want.expr.value)
    return ast.bool_lit(True)
