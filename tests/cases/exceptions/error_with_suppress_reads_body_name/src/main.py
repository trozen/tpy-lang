# A name only a suppressing `with` body binds is read after the block
# (BUGS.md#region-entry-precision-refuses-safe-prefix).


class Quiet:
    def __enter__(self) -> None:
        pass

    def __exit__(self, a, b, c) -> bool:
        return True


def mk(n: int) -> int:
    if n < 0:
        raise ValueError("neg")
    return n


def f(n: int) -> None:
    with Quiet():
        z = mk(n)
    print(z)  # tpyc: error(/variable 'z' may not be assigned at this point/)


f(1)
