# `x is None` on a `str`-bounded `T` outside a test is refused as at the
# concrete twin (`x: str`): the class bound excludes None, so the answer is
# always False (stricter by design: docs/LANGUAGE_FEATURES.md, Operators /
# Comparison).
def is_none[T: str](x: T) -> bool:
    return x is None  # tpyc: error(/'x' is a 'T', which is never None; 'is None' needs an Optional or Ptr operand/)


print(is_none("a"))
