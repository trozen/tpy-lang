# `int < S` for `class S(str)`: refused naming the missing method, though S
# inherits a `__gt__`, which takes no int.
class S(str):
    pass


def f(s: S, n: int) -> bool:
    return n < s  # tpyc: error(/Comparison '<' on 'S': no '__gt__' method/)


def main() -> None:
    print(f(S("a"), 1))


main()
