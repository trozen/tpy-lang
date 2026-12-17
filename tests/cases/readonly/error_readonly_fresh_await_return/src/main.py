# `return await` of a fresh readonly result at a mutable owned result is
# refused (LANGUAGE_FEATURES.md "Readonly locals").
import asyncio

from tpy import Own, int32, readonly

class C:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["C"]:
        return C(self.v + 100)


async def amkc(v: int32) -> Own[readonly[C]]:
    return C(v)


async def f() -> Own[C]:
    return await amkc(4)  # tpyc: error(/Cannot return readonly\[C\] as mutable C in return value -- use copy/)


print(asyncio.run(f()).v)
