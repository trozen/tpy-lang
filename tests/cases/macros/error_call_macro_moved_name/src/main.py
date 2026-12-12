# A pasted name moved out from under the binder it was written under (the
# lambda's `v`) is refused.
from tpy import int32
from bm import moved_body


def main() -> None:
    v: int32 = 100
    print(moved_body(lambda v: v + 1), v)  # tpyc: error(/call macro 'moved_body' moves the caller's 'v' under a different binding of 'v'/)


main()
