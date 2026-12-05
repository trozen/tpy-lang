# A head over a name a suppressing `with` bound leaves it unassigned after the
# loop, though CPython prints 20 (BUGS.md#loop-head-rebind-read-after-refused).


class Quiet:
    def __enter__(self) -> int:
        return 0

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> bool:
        return True


def f() -> int:
    with Quiet():
        x = 1
    for x in [10, 20]:
        pass
    return x  # tpyc: error(/variable 'x' may not be assigned at this point/)


print(f())
