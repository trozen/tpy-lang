__tpy__ = {"mod": "macro"}
# Class and function macros using ast.fresh_tmp: a generated name is
# spelled when minted (a class macro's names a member at once). Each has a
# CPython fallback doing the same.
from tpyc.macro_api import (ClassInfo, FunctionMacroContext, ast,
                            class_macro, function_macro, types)


@class_macro
def attach(cls):
    """Adds a method named by a generated name and `go`, which calls it."""
    if not isinstance(cls, ClassInfo):
        cls.helper = lambda self: print("class member", 7)
        cls.go = lambda self: self.helper()
        return cls
    n = ast.fresh_tmp("helper")
    cls.add_method(ast.function(n, [], types.void, [ast.expr_stmt(ast.call(
        ast.name("print"), [ast.str_lit("class member"), ast.int_lit(7)]))],
        is_method=True))
    cls.add_method(ast.function("go", [], types.void, [ast.expr_stmt(
        ast.method_call(ast.name("self"), n, []))], is_method=True))


@class_macro
def add_get(cls):
    """Adds `get(p)`, its parameter and local generated names."""
    if not isinstance(cls, ClassInfo):
        cls.get = lambda self, p: p
        return cls
    p, v = ast.fresh_tmp("p"), ast.fresh_tmp("v")
    cls.add_method(ast.function("get", [(p, types.int32)], types.int32, [
        ast.var_decl(v, init=ast.name(p)), ast.return_(ast.name(v))],
        is_method=True))


_cached = None


@function_macro
def with_local(ctx):
    """`x = 41` with one generated name the macro keeps across functions of
    two modules: each module names it on its own."""
    global _cached
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    if _cached is None:
        _cached = ast.fresh_tmp("x")
    ctx.body.insert(0, ast.var_decl(_cached, None, ast.int_lit(41)))


_seeded = None


@class_macro
def seed_handle(cls):
    """Keeps a generated name a class macro made (spelled in its module)."""
    global _seeded
    if isinstance(cls, ClassInfo):
        _seeded = ast.fresh_tmp("temp")
    return cls


@function_macro
def use_seeded(ctx):
    """`temp = 41` with the class macro's name, in another module: named
    anew there, so the parameter spelled like it stays the parameter."""
    if not isinstance(ctx, FunctionMacroContext):
        return ctx
    ctx.body.insert(0, ast.var_decl(_seeded, None, ast.int_lit(41)))
