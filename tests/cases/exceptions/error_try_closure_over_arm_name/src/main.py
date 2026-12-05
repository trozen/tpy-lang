# A nested def captures a name a handler and the else bind first: refused, as
# the `if` twin is (BUGS.md#nested-def-capture-branch-hoist-unlowered).


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def f(c: bool) -> None:
    try:  # tpyc: error(/hoist.no_form/)
        risky(c)
    except ValueError:
        y = 1
    else:
        y = 2

    def get() -> int:
        return y
    print(get())


f(True)
