# A lambda capturing a view local (StrView aliases the originating buffer)
# has a non-Send frame -- rejected at the Send[Callable] conversion.
from tpy import int32, Send
from typing import Callable

def take(cb: Send[Callable[[int32], None]]) -> None:
    cb(1)

# `print` in a lambda is not supported yet.
def show(s: str, n: int32) -> None:
    print(s, n)

def main() -> None:
    s = "view"
    take(lambda n: show(s, n))  # tpyc: error(/'Callable\[\[int32\], None\]' is not Send/)

main()
