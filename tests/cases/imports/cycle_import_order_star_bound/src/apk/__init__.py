# `from apk import *` loads the listed submodules in this order: `b` first,
# so b's from-import of `apk.a` runs a to its end. Both are
# loaded, so they are names of the package: no warning.
__all__ = ["b", "a"]  # tpyc: ok
