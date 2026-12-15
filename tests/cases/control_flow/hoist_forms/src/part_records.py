# Hoist forms of reference types bound in if arms and loops and read after:
# a record holding an Atomic (and its generic twin), a bare Atomic, a tuple
# holding a record, a lock, a condition variable.
from tpy.atomic import Atomic
from tpy.sync import Condvar, Mutex, RwLock
from fixtures import AH, Box2, P, make_mixed


def atomic_forms(c: bool) -> None:
    # if arms: each arm fills its own slot, an alias sees the mutation
    if c:
        x = AH(1)  # tpyc: ok
    else:
        x = AH(2)
    keep = x
    x.a.store(5)
    print("atomic arms", keep.a.load())
    # loop: the slot is rebuilt from a call reading the old object
    for i in range(3):
        y = AH(i)
        y = AH(y.a.load() + 10)  # tpyc: ok
    print("atomic loop", y.a.load())
    # the generic twin holds the record the same way; an alias sees a store
    if c:
        b = Box2(AH(3))  # tpyc: ok
    else:
        b = Box2(AH(4))
    kb = b
    b.item.a.store(b.item.a.load() + 30)
    print("atomic generic", kb.item.a.load())
    # a bare Atomic: in a loop and in arms
    for i in range(2):
        a = Atomic(i)  # tpyc: ok
    print("atomic bare loop", a.load())
    if c:
        e = Atomic(6)  # tpyc: ok
    else:
        e = Atomic(7)
    e += 1
    print("atomic bare arms", e.load())


def mutex_forms(c: bool) -> None:
    # a lock in each arm's slot; the payload write is seen by a later lock
    if c:
        m = Mutex.new([1])  # tpyc: ok
    else:
        m = Mutex.new([2])
    with m.lock() as g:
        g.append(3)
    with m.lock() as g2:
        print("mutex arms", g2.get())
    # loop: the slot is move-assigned on each rebind (the lock lives in a
    # heap cell, so the slot moves a pointer)
    for i in range(3):
        n = Mutex.new([i])
        n = Mutex.new([i + 10])  # tpyc: ok
    with n.lock() as g3:
        g3.append(7)
    with n.lock() as g4:
        print("mutex loop", g4.get())
    for i in range(2):
        r = RwLock.new([i])
        r = RwLock.new([i + 20])  # tpyc: ok
    with r.write() as w:
        w.append(5)
    with r.read() as rd:
        print("rwlock loop", rd.get())
    # a Condvar in each arm's slot, and one rebound in a loop
    if c:
        cv = Condvar()  # tpyc: ok
    else:
        cv = Condvar()
    for i in range(2):
        cv2 = Condvar()
        cv2 = Condvar()  # tpyc: ok
    cv.notify_all()
    cv2.notify_one()
    print("condvar", "notified")


def tuple_forms() -> None:
    # a tuple holding a record, bound once in a loop and read after it
    for i in range(3):
        t = (P(i), i * 2)  # tpyc: ok
    alias = t[0]
    alias.v += 100
    print("tuple loop", t[0].v, t[1])
    # the same from an unannotated call returning an owned record
    for i in range(3):
        tc = make_mixed(i)  # tpyc: ok
    alias = tc[0]
    alias.v += 100
    print("tuple call", tc[0].v, tc[1])
    # a loop `else` binds the same tuple local after the loop's passes
    for i in range(3):
        te = (P(i), i)  # tpyc: ok
    else:
        te = (P(9), 9)
    alias = te[0]
    alias.v += 100
    print("tuple for else", te[0].v, te[1])
    # a `while` body binding it once
    n = 0
    while n < 3:
        tw = (P(n), n)  # tpyc: ok
        n += 1
    alias = tw[0]
    alias.v += 100
    print("tuple while", tw[0].v, tw[1])


def main(c: bool) -> None:
    atomic_forms(c)
    tuple_forms()
    mutex_forms(c)
