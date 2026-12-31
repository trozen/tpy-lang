# Test power operator (**)

# Basic powers
print(2 ** 0)   # 1
print(2 ** 1)   # 2
print(2 ** 10)  # 1024
print(3 ** 3)   # 27

# Large exponents (arbitrary precision)
print(2 ** 32)   # tpyc: warning(/literal 4294967296 .*passed as int/)
print(2 ** 64)   # tpyc: warning(/literal 18446744073709551616 .*passed as int/)
print(10 ** 20)  # tpyc: warning(/literal 100000000000000000000 .*passed as int/)

# Negative base with even/odd exponents
print((-2) ** 3)  # -8
print((-2) ** 4)  # 16

# Zero base
print(0 ** 5)  # 0
print(0 ** 0)  # 1 (by convention)

# Power with variables
x = 5
y = 3
print(x ** y)  # 125
