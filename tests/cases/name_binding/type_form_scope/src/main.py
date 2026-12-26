# A class nested in another class, or an enum, named like a type form or a
# builtin: a subscripted form means it in that class's own body only. The bodies
# of its methods and the classes beside it read the module's name.
from enum import Enum
from typing import Callable, Optional
import part_alias_arms
import part_own_names


class Host:
    class tuple:
        n: int

        def __init__(self) -> None:
            self.n = 1

    class Optional(Enum):
        NONE = 0

    class Callable:
        pass

    # The classes beside them: field, `__init__`, method, return type.
    class Pair:
        pair: tuple[int, int]
        last: Optional[int]
        step: Callable[[int], int]

        def __init__(self, pair: tuple[int, int]) -> None:
            self.pair = pair
            self.last = None
            self.step = lambda n: n + 1

        def mark(self, seen: Optional[int]) -> tuple[int, int]:
            self.last = seen
            return self.pair

        # A class nested deeper.
        class Deep:
            def tail(self, pair: tuple[int, int]) -> int:
                return pair[1]

    # A bare name in the outer class's own signature is its nested class.
    def merge(self, boxes: list[tuple]) -> None:
        boxes[0].n += len(boxes)

    # method body, and the name as a type argument
    def total(self) -> int:
        pair: tuple[int, int] = (1, 2)
        pairs: list[tuple[int, int]] = [pair]
        pairs.append((3, 4))
        return pair[1] + pairs[1][0]

    # lambda and nested function
    def inner(self) -> int:
        step: Callable[[int], int] = lambda n: len(list[tuple[int, int]]()) + n

        def held(n: int) -> int:
            seen: Optional[int] = n if n > 0 else None
            return 0 if seen is None else seen

        return step(3) + held(4) + held(-1)

    # The nested class is read through its class.
    def nested(self) -> int:
        made = Host.tuple()
        made.n += 5
        return made.n


def main() -> None:
    host = Host()
    print("nested name, method body:", host.total())
    print("nested name, lambda and nested def:", host.inner())
    print("nested class through its class:", host.nested(), Host.Optional.NONE.name)
    beside = Host.Pair((1, 2))
    pair = beside.mark(7)
    print("class beside it:", pair, beside.last, beside.step(3))
    print("class nested deeper:", Host.Pair.Deep().tail(pair))
    box = Host.tuple()
    boxes = [box]
    host.merge(boxes)
    print("bare name in a signature:", boxes[0].n)
    part_alias_arms.main()
    part_own_names.main()


main()
