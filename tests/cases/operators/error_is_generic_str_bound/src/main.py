# `is` on a `str`-bounded `T` is refused as at the concrete twin (`a: str`):
# every instantiation is a value type, which has no identity (stricter by
# design: docs/LANGUAGE_FEATURES.md, Operators / Comparison).


def same[T: str](a: T, b: T) -> bool:
    return a is b  # tpyc: error(/'T' is a value type and has no identity; use '=='/)


print(same("a", "b"))
