# A generator bound as the try body's last statement and again in the handler
# is refused (BUGS.md#try-handler-generator-rebind-refused).
from typing import Iterator
from tpy import int32


def gen(xs: list[int32]) -> Iterator[int32]:
    for v in xs:
        yield v


def f(c: bool) -> None:
    data = [1, 2]
    try:
        if c:
            raise ValueError("boom")
        g = gen(data)
    except ValueError:
        g = gen(data)  # tpyc: error(/cannot rebind 'g' to a new generator/)
    print("ok")


f(False)
f(True)
