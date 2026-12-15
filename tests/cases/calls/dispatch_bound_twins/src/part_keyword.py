# Bodyless variants of one @dispatch group selected by keyword: each call
# names the overload it selected, even where two of them are instantiated
# at the same argument types.
from tpy import dispatch, int32, pure
from tpy.extern import cpp_template


@dispatch
@pure
@cpp_template("({0} + 1)")
def echo[T](generic: T) -> int32: ...


# A transient stub, where its generic sibling is pure: the two summarize
# apart, so one callee standing for both would not be covered.
@dispatch
@cpp_template("({0} + 2)", transient=True)
def echo(concrete: int32) -> int32: ...


# Both calls take an int32: two overloads of one name, each covered by MIR.
def both(n: int32) -> int32:  # tpyc: mir(covered)
    return echo(generic=n) + echo(concrete=n)  # tpyc: ok


def main() -> None:
    # A keyword selects the generic overload.
    print("keyword", echo(generic=10))  # tpyc: ok
    print("keyword both", both(10))
