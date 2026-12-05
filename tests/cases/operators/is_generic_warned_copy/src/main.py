# A method binding the class's open `T` result to a name, then `r is v`: at
# `T = Node` both borrow the shelf's element (True, as CPython); at
# `T = Own[Node]` the result and the owned parameter are copies (both warned),
# so the answer is False where CPython says True -- hence no CPython run.
from tpy import Own, ReferenceType, int32


class Node:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Shelf[T: ReferenceType]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def put(self, v: Own[T]) -> None:
        self.items.append(v)

    def first(self) -> T:
        return self.items[0]

    # the open `T` result bound to a name first, then compared
    def first_is(self, v: T) -> bool:
        r = self.first()
        return r is v  # tpyc: ok


def main() -> None:
    a = Shelf[Node]()
    a.put(Node(1))
    print("borrowed:", a.first_is(a.items[0]))
    o = Shelf[Own[Node]]()  # tpyc: warning(/copies Node into owned storage in 'Shelf.first'/)
    o.put(Node(2))
    print("owned:", o.first_is(o.items[0]))  # tpyc: warning(/copies Node into owned storage/)


main()
