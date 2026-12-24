# Comparisons beside a strict subclass, with the operands in either order:
# the shapes whose result does not hang on which operand Python asks first.
import part_builtin


class V:
    n: int

    def __init__(self, n: int):
        self.n = n

    def __lt__(self, o: "V") -> bool:
        return self.n < o.n

    def __gt__(self, o: "V") -> bool:
        return self.n > o.n

    # Not the reflection of `__ge__` for equal values.
    def __le__(self, o: "V") -> bool:
        return self.n <= o.n

    def __ge__(self, o: "V") -> bool:
        return self.n > o.n


class W(V):
    pass


top = W(1) < V(2)  # module-level statement
print("module", top)


def left_subclass(a: V, b: W) -> None:
    lt = b < a  # the left operand is the subclass: its own __lt__
    print("left", lt)


def same_class(a: V, a2: V) -> None:
    lt = a < a2
    print("same", lt)


def declared_wider(a: V, b: W) -> bool:
    # `a` is a W at the call: both objects have one class, so the left one's
    # __le__ answers whatever the declared classes say.
    return a <= b


def main() -> None:
    left_subclass(V(2), W(1))
    same_class(V(1), V(2))
    w = W(1)
    print("declared wider", declared_wider(w, w))
    part_builtin.main()


main()
