# A pasted walrus moved out of the lambda it was written in is refused.
from tpy import int32
from bm import moved_body


def main() -> None:
    v: int32 = 41
    r = moved_body(lambda v: (v := 7))  # tpyc: error(/call macro 'moved_body' moves the walrus binding 'v' out of the scope it was written in/)
    print(r, v)


main()
