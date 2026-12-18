# del of a borrowed name in a method, a closure and a with body; module-level
# globals of the entry module are covered in main.py's driver.
from fixtures import Box


class Ctx:
    b: Box

    def __init__(self) -> None:
        self.b = Box(3)

    def __enter__(self) -> Box:
        return self.b

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


# context-manager body: the with target refers to the manager's box
def with_target(c: Ctx) -> None:
    with c as b:
        b.v += 1
        del b  # tpyc: ok
    print("with_target", c.b.v)


class Holder:
    ps: list[tuple[Box, int]]

    def __init__(self) -> None:
        self.ps = [(Box(7), 1)]

    # method: an unpack of a field element
    def method(self) -> None:
        a, n = self.ps[0]
        a.v += 1
        del a  # tpyc: ok
        print("method", self.ps[0][0].v, n)


# closure: a for target inside a nested function
def closure(bs: list[Box]) -> None:
    def inner() -> None:
        for b in bs:
            b.v += 1
            del b  # tpyc: ok
    inner()
    print("closure", bs[0].v)


def main() -> None:
    with_target(Ctx())
    Holder().method()
    closure([Box(11)])
