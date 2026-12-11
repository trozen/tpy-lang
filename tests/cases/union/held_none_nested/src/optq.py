from tpy import int32

# A recursive alias with no None alternative.
type PlainTree = int32 | list[PlainTree]
