# A `type` alias a star import binds is refused as an isinstance() type, as
# on every other route; the first tuple element is always reached.
from relay import *


def check(x: str) -> bool:
    return isinstance(x, (Label, bytes))  # tpyc: error(/does not accept the type alias 'Label'/)


print(check("a"))
