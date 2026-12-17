"""Macros that add or remove a `yield`: generator-ness follows the body
as the last macro left it."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,
                            builder_terminal, class_macro, function_macro,
                            types)


@function_macro
def body_yield3(ctx):
    ctx.body[:] = ast.quote("yield 3")


@function_macro
def drop_yield(ctx):
    ctx.body[:] = [s for s in ctx.body if type(s).__name__ != "TpyYield"]


def _iterator_of_int32():
    return ast.quote_fun("def f() -> Iterator[int32]:\n    yield 0").return_type


@builder_macro
class MakeGen:
    def __init__(self, ctx, args):
        pass

    @builder_terminal
    def build(self, ctx, args):
        rt = _iterator_of_int32()
        name = ctx.fresh_module_name("emitted_gen")
        ctx.emit_function(name, [], rt, ast.quote("yield 1\nyield 2"))
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(rt)


    @builder_terminal
    def observe(self, ctx, args):
        # A macro reads whether a quoted def's body yields as it stands.
        gen = ast.quote_fun("def g() -> Iterator[int32]:\n    yield 0")
        plain = ast.quote_fun("def p() -> int32:\n    return 0")
        n = 10 * int(gen.written_body_yields) + int(plain.written_body_yields)
        name = ctx.fresh_module_name("observed")
        ctx.emit_function(name, [], plain.return_type, [ast.return_(ast.int_lit(n))])
        ctx.replace_call(name, MacroArgs())
        return TypeInfo.from_tpy_type(plain.return_type)


@class_macro
def add_items(cls):
    # `ast.function` builds the def from parts; its body decides.
    proto = ast.quote_fun("def items(self) -> Iterator[int32]:\n    yield 0")
    cls.add_method(ast.function(
        "items", proto.params, proto.return_type,
        ast.quote("yield self.a\nyield self.a + 1"), is_method=True))
    # The quoted spelling of the same.
    cls.add_method_from_source(
        "def tens(self) -> Iterator[int32]:\n    yield self.a * 10")


@class_macro
def add_plain_iter(cls):
    # `ast.function` left at its default (`is_method=False`): installed on
    # the class it is still the class's `__iter__`, which may hand out
    # another object's iterator without yielding.
    rt = ast.quote_fun("def f() -> Iterator[int32]:\n    yield 0").return_type
    cls.add_method(ast.function("__iter__", [], rt,
                                ast.quote("return iter(range(3))")))


@class_macro
def add_yield_iter(cls):
    # `ast.function` left at `is_method=False`, its body yielding through
    # `self`: installed on the class it is a method all the same.
    cls.add_method(ast.function("__iter__", [], _iterator_of_int32(),
                                ast.quote("yield self.n\nyield self.n + 1")))


@function_macro
def drop_nested_yield(ctx):
    for stmt in ctx.body:
        if type(stmt).__name__ == "TpyNestedDef":
            body = stmt.func.body
            body[:] = [s for s in body if type(s).__name__ != "TpyYield"]



@function_macro
def yield_x(ctx):
    ctx.body[:] = ast.quote("yield x\nyield x")


@class_macro
def add_defaulted(cls):
    # `ast.function` left at `is_method=False`: installed, a static and an
    # instance method, each with a written method's defaults.
    cls.add_method(ast.function(
        "scaled", [("x", types.int32)], types.int32,
        [ast.return_(ast.quote_expr("x * 2"))],
        is_staticmethod=True, defaults=[ast.quote_expr("3")]))
    cls.add_method(ast.function(
        "plus", [("d", types.int32)], types.int32,
        [ast.return_(ast.quote_expr("self.base + d"))],
        defaults=[ast.quote_expr("5")]))


# One def object, built once, which `add_shared` installs on every class it
# decorates.
_SHARED = ast.function("holds_i32", [], types.bool,
                       [ast.return_(ast.quote_expr("isinstance(self.v, int32)"))])


@class_macro
def add_shared(cls):
    cls.add_method(_SHARED)


@class_macro
def add_shared_late(cls):
    # The same def, installed by a deferred pass.
    cls.defer_until_macros_complete(lambda c: c.add_method(_SHARED))


@builder_macro
class MakeShared:
    def __init__(self, ctx, args):
        pass

    def _box(self, ctx, args, field_type):
        # A record whose method is the same def `add_shared` installs.
        rn = ctx.fresh_module_name("SharedBox")
        rt = ctx.emit_record(rn, [("v", field_type)], [_SHARED])
        fn = ctx.fresh_module_name("make_box")
        ctx.emit_function(fn, [("v", field_type)], rt.raw_type,
                          [ast.return_(ast.call(rn, [ast.name("v")]))])
        ctx.replace_call(fn, args)
        return rt

    @builder_terminal
    def int_box(self, ctx, args):
        return self._box(ctx, args, types.int32)

    @builder_terminal
    def str_box(self, ctx, args):
        return self._box(ctx, args, types.str)

    def _check(self, ctx, args, param_type):
        # A function whose body holds the same nested def `_INNER`.
        name = ctx.fresh_module_name("check")
        ctx.emit_function(name, [("x", param_type)], types.bool,
                          [_INNER] + ast.quote("return inner()"))
        ctx.replace_call(name, args)
        return TypeInfo.from_tpy_type(types.bool)

    @builder_terminal
    def check_int(self, ctx, args):
        return self._check(ctx, args, types.int32)

    @builder_terminal
    def check_str(self, ctx, args):
        return self._check(ctx, args, types.str)


# One nested def every emitted `check` function holds.
_INNER = ast.quote("def inner() -> bool:\n    return isinstance(x, int32)")[0]


# One quoted method, cached, that `add_pair_sum` installs in every module
# using it; its loop's unpacking holder is a name the compiler makes.
_PAIR_SUM = ast.quote_fun("""
def pair_sum(self, xs: list[tuple[int32, int32]]) -> int32:
    result: int32 = 0
    for a, b in xs:
        result += a + b
    return result
""")


@class_macro
def add_pair_sum(cls):
    cls.add_method(_PAIR_SUM)


@class_macro
def add_call(cls):
    # A quoted nested def, installed as the class's `__call__`.
    body = ast.quote("def __call__() -> int32:\n    return 40")
    cls.add_method(body[0].func)


_kept = []


@function_macro
def keep_nested(ctx):
    _kept.append(ctx.body[0])


@class_macro
def add_read(cls):
    # The implementation of the class's `read` overload, its default holding
    # the `V()` call analyzed in `chain.make_v`.
    arg = _kept[1].func.body[0].value
    m = ast.quote_fun("def read(self, n: tuple[int32, int32] = (ARG, 1)) -> int32:\n"
                      "    return n[0].n", names={"ARG": arg})
    m.params = list(cls._record.methods[0].params)
    cls.add_method(m)


@builder_macro
class MakeKept:
    def __init__(self, ctx, args):
        pass

    # Places the nested def `keep_nested` kept, analyzed in its own module,
    # in an emitted function of the builder's module.
    @builder_terminal
    def build(self, ctx, args):
        name = ctx.fresh_module_name("kept")
        ctx.emit_function(name, [], types.int32,
                          [_kept[0]] + ast.quote("return inner()"))
        ctx.replace_call(name, args)
        return TypeInfo.from_tpy_type(types.int32)


_DECLARED = (
    "@overload\ndef pick(self, n: int32) -> int32: ...",
    "@overload\ndef pick(self, n: str) -> str: ...",
    "def pick(self, n: int32 | str) -> int32 | str:\n    return n",
    "@auto_readonly\ndef both(self) -> int32:\n    return 12",
    "@dispatch\ndef twice(self, n: int32) -> int32:\n    return n * 2",
    "@dispatch\ndef twice(self, n: str) -> str:\n    return n + n",
)


@class_macro
def add_declared(cls):
    for text in _DECLARED:
        cls.add_method(ast.quote_fun(text))


@builder_macro
class MakeDeclared:
    def __init__(self, ctx, args):
        pass

    # The same declarations as a builder's record methods.
    @builder_terminal
    def build(self, ctx, args):
        rec = ctx.fresh_module_name("Declared")
        ctx.emit_record(rec, [], [ast.quote_fun(t) for t in _DECLARED])
        name = ctx.fresh_module_name("declared")
        ctx.emit_function(name, [], types.int32, ast.quote(
            f"r = {rec}()\nprint('builder_declared', r.pick(17), r.pick('ok'), r.both(), r.twice(4), r.twice('ab'))\nreturn 0"))
        ctx.replace_call(name, args)
        return TypeInfo.from_tpy_type(types.int32)
