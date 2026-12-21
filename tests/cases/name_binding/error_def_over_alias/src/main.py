# A `def` of a name a `type` alias defines is a second definition.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
type K = list[int]


def K() -> int:  # tpyc: error(/'K' is already defined by a type alias on line 3/)
    return 4


print(K())
