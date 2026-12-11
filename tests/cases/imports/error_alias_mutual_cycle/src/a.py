from tpy import int32
import b

type A = int32 | list[b.B]  # tpyc: error(/type aliases 'A' and 'B' refer to each other but neither refers to itself/)
