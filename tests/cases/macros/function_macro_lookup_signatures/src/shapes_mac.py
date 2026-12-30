"""Function macro reading each parameter's shape off
ctx.lookup_function_signatures; a wrong answer is a compile error."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (CallMacroContext, Expr, FunctionMacroContext,
                            SignatureParam, ast, call_macro, function_macro)

FLAGS = ("has_default", "keyword_only", "positional_only", "is_variadic",
         "is_kwargs")

# function -> (parameter, type, flags set) in order, and whether the function
# is readonly.
EXPECTED = {
    "kinds": ([("a", "Item", {"positional_only"}),
               ("b", "int32", {"has_default"}),
               ("xs", "varargs[int32]", {"is_variadic"}),
               ("k", "int32", {"keyword_only"}),
               ("d", "int32", {"keyword_only", "has_default"}),
               ("o", "Opts", {"is_kwargs"})], False),
    # The declaration covers the object parameter, not the number.
    "reads": ([("a", "readonly[Item]", set()), ("n", "int32", set())], True),
    "computes": ([("a", "readonly[Item]", set()),
                  ("n", "int32", set())], True),
    "numbers": ([("xs", "varargs[readonly[int32]]", {"is_variadic"})], True),
    "first_tuple": ([("t", "readonly[tuple[int32, readonly[Item]]]",
                      set())], True),
    "items": ([("xs", "varargs[readonly[Item]]", {"is_variadic"})], True),
    "applies": ([("f", "Callable[[int32], int32]", set())], True),
}


@function_macro
def check_shapes(ctx: FunctionMacroContext):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    for name, (params, readonly) in EXPECTED.items():
        [sig] = ctx.lookup_function_signatures(name)
        got = [(n, t.name, {f for f in FLAGS if getattr(p, f)})
               for p in sig.params for n, t in [p]]
        if got != params:
            ctx.error(f"parameters of {name} are {got}, expected {params}")
        if (sig.is_readonly, sig.is_staticmethod, sig.is_classmethod,
                sig.is_consuming) != (readonly, False, False, False):
            ctx.error(f"marks of {name} are wrong: {sig!r}")


@function_macro
def check_pair(ctx: FunctionMacroContext):
    """A parameter is the pair (name, type): its kind does not count when two
    are compared. A signature's marks do."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    [sig] = ctx.lookup_function_signatures("reads")
    a, n = sig.params
    name, t = a
    pair = (name, t)
    if not (a[0] == "a" and a[1] is t and a[-1] is t and len(a) == 2):
        ctx.error("a parameter does not index as a pair")
    if not (a == pair and pair == a and sig.params == (pair, tuple(n))
            and dict(sig.params)["a"] is t):
        ctx.error("a parameter does not compare as a pair")
    if a == n or a == ("a", n.type) or a == "a":
        ctx.error("a parameter equals a different one")
    if a != SignatureParam("a", t, has_default=True):
        ctx.error("parameter equality counts the flags")
    match a:
        case (n, matched) if n == "a" and matched is t:
            pass
        case _:
            ctx.error("a parameter does not match as a pair")
    [bare] = ctx.lookup_function_signatures("bare")
    [marked] = ctx.lookup_function_signatures("marked")
    if (bare.params, bare.return_type) != (marked.params, marked.return_type):
        ctx.error("bare and marked differ in more than a mark")
    if bare == marked:
        ctx.error("signature equality leaves the marks out")
    [again] = ctx.lookup_function_signatures("marked")
    if marked != again:
        ctx.error("a signature does not equal itself")


@call_macro
def same_first_param(ctx: CallMacroContext, name=None) -> Expr:
    """0, once `first_param` in the function `name` has the listed type."""
    if not isinstance(ctx, CallMacroContext):
        return 0
    _, own = ctx.first_param
    [sig] = ctx.lookup_function_signatures(name.expr.value)
    if own != sig.params[0].type:
        ctx.error(f"first_param is {own.name}, listed as "
                  f"{sig.params[0].type.name}")
    return ast.int_lit(0)
