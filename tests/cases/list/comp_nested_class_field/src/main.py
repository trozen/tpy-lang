# A field of a nested class's new object as the element of a comprehension: the
# class is reached by a dotted path, which is no storage the element borrows.
class Outer:
    class Inner:
        v: int

        def __init__(self, v: int) -> None:
            self.v = v


class User:
    def method(self) -> None:
        # method
        ys = [Outer.Inner(i).v for i in range(2)]
        print("method", ys)


def main() -> None:
    # local
    xs = [Outer.Inner(i).v for i in range(3)]
    print("local", xs)
    User().method()
    # dict value
    d = {i: Outer.Inner(i).v for i in range(2)}
    print("dict", d)
    # set
    print("set", len({Outer.Inner(i).v for i in range(2)}))


main()
# module-level statement
TOP = [Outer.Inner(i).v for i in range(2)]
print("module", TOP)
