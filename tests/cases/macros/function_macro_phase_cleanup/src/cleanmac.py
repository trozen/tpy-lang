"""Macros that add or remove raises and handlers in cleanup methods."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, class_macro, function_macro


@function_macro
def replace_body(ctx, *, source: str):
    ctx.body[:] = ast.quote(source)


@function_macro
def drop_first(ctx):
    del ctx.body[0]


@class_macro
def add_raising_del(cls):
    cls.add_method_from_source(
        "def __del__(self) -> None:\n    raise ValueError('in del')")


@class_macro
def add_del(cls):
    cls.add_method_from_source(
        "def __del__(self) -> None:\n    print('del paired')")
