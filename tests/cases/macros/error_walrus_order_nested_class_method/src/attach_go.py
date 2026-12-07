__tpy__ = {"mod": "macro"}
from tpyc.macro_api import class_macro

SOURCE = """def go(self) -> None:
    _C__x = 1
    print((__x := 5), _C__x)
"""


@class_macro
def attach(cls):
    cls.add_method_from_source(SOURCE)
