# A loop body's handler deletes its `as err` name: after the loop `err` may be
# unbound although it was bound before the loop (CPython: UnboundLocalError).


def risky(c: bool) -> None:
    if c:
        raise ValueError("boom")


def f() -> None:
    err = "none"
    for c in [False, True, False]:
        try:
            risky(c)
        except ValueError as err:
            print("caught", err)
    print(err)  # tpyc: error(/variable 'err' may not be assigned at this point/)


f()
