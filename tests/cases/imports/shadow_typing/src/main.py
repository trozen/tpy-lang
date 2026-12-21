# Test warning when user class shadows a name a star import of typing binds
from typing import *
from tpy import int32

class Sized:  # tpyc: warning(/shadows import from 'typing'/)
    val: int32
    def __init__(self, v: int32):
        self.val = v

def main():
    s = Sized(int32(42))
    print(s.val)

main()
