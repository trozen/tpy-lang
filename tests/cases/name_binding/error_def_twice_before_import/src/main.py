# Two `def`s of one name, then an import of it: the second `def` is the
# first second definition, refused there, not at the later import.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
def f() -> int:
    return 17


def f() -> int:  # tpyc: error(/'f' is already defined by a function on line 4/)
    return 2


from math import floor as f


print(f(2.5))
