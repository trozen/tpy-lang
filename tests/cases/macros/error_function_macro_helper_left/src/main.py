# A helper handle a function macro leaves outside a name position is refused
# by name, as a generated name is (error_function_macro_fresh_in_literal).
from fm import bad_fm


@bad_fm
def f() -> None:  # tpyc: error(/a generated name \('h'\) used as text or in a position that is not a name/)
    pass


f()
