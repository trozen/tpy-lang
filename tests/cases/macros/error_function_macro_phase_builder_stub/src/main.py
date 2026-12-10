# A stub method in a regular class a builder emits is refused as the
# written stub is (only @native classes take '...' bodies).
from tpy import int32
from stubmac import Make


def build() -> int32:
    m = Make()
    r = m.finish()  # tpyc: error(/Method 'value' cannot have '...' body on a regular class/)
    return r


print(build())
