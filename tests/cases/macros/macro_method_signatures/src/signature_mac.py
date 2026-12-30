"""Macros asking for every version of a receiver's methods and comparing the
rendered list with the table below; a difference is a compile error. Under
CPython they hand the decorated function back."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (CallMacroContext, Expr, FunctionMacroContext,
                            Signature, ast, call_macro, function_macro)

# function -> parameter ("self" for the enclosing class) -> method -> its
# versions in order, None for "no answer".
EXPECTED = {
    "pairs": {"t": {
        # The compiler's pair, then the same pair written by hand.
        "at": ["(k: list[int32]) -> Item",
               "(k: readonly[list[int32]]) -> readonly[Item] readonly"],
        "hand": ["(k: list[int32]) -> Item",
                 "(k: readonly[list[int32]]) -> readonly[Item] readonly"],
        "no_such": None,
        "item": None}},
    "builtins": {
        "d": {"get": [
            "(key: str [pos]) -> int32 | None",
            "(key: str [pos]) -> int32 | None readonly",
            "(key: str [pos], default: int32 [pos]) -> int32 readonly"]},
        "xs": {"__getitem__": [
            "(index: int32) -> int32",
            "(index: int32) -> int32 readonly",
            "(index: basic_slice) -> Span[int32]",
            "(index: basic_slice) -> Span[readonly[int32]] readonly",
            "(index: slice) -> list[int32] readonly"]}},
    "inside": {"self": {"at": [
        "(k: list[T]) -> Item",
        "(k: readonly[list[T]]) -> readonly[Item] readonly"]}},
    "variants": {"v": {
        "pick": ["(k: int32) -> int32", "(k: str) -> str"],
        "stubbed": ["(k: int32) -> int32", "(k: str) -> int32"],
        # The parameters alike, only the receiver differs.
        "take": ["() -> int32", "() -> str consuming"]}},
    "receivers": {"v": {
        "stat": ["(a: int32) -> int32 static"],
        "made": ["(a: int32) -> int32 static class"]}},
    "parameters": {"v": {
        "kinds": ["(a: Item [pos], b: int32, c: int32 [kw], "
                  "d: int32 [kw] [default]) -> int32"],
        "star": ["(*xs: varargs[int32]) -> int32"],
        "options": ["(**o: Opts) -> int32"]}},
    "readonly_spellings": {"v": {
        # `@readonly` covers the parameters, `self: readonly[Self]` does not.
        "whole": ["(k: readonly[Item]) -> int32 readonly"],
        "only_self": ["(k: Item) -> int32 readonly"]}},
    "inherited": {"s": {
        # An `Own[T]` parameter reads as `T`.
        "__init__": ["(v: str, w: int32 [default]) -> None"],
        "echo": ["(a: str) -> str"],
        "keyed": ["(u: U) -> dict[U, list[str]]"],
        # The nearest declaration answers: a property hides the method, a
        # method the property.
        "data": None,
        "size": ["() -> int32"]}},
    "hidden": {
        "leaf": {"data": None, "size": ["() -> int32"]},
        "h": {"echo": None, "keyed": None, "data": ["() -> int32"]},
        "d": {"level": None, "turn": None},
        "n": {"echo": None}},
    # The subclass's set replaces the inherited method whole.
    "redefined": {"r": {
        "echo": ["(a: str) -> str", "(a: int32) -> int32"]}},
    "generated_marks": {
        "h": {"give": ["() -> Item", "() -> Item consuming"]},
        "f": {"reads": ["() -> int32 readonly"],
              "__len__": ["() -> int32 readonly"]}},
    "unanswered": {"r": {"__init__": None}, "o": {"give": None}},
}

MARKS = (("is_readonly", " readonly"), ("is_staticmethod", " static"),
         ("is_classmethod", " class"), ("is_consuming", " consuming"))


def _param(p) -> str:
    name, t = p
    star = "**" if p.is_kwargs else "*" if p.is_variadic else ""
    return (f"{star}{name}: {t.name}"
            + (" [pos]" if p.positional_only else "")
            + (" [kw]" if p.keyword_only else "")
            + (" [default]" if p.has_default else ""))


def _render(sig: Signature) -> str:
    return (f"({', '.join(_param(p) for p in sig.params)})"
            f" -> {sig.return_type.name}"
            + "".join(text for flag, text in MARKS if getattr(sig, flag)))


def _expect(ctx, receiver, method, want) -> None:
    versions = ctx.lookup_method_signatures(receiver, method)
    got = None if versions is None else [_render(v) for v in versions]
    if got != want:
        ctx.error(f"{method} of {receiver.name} is {got}, expected {want}")


@function_macro
def check_versions(ctx: FunctionMacroContext):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    for name, table in EXPECTED[ctx.function_name].items():
        receiver = ctx.self_type if name == "self" else dict(ctx.params)[name]
        for method, want in table.items():
            _expect(ctx, receiver, method, want)


@function_macro
def x_as_key(ctx: FunctionMacroContext):
    """Declares the local `x` at the type `echo` takes."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    [echo] = ctx.lookup_method_signatures(dict(ctx.params)["b"], "echo")
    ctx.annotate_local("x", echo.params[0].type)


@function_macro
def x_as_readonly_result(ctx: FunctionMacroContext):
    """Declares the local `x` at what the readonly version of `at` returns."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    [version] = [v for v in ctx.lookup_method_signatures(
        dict(ctx.params)["t"], "at") if v.is_readonly]
    ctx.annotate_local("x", version.return_type)


@call_macro
def version_count(ctx: CallMacroContext, method=None) -> Expr:
    """How many versions of `method` the enclosing definition's first
    parameter has."""
    if not isinstance(ctx, CallMacroContext):
        return 2
    _, receiver = ctx.first_param
    return ast.int_lit(
        len(ctx.lookup_method_signatures(receiver, method.expr.value)))
