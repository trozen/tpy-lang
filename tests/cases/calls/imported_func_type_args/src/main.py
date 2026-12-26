# An imported function called with explicit type args is no type
# instantiation.
from tpy import int32, make_default

def main() -> None:
    a = make_default[int32]()
    print(a)

    b: str = make_default()
    print(repr(b))

main()
