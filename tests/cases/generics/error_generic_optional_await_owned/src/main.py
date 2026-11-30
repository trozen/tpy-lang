# An owned await result bound to a generic `T | None` frame local is refused:
# at a class `T` the field is a pointer with no storage behind it for the
# value (BUGS.md#await-bind-pointer-local-seam).
import asyncio
from tpy import copy, int32, Own


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


async def aown[T](x: T) -> Own[T]:
    return copy(x)


async def use[T](x: T) -> bool:
    p: T | None = await aown(x)  # tpyc: error(/res.await_bind_pointer_field/)
    return p is None


def main() -> None:
    print(asyncio.run(use(C(1))))


main()
