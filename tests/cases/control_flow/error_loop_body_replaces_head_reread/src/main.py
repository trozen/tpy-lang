# Interim refusal (CPython prints 3): a loop body store over a name a head bound
# first, read after a zero-trip loop (BUGS.md#head-first-loop-var-then-head-uninitialized).
def f(xs: list[int]) -> None:
    for v in [1, 2, 3]:
        pass
    for k in xs:
        v = k
    print(v)  # tpyc: error(/may not be assigned/)


def main() -> None:
    f([])


main()
