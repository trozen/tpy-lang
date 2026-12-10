# A return exception whose parent initializer runs before its own field
# assignment initializes `message` at that call: the arguments' side effects
# run in source order, whichever field the class declares first, for a
# `super()` (also through a walrus) or `Exception.__init__` call.
import builtins
from builtins import Exception as Parent
from tpy import int32, ReturnException


def mark(tag: str, n: int32) -> int32:
    print(tag + ": mark", n)
    return n


def text(tag: str) -> str:
    print(tag + ": text")
    return tag


class CodeFirst(Exception, ReturnException):
    code: int32
    message: str

    # `code` is declared first, but `message` is initialized first.
    def __init__(self) -> None:
        super().__init__(text("code first"))
        self.code = mark("code first", 1)


class MessageFirst(Exception, ReturnException):
    message: str
    code: int32

    def __init__(self) -> None:
        super().__init__(text("message first"))
        self.code = mark("message first", 2)


class Unbound(Exception, ReturnException):
    code: int32
    message: str

    def __init__(self) -> None:
        Exception.__init__(self, text("unbound"))
        self.code = mark("unbound", 3)


class Qualified(Exception, ReturnException):
    code: int32
    message: str

    # Spelled through the module: the same parent call.
    def __init__(self) -> None:
        builtins.Exception.__init__(self, text("qualified"))
        self.code = mark("qualified", 4)


class Aliased(Exception, ReturnException):
    code: int32
    message: str

    # Spelled through an import alias: the same parent call.
    def __init__(self) -> None:
        Parent.__init__(self, text("aliased"))
        self.code = mark("aliased", 5)


class Walrus(Exception, ReturnException):
    message: str
    code: int32

    # Through a walrus receiver: the same parent call, so `message` is
    # initialized before `code`.
    def __init__(self) -> None:
        (base := super()).__init__(text("walrus"))
        self.code = mark("walrus", 6)


def main() -> None:
    e1 = CodeFirst()
    print("code first:", e1.code, str(e1))
    e2 = MessageFirst()
    print("message first:", e2.code, str(e2))
    e3 = Unbound()
    print("unbound:", e3.code, str(e3))
    e4 = Qualified()
    print("qualified:", e4.code, str(e4))
    e5 = Aliased()
    print("aliased:", e5.code, str(e5))
    e6 = Walrus()
    print("walrus:", e6.code, str(e6))
