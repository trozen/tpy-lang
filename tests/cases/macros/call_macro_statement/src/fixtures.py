# What the case's modules share: the callee the macros expand to.
from tpy import ReturnException


class Neg(Exception, ReturnException):
    pass


def sink(msg: str) -> None:
    print(msg)
