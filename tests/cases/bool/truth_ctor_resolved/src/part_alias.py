# The real constructor under another name, or module-qualified, folds like
# `int64(7)`.
import tpy
from tpy import int64 as wide


def main() -> None:
    # Folded: the callee resolves to the int64 constructor.
    if wide(7):
        print("alias true")
    else:
        print("alias false")
    if tpy.int64(0):
        print("qualified true")
    else:
        print("qualified false")
    assert wide(1), "folded true"
    print("assert passed")
