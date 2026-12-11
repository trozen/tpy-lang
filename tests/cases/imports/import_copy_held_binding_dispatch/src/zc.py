from zb import g  # tpyc: warning(/CPython copies the 'g' that 'zb' holds here \('za\.g'\).*TPy reads 'zb''s later function 'g'/)


def get() -> int:
    return 1
