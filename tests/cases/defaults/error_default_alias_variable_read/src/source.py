from tpy import int32

v: int32 = 3


def change() -> None:
    global v
    v = 11
