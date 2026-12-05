# A finally reads a name only the try body binds, which an exception may skip
# (BUGS.md#region-entry-precision-refuses-safe-prefix).


def get_int() -> int:
    return 4


def f() -> None:
    try:
        x = get_int()
        print(x)
    finally:
        print("fin", x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f()
