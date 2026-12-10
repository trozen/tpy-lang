"""A class macro that adds a malformed `__del__`."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import class_macro


@class_macro
def add_del(cls):
    cls.add_method_from_source(
        "def __del__(self, x: int32) -> None:\n    pass")
