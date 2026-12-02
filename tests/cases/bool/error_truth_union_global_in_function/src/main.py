# A module-level class union read inside a function has no narrowed read of
# its slot, so its truth test is refused there (the module-level test
# compiles; docs/LANGUAGE_FEATURES.md "The truth test";
# BUGS.md#truth-test-lowering-shapes).
from tpy import int32


class A:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v != 0


class B:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __len__(self) -> int32:
        return self.v


g_u: A | B = A(0)


def f() -> bool:
    return bool(g_u)  # tpyc: error(/not yet supported by C\+\+ code generation \(truthy.union_subject\)/)


print(f())
