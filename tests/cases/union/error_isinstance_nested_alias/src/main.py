# isinstance on a union with a member that is itself a recursive alias is
# refused whatever the checked type (BUGS.md#nested-recursive-alias-test-refused).
from tpy import int32

type Inner[T] = T | list[Inner[T]]
type Outer = Inner[str] | int32 | list[Outer]


def check(x: Outer) -> str:
    if isinstance(x, str):  # tpyc: error(/isinstance\(\) on 'Outer' is not supported yet: its member 'Inner\[str\]' is itself a recursive type alias/)
        return "str"
    return "other"


def main() -> None:
    x: Outer = 1
    print(check(x))


main()
