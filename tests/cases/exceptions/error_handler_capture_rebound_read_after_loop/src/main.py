# A loop body's `except ... as n` deletes `n` at the loop's exit though the body
# binds it again (BUGS.md#loop-exit-handler-capture-rebound-refused).


def risky(c: bool) -> None:
    if c:
        raise ValueError("boom")


def f() -> None:
    n = "start"
    for c in [False, True, False]:
        try:
            risky(c)
        except ValueError as n:
            print("caught", n)
        n = "rebound"
    print(n)  # tpyc: error(/variable 'n' may not be assigned at this point/)


f()
