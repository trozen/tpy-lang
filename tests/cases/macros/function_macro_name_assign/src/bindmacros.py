"""Function macros that write a function's name bindings as assignment
nodes, the shape frontends and macros build: every binding of an `r_*`
name after its first one in its scope (a nested def's body included), and
every binding of a `g_*` name.
`to_assign` builds them with `ast.assign`, `to_raw_assign` constructs
`Assign(Name, v)` itself, `typed_by_macro` turns the first binding of a
`t_*` name into one and then annotates it int64, `sees_no_raw_assign`
stops the compile if its body still holds an `Assign(Name, v)`. Under
CPython each
decorator returns the function unchanged.
"""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (
    function_macro, FunctionMacroContext, ast, Assign, Name, VarDecl,
)


def _rewrite(stmts: list, seen: set, build) -> None:
    for i, stmt in enumerate(stmts):
        if isinstance(stmt, VarDecl) and stmt.init is not None:
            n = stmt.name
            if n.startswith("g_") or (n.startswith("r_") and n in seen):
                stmts[i] = build(n, stmt.init)
            seen.add(n)
            continue
        nested = getattr(stmt, "func", None)
        if nested is not None:
            # A nested def's body is a scope of its own.
            _rewrite(nested.body, set(), build)
            continue
        for sub in stmt.sub_bodies():
            _rewrite(sub, seen, build)


@function_macro
def to_assign(ctx):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    _rewrite(ctx.body, set(), lambda n, v: ast.assign(ast.name(n), v))


@function_macro
def to_raw_assign(ctx):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    _rewrite(ctx.body, set(), lambda n, v: Assign(target=Name(n), value=v))


@function_macro
def typed_by_macro(ctx):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    for i, stmt in enumerate(ctx.body):
        if isinstance(stmt, VarDecl) and stmt.name.startswith("t_"):
            ctx.body[i] = ast.assign(ast.name(stmt.name), stmt.init)
            ctx.annotate_local(stmt.name, ctx.resolve_type("int64"))


@function_macro
def sees_no_raw_assign(ctx):
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    for stmt in ctx.body:
        if isinstance(stmt, Assign) and isinstance(stmt.target, Name):
            ctx.error("an inner macro's Assign(Name, v) reached this macro")
