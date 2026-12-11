# `lpa` has no `__all__` yet when this runs, so CPython copies every public
# name (`Enum` too), which the final `__all__` leaves out.
from lpa import *  # tpyc: warning(/'lpa' is still being imported -- .* before it binds `__all__`, which lists '_E'; CPython's star import does not bind it here.*Define `__all__` above that import in lpa.py/) warning(/CPython's star import copies 'Enum' from 'lpa' here, .*'lpa''s final `__all__` leaves it out/)


def f() -> int:
    return _E.X.value
