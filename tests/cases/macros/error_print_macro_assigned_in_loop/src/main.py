# `print` is an ordinary name in a loop that assigns it: the second pass would call `5`.
n = 0
while n < 2:
    print("pass", n)  # tpyc: error(/'print' is not callable/)
    print = 5
    n += 1
