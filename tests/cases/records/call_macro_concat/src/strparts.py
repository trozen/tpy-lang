# The overload sets the concat macro names, one call per operand.
from tpy import String, StrView, dispatch


@dispatch
def part(s: str) -> StrView:
    return s


@dispatch
def part(s: String) -> StrView:
    return s


@dispatch
def part[T](x: T) -> String:
    return str(x)


@dispatch
def quoted(s: str) -> String:
    return "'" + s + "'"


@dispatch
def quoted(s: String) -> String:
    return "'" + s + "'"


@dispatch
def quoted[T](x: T) -> String:
    return str(x)
