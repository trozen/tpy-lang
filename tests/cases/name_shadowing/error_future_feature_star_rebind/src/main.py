# A `from __future__ import annotations` in a star-imported module binds
# `annotations` there, so the star rebinds this module's `annotations`:
# refused (CPython reads the feature object and prints 9). Filed:
# BUGS.md#future-feature-import-rebind-refused.
annotations = 0
from part_future import *  # tpyc: error(/rebinds 'annotations'/)

if annotations:
    print(9)
else:
    print(0)
