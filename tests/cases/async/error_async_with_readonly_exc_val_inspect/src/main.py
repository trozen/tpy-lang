# `exc_val: readonly[BaseException | None]` on __aexit__ is the inspecting `exc_val:
# BaseException | None`, so `async with` refuses it as it refuses the bare spelling:
# the documented cleanup-only restriction (docs/LANGUAGE_FEATURES.md "async with").
import asyncio
from tpy import readonly


class CM:
    async def __aenter__(self) -> int:
        return 1

    async def __aexit__(self, exc_type: None, exc_val: readonly[BaseException | None],
                        exc_tb: None) -> None:
        pass


async def main_coro() -> None:
    async with CM() as v:  # tpyc: error(/`__aexit__` with `exc_val: Optional\[BaseException\]` is not yet supported/)
        print(v)


asyncio.run(main_coro())
