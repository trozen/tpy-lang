# A stub method a class macro adds to a regular class is refused as the
# written stub is (only @native classes take '...' bodies).
from tpy import int32
from stubmac import inject


@inject
class C:  # tpyc: error(/Method 'value' cannot have '...' body on a regular class/)
    pass


print(C().value())
