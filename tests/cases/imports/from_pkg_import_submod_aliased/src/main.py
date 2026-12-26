# `from pkg import submod as alias` -- the alias must work as a namespace
# qualifier for both calls and type annotations, just like the un-aliased
# form.
from pkg import state as p
from tpy import int32


def use(c: p.Counter) -> int32:
    return c.n


def main() -> None:
    print(p.LIMIT)
    print(use(p.Counter(int32(7))))


main()
