"""A class macro that adds a bodyless method."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import class_macro


@class_macro
def inject(cls):
    cls.add_method_from_source("def value(self) -> int32:\n    ...")
