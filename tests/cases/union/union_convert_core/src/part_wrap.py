# A recursive alias's wrapper is one struct: a generator reseating a local of
# it takes the new value's address, no union form conversion.
from typing import Iterator
from tpy import int32
from fixtures import mk


def seq() -> Iterator[int32]:
    yield 0
    s0 = mk(2)
    s1 = mk(3)
    x = s0
    x = s1  # reseat of a wrapper local in a frame
    if isinstance(x, list):
        x.append(9)  # written through the reseated alias: s1 sees it
    n = 0
    m = 0
    if isinstance(s1, list):
        n = len(s1)
    if isinstance(s0, list):
        m = len(s0)
    yield n
    yield m


def main() -> None:
    for n in seq():
        print("wrapper_reseat", n)
