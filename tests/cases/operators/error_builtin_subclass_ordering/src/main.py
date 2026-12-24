# `<=` of two values of one int subclass: refused, though CPython runs the
# `__le__` it inherits (BUGS.md#builtin-subclass-ordering-refused).
class UserId(int):
    pass


def within(uid: UserId, limit: UserId) -> bool:
    return uid <= limit  # tpyc: error(/Comparison '<=' on 'UserId': no '__le__' method/)


def main() -> None:
    print(within(UserId(1), UserId(2)))


main()
