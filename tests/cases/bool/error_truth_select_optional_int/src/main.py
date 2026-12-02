# bool() of an `or` over `int | None` operands is refused: the select has no
# value form for these operands (BUGS.md#truth-builtin-select-guard-refuses-runtime-leaves).
def either(a: int | None, b: int | None) -> bool:
    return bool(a or b)  # tpyc: error(/this construct is not yet supported/)


print(either(None, 0), either(0, 3))
