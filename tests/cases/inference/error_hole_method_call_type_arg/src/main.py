# A `_` nested in a non-generic method's type argument is refused as at a
# generic method.
class C:
    def m(self, x: list[int]) -> int:
        return len(x)


def main() -> None:
    c = C()
    xs = [1, 2]
    print(c.m[list[_]](xs))  # tpyc: error(/'_' needs a value to deduce its type from, and a type nested in a call's type argument has none/)


main()
