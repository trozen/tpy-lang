# `super` imported by name from the module that hands the builtins on.
from relay import super
from tpy import ReturnException


class Late(Exception, ReturnException):
    hint: str
    message: str

    def __init__(self, text: str) -> None:
        super().__init__(text)  # sets the class's own message, before `hint`
        self.hint = "in " + text


def main() -> None:
    e = Late("time")
    print("named relay:", e.hint)
