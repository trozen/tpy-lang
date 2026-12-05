# A `continue` out of `except ... as x` retires the capture on its way to the
# loop head, so the loop's `else` may not read x (CPython: UnboundLocalError).


def f() -> None:
    for i in [9]:
        x = i
        try:
            raise ValueError("boom")
        except ValueError as x:  # without `as x` the else read compiles
            continue
    else:
        print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f()
