# A nested class's method cannot delete a module-level name either: its
# `global pick; del pick` is refused at the `del`, as a function body's is
# (here the name is a from-imported variable).
# Rule: docs/LANGUAGE_FEATURES.md, `del x`.
from seed import pick


class Outer:
    class Inner:
        def clear(self) -> None:
            global pick
            del pick  # tpyc: error(/'pick' is a module-level name; a function cannot delete it in TPy/)


Outer.Inner().clear()
print(pick)
pick = 17
