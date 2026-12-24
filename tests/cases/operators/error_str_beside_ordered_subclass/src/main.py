# `str <= Plain`: refused, though CPython runs the `__ge__` Plain inherits
# (BUGS.md#builtin-subclass-ordering-refused).
class Plain(str):
    pass


def f(a: str, p: Plain) -> bool:
    return a <= p  # tpyc: error(/Comparison '<=' on 'Plain': no '__ge__' method/)


def main() -> None:
    print(f("b", Plain("a")))


main()
