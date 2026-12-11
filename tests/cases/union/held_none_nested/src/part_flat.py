from tpy import int32

# A non-generic nested alias is flattened into the outer union: its members
# are the outer union's, so isinstance answers directly.
type FlatInner = int32 | list[FlatInner]
type FlatOuter = FlatInner | str | list[FlatOuter]


def is_str(x: FlatOuter) -> bool:
    return isinstance(x, str)


def flat_main() -> None:
    a: FlatOuter = "s"
    b: FlatOuter = 3
    print("flat", is_str(a), is_str(b))
