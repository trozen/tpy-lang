# Shared by the sections: values that report when they are evaluated.
from tpy import int32


class Loud(Exception):
    tag: str

    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        self.tag = tag
        print(" ", tag, "built")


class Quiet(Exception):
    def __init__(self) -> None:
        super().__init__("quiet")
        print("  Quiet built")


def note(tag: str) -> str:
    print(" ", tag, "evaluated")
    return tag


def boom(tag: str) -> str:
    print(" ", tag, "raises")
    raise KeyError(tag)


class ModErr(Exception):
    def __init__(self) -> None:
        super().__init__("mod")
        print("  ModErr built")


def bump(box: list[int32]) -> int32:
    box[0] += 1
    return box[0]
