# `Base[args].method(self)`: the brackets are the class's type arguments, an
# integer one included, and none of the method's.
class Buf[T, N: int]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def put(self, x: T) -> int:
        self.items.append(x)  # tpyc: warning(/may copy T into owned storage/)
        return len(self.items)

    def same[U](self, x: U) -> U:
        return x


class Ints(Buf[int, 3]):
    def __init__(self) -> None:
        super().__init__()

    def add(self, x: int) -> int:
        # A method.
        return Buf[int, 3].put(self, x) * 10

    def word(self) -> str:
        # A generic method infers its own parameter.
        return Buf[int, 3].same(self, "w")


class Sub[M: int](Buf[str, M]):
    def add(self, x: str) -> int:
        # The subclass's integer parameter.
        return Buf[str, M].put(self, x) * 100


def main() -> None:
    a = Ints()
    print("method", a.add(4), a.add(5), a.items)
    print("generic", a.word())
    b = Sub[2]()
    print("param", b.add("x"), b.items)


main()
