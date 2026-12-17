# Interim refusal (CPython prints a / b): a head in each if arm, read after
# the if (BUGS.md#head-first-loop-var-then-head-uninitialized).
def f(c: bool) -> None:
    if c:
        for s in ["a"]:
            pass
    else:
        for s in ["b"]:
            pass
    print(s)  # tpyc: error(/may not be assigned/)


def main() -> None:
    f(True)
    f(False)


main()
