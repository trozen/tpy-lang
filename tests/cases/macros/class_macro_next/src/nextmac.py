__tpy__ = {"mod": "macro"}
# Class macros adding a counting `__next__` through `ast.function`, with
# and without an explicit `error_return=`. Each has a CPython fallback
# doing the same.
from tpyc.macro_api import ClassInfo, ast, class_macro, types


def _step_body():
    return ast.quote(
        "if self.n >= self.limit:\n"
        "    raise StopIteration\n"
        "self.n += 1\n"
        "return self.n\n")


def _py_next(self):
    if self.n >= self.limit:
        raise StopIteration
    self.n += 1
    return self.n


@class_macro
def add_next(cls):
    if not isinstance(cls, ClassInfo):
        cls.__next__ = _py_next
        return cls
    cls.add_method(ast.function("__next__", [], types.int32, _step_body(),
                                is_method=True))


@class_macro
def add_next_declared(cls):
    if not isinstance(cls, ClassInfo):
        cls.__next__ = _py_next
        return cls
    cls.add_method(ast.function("__next__", [], types.int32, _step_body(),
                                is_method=True, error_return="StopIteration"))


def _py_next_done(self):
    if self.n >= self.limit:
        # `Done` of the decorated class's module (a macro module imports
        # no `sys`).
        raise type(self).__init__.__globals__["Done"]
    self.n += 1
    return self.n


@class_macro
def add_next_done(cls):
    if not isinstance(cls, ClassInfo):
        cls.__next__ = _py_next_done
        return cls
    body = ast.quote(
        "if self.n >= self.limit:\n"
        "    raise Done\n"
        "self.n += 1\n"
        "return self.n\n")
    cls.add_method(ast.function("__next__", [], types.int32, body,
                                is_method=True, error_return="Done"))
