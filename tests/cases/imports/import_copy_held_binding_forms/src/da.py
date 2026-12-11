# `@dispatch` variants on both sides of the suspension are one declaration.
from tpy import dispatch


@dispatch
def f(x: int) -> str:
    return "int"


import db  # noqa: E402


@dispatch
def f(x: str) -> str:  # noqa: F811
    return "str"
