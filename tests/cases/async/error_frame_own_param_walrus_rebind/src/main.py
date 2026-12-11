# An async local bound by a walrus to an Own parameter the body rebinds is
# refused: the rebind would overwrite the aliased object (BUGS.md#own-param-rebind-clobbers-alias).
import asyncio

from tpy import Own, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def take(p: Own[P]) -> Own[P]:
    return p


async def f(p: Own[P]) -> int32:
    n = (x := p).n  # tpyc: error(/res\.alias_bind/)
    await asyncio.sleep(0)
    p = P(9)
    kept = take(p)
    return x.n * 10 + n + kept.n


def main() -> None:
    print(asyncio.run(f(P(3))))


main()
