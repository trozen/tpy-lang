# One message for a name both dropped and redeclared: TPy does not bind it.
from wa import *  # tpyc: warning(/CPython's star import copies 'abs' from 'wa' here, .*'wa''s final `__all__` leaves it out, so TPy's star import does not bind it/)


def get() -> int:
    return 1
