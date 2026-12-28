# An `int` past a float's range raises OverflowError wherever it is converted
# to a float, and the largest one that fits still converts.
import math
from tpy import float32


def scale(n: int, x: float) -> float:
    return n * x


def half(x: float) -> float:
    return x / 2.0


def user_argument(n: int) -> None:
    try:
        x = half(n)
        print("user argument", x)
    except OverflowError as e:
        print("user argument", e)


def explicit(n: int) -> None:
    try:
        x = float(n)
        print("explicit", x)
    except OverflowError as e:
        print("explicit", e)


def negative(n: int) -> None:
    try:
        x = float(-n)
        print("negative", x)
    except OverflowError as e:
        print("negative", e)


def narrow(n: int) -> None:
    try:
        x = float32(n)
        print("float32", x)
    except OverflowError as e:
        print("float32", e)


def operand(n: int) -> None:
    try:
        x = scale(n, 0.5)
        print("operand", x)
    except OverflowError as e:
        print("operand", e)


def reflected(n: int) -> None:
    try:
        x = 1.0 / n
        print("reflected", x)
    except OverflowError as e:
        print("reflected", e)


def augmented(n: int) -> None:
    x = 1.5
    try:
        x += n
        print("augmented", x)
    except OverflowError as e:
        print("augmented", e, x)


def library_argument(n: int) -> None:
    try:
        x = math.sqrt(n)
        print("argument", x)
    except OverflowError as e:
        print("argument", e)


def summed(n: int) -> None:
    try:
        x = sum([n, n], 0.5)
        print("sum", x)
    except OverflowError as e:
        print("sum", e)


# CPython keeps the int in a slot declared float and raises at the
# multiplication; TPy raises at the store. The message is the same.
def annotated_local(n: int) -> None:
    try:
        x: float = n
        y = x * 0.5
        print("local", y)
    except OverflowError as e:
        print("local", e)


def optional_local(n: int) -> None:
    try:
        x: float | None = n
        if x is not None:
            y = x * 0.5
            print("optional", y)
    except OverflowError as e:
        print("optional", e)


def returned(n: int) -> float:
    return n


def return_value(n: int) -> None:
    try:
        y = returned(n) * 0.5
        print("return", y)
    except OverflowError as e:
        print("return", e)


class Point:
    x: float

    def __init__(self, x: float):
        self.x = x


def field(n: int) -> None:
    p = Point(2.5)
    try:
        p.x = n
        y = p.x * 0.5
        print("field", y)
    except OverflowError as e:
        print("field", e)


def element(n: int) -> None:
    xs: list[float] = []
    try:
        xs.append(n)
        y = xs[0] * 0.5
        print("element", y)
    except OverflowError as e:
        print("element", e)


def limits() -> None:
    # The first int that rounds past the largest float, and the one before it.
    over: int = 2 ** 1024 - 2 ** 970
    print("largest", float(over - 1), float(1 - over))
    try:
        x = float(over)
        print("over", x)
    except OverflowError as e:
        print("over", e)


def main() -> None:
    huge: int = 10 ** 400
    explicit(huge)
    negative(huge)
    narrow(huge)
    operand(huge)
    reflected(huge)
    augmented(huge)
    user_argument(huge)
    library_argument(huge)
    summed(huge)
    annotated_local(huge)
    optional_local(huge)
    return_value(huge)
    field(huge)
    element(huge)
    limits()
    # In range, nothing changes.
    print("in range", float(huge // 10 ** 100), scale(10 ** 20, 0.5))


main()
