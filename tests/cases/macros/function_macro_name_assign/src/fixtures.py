# Shared by the sections of function_macro_name_assign.
from tpy import int32


class Rec:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def opt(v: int32) -> int32 | None:
    return v if v > 0 else None


def opt_str(s: str) -> str | None:
    if len(s) > 0:
        return s
    return None

