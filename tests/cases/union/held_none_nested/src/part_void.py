from tpy import Own, Ptr

type VTree[T] = T | list[VTree[T]]


def absent(x: VTree[Ptr[None]] | None) -> bool:
    # A `void*` payload is no value to look through.
    return x is None


def wrap(x: Ptr[None]) -> Own[VTree[Ptr[None]]]:
    return x


def held(x: VTree[Ptr[None]] | None) -> str:
    # A wrapper holding a null `void*` is None, as its alternative is.
    return f"{x is None} {x is not None} {bool(x)}"


def void_main() -> None:
    print("void pointer", absent(None))
    print("void held", held(wrap(None)))
