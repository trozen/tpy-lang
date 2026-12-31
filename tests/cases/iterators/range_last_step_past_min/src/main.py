# The step after the last value would leave int32; the loop ends without taking it, as in CPython.
from tpy import int32

for i in range(int32(-2147483647), int32(-2147483648), int32(-2)):
    print(i)
