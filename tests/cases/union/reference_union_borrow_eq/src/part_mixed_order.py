# The read borrow and the mutable borrow of one reference union order as
# they compare: every ordering operator, either operand the read one.
from tpy import int32, readonly


class Cat:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __lt__(self, o: "Cat") -> bool:
        return self.n < o.n

    def __le__(self, o: "Cat") -> bool:
        return self.n <= o.n

    def __gt__(self, o: "Cat") -> bool:
        return self.n > o.n

    def __ge__(self, o: "Cat") -> bool:
        return self.n >= o.n


class Dog:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __lt__(self, o: "Dog") -> bool:
        return self.n < o.n

    def __le__(self, o: "Dog") -> bool:
        return self.n <= o.n

    def __gt__(self, o: "Dog") -> bool:
        return self.n > o.n

    def __ge__(self, o: "Dog") -> bool:
        return self.n >= o.n


type Pet = Cat | Dog


def ordered(a: readonly[Pet], b: Pet) -> str:
    # `b` is written, so it is the mutable borrow; `a` the read one.
    if isinstance(b, Dog):
        b.n += 1
    out = f"{a < b} {a <= b} {b > a} {b >= a}"  # tpyc: ok
    # A write through the mutable side after the compare reaches the
    # caller's object: neither operand is a copy.
    if isinstance(b, Cat):
        b.n += 10
    return out


def main() -> None:
    c = Cat(2)
    d = Dog(2)
    print("mixed order", ordered(Cat(1), c), ordered(Dog(3), d))
    print("mixed order after", c.n, d.n)
