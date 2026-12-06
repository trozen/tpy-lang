# A `@pure` function's `**kwargs` fields are readonly as its fixed parameters
# are (LANGUAGE_FEATURES.md "Decorators", `@pure`): handing one to a writing
# parameter is refused. A non-writing but undeclared reader is refused the
# same way (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from typing import TypedDict, Unpack
from tpy import int32, pure


class Fields(TypedDict):
    xs: list[int32]


def update(xs: list[int32]) -> None:
    xs.append(9)


@pure
def f(**o: Unpack[Fields]) -> None:
    update(o["xs"])  # tpyc: error(/Cannot pass readonly\[list\[int32\]\] as mutable list\[int32\]/)


def run() -> None:
    d = Fields(xs=[1])
    f(**d)
    print(d["xs"])


run()
