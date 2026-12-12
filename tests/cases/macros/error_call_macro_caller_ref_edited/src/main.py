# A macro renaming its caller reference is refused.
from bm import edited_ref

x = 1
y = 2


def main() -> None:
    print(edited_ref())  # tpyc: error(/call macro 'edited_ref' edits the name of its reference to the caller's 'x'/)


main()
