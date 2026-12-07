# isinstance() of a scalar on a parameter of a protocol at a type parameter is
# refused when the scalar has every member the protocol names: some
# instantiation's argument is one (BUGS.md#isinstance-generic-subject-dispatcher).
# (A scalar lacking a member still folds; isinstance_protocol.)
from typing import Protocol


class Truthy[T](Protocol):
    def __bool__(self) -> T: ...


def kind[T](sample: T, s: Truthy[T]) -> str:
    # The subject: CPython answers "bool" for a bool argument at T = bool.
    if isinstance(s, bool):  # tpyc: error(/isinstance\(\) on 's' of protocol type 'Truthy\[T\]' against 'bool' is not supported/)
        return "bool"
    return "other"


def main() -> None:
    print(kind(True, True))


main()
