# The parent initializer spelled through a module alias is the parent call:
# `message` is initialized at it, before `code`.
import builtins as b
from tpy import int32, ReturnException


def mark(n: int32) -> int32:
    print("module alias: mark", n)
    return n


def text() -> str:
    print("module alias: text")
    return "module alias"


class ModuleAliased(Exception, ReturnException):
    code: int32
    message: str

    def __init__(self) -> None:
        b.Exception.__init__(self, text())
        self.code = mark(6)


def main() -> None:
    e = ModuleAliased()
    print("module alias:", e.code, str(e))
