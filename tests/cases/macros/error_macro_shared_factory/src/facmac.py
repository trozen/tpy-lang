__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, class_macro


@class_macro
def share(cls):
    a, b = cls.fields
    d = ast.call("Item", [])
    a.set_default(d, is_factory=True)
    b.set_default(d, is_factory=False)
