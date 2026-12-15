# A tuple holding a list, bound in both arms of an `if` with a nested def after
# it, is refused at the element as the same `if` without the def is
# (BUGS.md#ptr-tuple-literal-element-rejects).


def main(c: bool) -> None:
    if c:
        t = (1, [2])
    else:
        t = (3, [4, 5])  # tpyc: error(/element 1 of the tuple/)

    def h() -> int:
        return 2
    print(t, h())


main(True)
