"""A class macro installing a quoted nested def as the class's `__call__`."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, class_macro


@class_macro
def add_call(cls):
    # The quoted def is a nested def as written; installed, it is a method.
    body = ast.quote("def __call__() -> Iterator[int32]:\n"
                     "    return iter(range(3))")
    cls.add_method(body[0].func)
