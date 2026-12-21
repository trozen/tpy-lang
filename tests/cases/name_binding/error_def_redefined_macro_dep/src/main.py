# A second `def` in a module only a macro module's `macro_deps` loads --
# one the run of the imports never enters -- is refused there too.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from labels import label


def main() -> None:
    print(label())


main()
