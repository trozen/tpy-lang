# extend() with own_iter() moves elements instead of copying; every other
# consumer of a drain, or of a set handed over at its last use, sees each
# element once.
from tpy import Own, int32, own_iter


def fresh_set() -> Own[set[int32]]:
    return {4, 5}


def read_bools(xs: Own[list[bool]]) -> None:
    print("bool drain", list(own_iter(xs)))  # the subject: a list[bool] drain


def main() -> None:
    a: list[int32] = [1, 2, 3]
    b: list[int32] = [10, 20]
    b.extend(own_iter(a))
    print(b)
    it = own_iter([1, 2, 3])
    print("enumerate drain", list(enumerate(it)))  # the subject: enumerate over a drain
    jt = own_iter([1, 2, 3])
    print("zip drain", list(zip(jt, [4, 5, 6])))  # the subject: zip over a drain
    st = own_iter({1, 2, 3})
    print("enumerate set drain", list(enumerate(st)))  # the subject: enumerate over a set drain
    dt = own_iter({1: "a", 2: "b"})
    print("enumerate dict drain", list(enumerate(dt)))  # the subject: enumerate over a dict drain
    su = own_iter({1, 2, 3})
    print("zip set drain", list(zip(su, [4, 5, 6])))  # the subject: zip over a set drain
    du = own_iter({1: "a", 2: "b"})
    print("zip dict drain", list(zip(du, [4, 5])))  # the subject: zip over a dict drain
    read_bools([True, False])
    c: list[int32] = [1]
    c.extend(fresh_set())  # the subject: extend() of a fresh set
    print("extend fresh set", c)
    s = {6, 7}
    d: list[int32] = [1, 2, 3]
    d[0:1] = s  # the subject: a slice store from a set at its last use
    print("slice store set", d)


main()
