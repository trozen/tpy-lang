# Interim refusal (CPython prints 3): a later head over a name an earlier head
# bound, read after a zero-trip loop (BUGS.md#head-first-loop-var-then-head-uninitialized).
def f(xs: list[int]) -> None:
    for v in [1, 2, 3]:
        pass
    for v in xs:
        pass
    print(v)  # tpyc: error(/may not be assigned/)


def main() -> None:
    f([])


main()
