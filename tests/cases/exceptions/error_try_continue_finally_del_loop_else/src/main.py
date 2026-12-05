# A finally deleting x after a `continue` leaves the loop's `else` reading
# nothing (CPython: UnboundLocalError).


def f() -> None:
    x = 1
    del x
    for x in [9]:
        try:
            continue
        finally:
            del x
    else:
        print("else", x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f()
