# An `await` in a short-circuit operand is awaited only when the operand
# runs, whether a function macro wrote it or the code sits in a nested
# class: the suspension desugar runs over every expanded async body.
import asyncio
from asyncmac import replace_body


async def side(tag: str) -> bool:
    print(tag, "side")
    return False


# Free function: the macro writes `flag or await side(...)`.
@replace_body(source="return flag or await side('or')")
async def choose_or(flag: bool) -> bool:
    return flag


# ... and the `and` form.
@replace_body(source="return flag and await side('and')")
async def choose_and(flag: bool) -> bool:
    return flag


class Owner:
    # Method: the macro writes the short circuit.
    @replace_body(source="return flag or await side('method')")
    async def choose(self, flag: bool) -> bool:
        return flag


class Outer:
    class Inner:
        # No macro: an async method of a nested class.
        async def go(self, section: str, flag: bool) -> bool:
            return flag and await side(section)


async def main() -> None:
    print("or", await choose_or(True))
    print("and", await choose_and(False))
    print("method", await Owner().choose(True))
    print("nested", await Outer.Inner().go("nested", False))
    print("nested_runs", await Outer.Inner().go("nested_runs", True))


asyncio.run(main())
