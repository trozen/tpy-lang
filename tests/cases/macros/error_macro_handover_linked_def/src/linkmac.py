__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, class_macro


@class_macro
def add_linked(cls):
    stub = ast.quote_fun("def declaration(self) -> int32:\n    return 17")
    method = ast.quote_fun("def get(self) -> int32:\n    return 17")
    # A link the compiler derives only from declarations, set by hand.
    method.overload_stub = stub
    cls.add_method(method)
