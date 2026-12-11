from tpy import int32

# Imported, so `Tree | None` is the optional of the alias's wrapper.
type Tree = None | int32 | list[Tree]
