# A `break` out of a handler leaves through the handler's end, which deletes
# its `as n` name the body otherwise binds again (CPython: UnboundLocalError).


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
            break
        n = "rebound"
    print(n)  # tpyc: error(/variable 'n' may not be assigned at this point/)


f()
