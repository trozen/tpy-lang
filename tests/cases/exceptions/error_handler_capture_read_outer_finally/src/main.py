# An outer finally reads a name a nested try's `except ... as x` deleted
# inside the outer region (CPython: UnboundLocalError).


def f() -> None:
    x = "before"
    try:
        try:
            raise ValueError("boom")
        except ValueError as x:
            print(x)
    finally:
        print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f()
