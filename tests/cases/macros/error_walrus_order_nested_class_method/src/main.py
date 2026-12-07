# A macro-added method of a nested class mangles `__x` with the class's own
# name, so the walrus-order check sees `_C__x` read beside its store.
from attach_go import attach


class Outer:
    @attach
    class C:  # tpyc: error(/'_C__x' is assigned with ':=' and used in the same statement/)
        pass


Outer.C().go()
