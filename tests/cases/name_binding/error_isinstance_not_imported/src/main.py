# An isinstance class needs its import as an annotation does.
class Tag:
    pass


def test(x: Tag | int) -> bool:
    return isinstance(x, int32)  # tpyc: error(/'int32' requires: from tpy import int32/)


print(test(3))
