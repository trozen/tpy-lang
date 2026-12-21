# A module-level `del` written above the `def` it deletes on a later loop
# iteration is refused: a `del` of a definition is refused wherever it stands.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
i = 0
while i < 2:
    if i == 1:
        del g  # tpyc: error(/'g' is defined by a function on line 8; a module-level definition cannot be deleted/)
    def g() -> int:
        return i
    print(g())
    i += 1
