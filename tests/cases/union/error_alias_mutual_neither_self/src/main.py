# Two recursive aliases naming each other, neither itself, are refused
# (LANGUAGE_FEATURES.md "Limitations (mutual alias recursion)";
# BUGS.md#mutual-type-aliases-rejected).
from tpy import int32

type A = int32 | list[B]  # tpyc: error(/type aliases 'A' and 'B' refer to each other but neither refers to itself/)
type B = str | list[A]


def main() -> None:
    print(1)


main()
