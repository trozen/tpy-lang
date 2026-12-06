# A nested def (and a lambda) that only READ self, in methods not declared
# @readonly: the snapshot pins both methods non-const and the lambda/nested-def
# captures spelling `this`.
from typing import Callable
from tpy import int32


def apply(f: Callable[[int32], int32], v: int32) -> int32:
    return f(v)


class C:
    n: int32

    def __init__(self) -> None:
        self.n = 42

    def peek(self, k: int32) -> int32:
        def get(x: int32) -> int32:
            return x + self.n

        return get(k)

    def scaled(self, k: int32) -> int32:
        return apply(lambda x: x * self.n, k)


def main() -> None:
    c = C()
    print(c.peek(8))
    print(c.scaled(2))


main()
