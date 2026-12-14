__tpy__ = {"mod": "macro"}
# A class macro adding an async `__next__` built through `ast.function`,
# which reaches method registration without the parser's checks.
from tpyc.macro_api import ast, class_macro, types


@class_macro
def add_async_next(cls):
    f = ast.function("__next__", [], types.int32, ast.quote("return 1"),
                     is_method=True)
    f.is_async = True
    cls.add_method(f)
