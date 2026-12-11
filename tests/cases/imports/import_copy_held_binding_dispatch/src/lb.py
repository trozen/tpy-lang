from la import *  # tpyc: warning(/CPython copies the 'v' that 'la' holds here .*TPy reads 'la''s later function 'v'/)


def get() -> int:
    return v()
