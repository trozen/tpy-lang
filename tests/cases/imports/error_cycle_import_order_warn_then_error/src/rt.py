from tpy import int32

x: int32
# `False and ...` skips the walrus: `x` stays only declared.
_skipped = False and (x := 1)
