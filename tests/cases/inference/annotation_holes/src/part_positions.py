# One holed local per body position; each compiles as its spelled twin.
import asyncio
from typing import Iterator

from tpy import Own, ReturnException, error_return, int32


class Acc:
    total: int32

    # Constructor.
    def __init__(self) -> None:
        seed: list[_] = [0]  # tpyc: type(/list\[int32\]/)
        seed.append(1)
        self.total = seed[0]

    # Method.
    def add(self, n: int32) -> Own[list[int32]]:
        parts: list[_] = [n, n]  # tpyc: type(/list\[int32\]/)
        parts.append(self.total)
        self.total += n
        return parts


# Generator.
def gen(n: int32) -> Iterator[int32]:
    acc: list[_] = [n]  # tpyc: type(/list\[int32\]/)
    acc.append(n + 1)
    for v in acc:
        yield v


# Async.
async def produce(n: int32) -> int32:
    await asyncio.sleep(0)
    got: dict[str, _] = {"n": n}  # tpyc: type(/dict\[str, int32\]/)
    return got["n"] * 2


# Closure.
def make_counter() -> int32:
    seen: list[_] = [1]  # tpyc: type(/list\[int32\]/)

    def bump() -> None:
        seen.append(len(seen) + 1)

    bump()
    return len(seen)


# match arm.
def classify(v: int32) -> str:
    match v:
        case 0:
            tag: _ = "zero"  # tpyc: type(StrView)
            return tag
        case _:
            nums: list[_] = [v]  # tpyc: type(/list\[int32\]/)
            return str(nums)


# try / finally.
def guarded(n: int32) -> int32:
    try:
        log: list[_] = [n]  # tpyc: type(/list\[int32\]/)
        log.append(n * 10)
        return log[1]
    finally:
        print("try: finally ran")


# with.
class Ctx:
    def __enter__(self) -> int32:
        return 5

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def in_with() -> Own[list[int32]]:
    with Ctx() as v:
        vals: list[_] = [v, v + 1]  # tpyc: type(/list\[int32\]/)
        return vals


class Negative(Exception, ReturnException):
    pass


# @error_return body.
@error_return(Negative)
def checked(n: int32) -> int32:
    if n < 0:
        raise Negative
    pair: tuple[_, str] = (n, "ok")  # tpyc: type(/tuple\[int32, str\]/)
    return pair[0] + 1


def main() -> None:
    acc = Acc()
    print("constructor:", acc.total)
    print("method:", acc.add(2), acc.add(3))
    print("generator:", list(gen(4)))
    print("async:", asyncio.run(produce(5)))
    print("closure:", make_counter())
    print("match:", classify(0), classify(7))
    got = guarded(1)
    print("try:", got)
    print("with:", in_with())
    try:
        print("error_return:", checked(6))
    except Negative:
        print("error_return: negative")
