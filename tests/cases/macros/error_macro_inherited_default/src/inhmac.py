__tpy__ = {"mod": "macro"}
from tpyc.macro_api import class_macro


@class_macro
def adjust(cls):
    cls.get_parent_fields()[0].default_expr.value = 89
