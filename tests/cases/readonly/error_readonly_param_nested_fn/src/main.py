# Error: a readonly parameter's own access is peeled before the Fn check,
# but an Fn nested inside the readonly type stays refused.
# A designed restriction: docs/CLOSURES_CALLABLE_DESIGN.md "`Fn` -- Zero-Cost Callable (Template)".
from tpy import readonly, int32, Fn


def apply_all(fs: readonly[list[Fn[[int32], int32]]], x: int32) -> int32:  # tpyc: error(/Fn type cannot be nested/)
    return x


def main() -> None:
    print(apply_all([], 1))


main()
