__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ClassInfo, class_macro


@class_macro
def tagged(cls):
    if not isinstance(cls, ClassInfo):
        cls.mark = lambda self: "marked"
        return cls
    cls.add_method_from_source("def mark(self) -> str:\n    return 'marked'\n")
