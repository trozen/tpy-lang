# `a[k]`, `a[k] = v` and `a[k] += v` of objects: `__getitem__` and `__setitem__`.
from shapes import Point, give
from tpy import *


class Row:
    # Its getter and its setter take the key as two types.
    a: int64
    b: int64

    def __init__(self) -> None:
        self.a = 1
        self.b = 2

    def __getitem__(self, k: int32) -> int64:
        print("get", k)
        if k == 0:
            return self.a
        return self.b

    def __setitem__(self, k: int64, v: int64) -> None:
        print("set", k)
        print("set", v)
        if k == 0:
            self.a = v
        else:
            self.b = v


class Points:
    p: Point
    q: Point

    def __init__(self) -> None:
        self.p = Point(1)
        self.q = Point(2)
        # In a constructor.
        self[1] = Point(self[0].n + 20)
        self[1].n -= 1

    # What it gives is a part of the object, which can be changed by it.
    def __getitem__(self, k: int32) -> Point:
        if k == 0:
            return self.p
        return self.q

    def __setitem__(self, k: int32, v: Own[Point]) -> None:
        if k == 0:
            self.p = v
        else:
            self.q = v


class Found:
    # Its key is an object, its value a text.
    s: str

    def __init__(self) -> None:
        self.s = "s"

    def __getitem__(self, k: Point) -> str:
        return self.s

    def __setitem__(self, k: Point, v: str) -> None:
        k.n += 1
        self.s = v

    def twice(self, k: Point) -> str:
        # In a method, on itself.
        self[k] += "t"
        return self[k] + self[k]


class Taken:
    # Its setter keeps the key.
    p: Point

    def __init__(self) -> None:
        self.p = Point(0)

    def __getitem__(self, k: Point) -> int32:
        return k.n

    def __setitem__(self, k: Own[Point], v: int32) -> None:
        self.p = k
        self.p.n += v


def key(n: int32) -> int32:
    print("key", n)
    return n


def value(n: int64) -> int64:
    print("value", n)
    return n


def row(r: Row, name: str) -> Row:
    print("row", name)
    return r


def numbers() -> None:
    r = Row()
    x = row(r, "a")[key(1)]
    print("read:", x)
    # The value runs first here.
    row(r, "b")[key(0)] = value(5)
    # Here it runs last, and the row and the key run once.
    row(r, "c")[key(0)] += value(3)
    r[1] *= 2
    print("written:", r.a)
    print("written:", r.b)


def only_read(ps: readonly[Points]) -> int32:
    return ps[0].n + ps[1].n


def objects() -> None:
    ps = Points()
    print("made:", ps.q.n)
    p = ps[0]
    p.n = 10
    ps[1].n += 5
    print("changed:", ps.p.n)
    print("changed:", ps.q.n)
    print("changed:", only_read(ps))
    ps[0] = give(3, "new")
    q = Point(4)
    ps[1] = q
    q = Point(5)
    ps[1].n += q.n
    print("stored:", ps[0].n)
    print("stored:", ps[1].n)
    print("stored:", ps[0] < ps[1])
    print("stored:", only_read(ps))


def by_objects() -> None:
    f = Found()
    k = Point(0)
    f[k] = "a"
    f[k] += "b"
    print("key:", k.n)
    print("key:", f[k])
    print("key:", f.twice(k))
    print("key:", k.n)
    print("key:", f[Point(1)])
    t = Taken()
    t[Point(2)] = 5
    print("taken:", t.p.n)
    # One new key is read, then kept.
    t[Point(3)] += 4
    print("taken:", t.p.n)
    t.p.n += 1
    print("taken:", t[t.p])


def main() -> None:
    numbers()
    objects()
    by_objects()
