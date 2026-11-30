# Calls producing and consuming a generic `T | None` inside generic bodies:
# a narrowed trait local's payload, a forwarded open-T local, methods, and
# the callers whose result outlives a container edit; and what a result
# lends.
import asyncio
from typing import Iterator, Protocol
from tpy import int32, ValueType, Own
from fixtures import C, opt, show


def ident[T](x: T) -> T:
    return x


def take[T](x: T) -> T:
    return x


def gen_payload[T](x: T) -> Iterator[T]:
    p = opt(x)
    if p is not None:
        yield p  # the narrowed payload of a frame field  # tpyc: ok
    yield x


async def async_payload[T](x: T) -> T:
    p = opt(x)
    await asyncio.sleep(0)
    if p is not None:
        return p  # tpyc: ok
    return x


def arg_payload[T](x: T) -> T:
    p = opt(x)
    if p is not None:
        return take(p)  # the narrowed payload handed on  # tpyc: ok
    return x


def via_ident[T](x: T) -> T | None:
    y = ident(x)
    return y  # an open-T local returned as `T | None`  # tpyc: ok


def acc_ret[T](x: T) -> T | None:
    acc = x
    acc = ident(acc)
    return acc


class Holder[T]:
    def __init__(self, v: T | None) -> None:
        # the field stores a copy at a class T where CPython stores the
        # object itself: the generic owned-storage hedge, right here
        self._val = v  # tpyc: warning(/may copy T \| None into field/)

    def get(self) -> T | None:
        return self._val

    def get2(self) -> T | None:
        return self.get()  # a method result forwarded  # tpyc: ok


def fwd_method[T](h: Holder[T]) -> T | None:
    return h.get()  # tpyc: ok


def local_method[T](h: Holder[T]) -> T | None:
    p = h.get()  # a method's trait result bound to a local  # tpyc: ok
    return p


def first[T](xs: list[T]) -> T | None:
    if len(xs) == 0:
        return None
    return xs[0]


def cleared[T](xs: list[T]) -> T | None:
    r = first(xs)
    # right at a class T, where `r` points into the cleared list; at a value
    # T `r` is a copy, so the warning is conservative there
    xs.clear()  # tpyc: warning(/Mutation of 'xs' while borrowed/)
    return r


def cleared_bound[T: ValueType](xs: list[T]) -> T | None:
    r = first(xs)
    xs.clear()
    return r


def overwritten[T](xs: list[T], z: T) -> T | None:
    y = first(xs)
    # at a value T the old element survives in `y`, as in CPython; at a
    # class T `y` points at `xs[0]` and sees `z` copied over it, where
    # CPython keeps the old object (observed) -- the warning
    # is that divergence, so no class-T column runs here
    xs[0] = z  # tpyc: warning(/may copy T into container/)
    return y


def overwritten_bound[T: ValueType](xs: list[T], z: T) -> T | None:
    y = first(xs)
    xs[0] = z
    return y


def fwd_bound[U: ValueType](xs: list[U]) -> U | None:
    return first(xs)


def is_set[T](x: T | None) -> bool:
    return x is not None


def arg_bound[U: ValueType](xs: list[U]) -> bool:
    return is_set(first(xs))


def ident_o[T](x: T | None) -> T | None:
    return x


def call_arm[T](x: T | None, c: bool) -> T | None:
    return ident_o(x) if c else None  # a borrowing call arm  # tpyc: ok


def payloads() -> None:
    # a narrowed trait local's payload: yield, async return, argument
    print("payload gen", list(gen_payload(3)), list(gen_payload(False)))
    print("payload async", asyncio.run(async_payload(3)),
          asyncio.run(async_payload(False)))
    print("payload arg", arg_payload(3), arg_payload(False))
    # open-T locals returned as `T | None`
    c = C(1)
    rc = via_ident(c)
    if rc is not None:
        rc.n = 4
    print("open local", via_ident(3), via_ident(False), c.n)
    print("open acc", acc_ret(5), acc_ret(False), acc_ret(10 ** 20))


def methods() -> None:
    # a method returning the trait form in a generic body, at int32, bool
    # (False and None) and a class, the class result mutated through
    hi = Holder[int32](3)
    hb = Holder[bool](False)
    hn = Holder[bool](None)
    print("method", fwd_method(hi), fwd_method(hb), fwd_method(hn),
          local_method(hi), local_method(hn), hi.get2(), hn.get2())
    hc = Holder[C](C(1))
    rc = fwd_method(hc)
    if rc is not None:
        rc.n = 7
    again = local_method(hc)
    if again is not None:
        print("method c", again.n)


def callers() -> None:
    # results that outlive a container edit, in a generic and a bounded
    # caller; a bounded caller forwarding and passing the result on
    print("callers clear", cleared([1, 2]), cleared([False]),
          cleared_bound([3]), cleared_bound([True]))
    print("callers set", overwritten([1, 2], 9), overwritten([False], True),
          overwritten_bound([3], 7), overwritten_bound([False], True))
    empty: list[int32] = []
    print("callers bound", fwd_bound([4]), fwd_bound(empty), arg_bound([5]),
          arg_bound(empty), arg_bound([False]))
    ca = C(1)
    rca = call_arm(ca, True)
    if rca is not None:
        rca.n = 3  # the call arm aliases the caller's object
    print("callers arm", call_arm(2, True), call_arm(2, False),
          call_arm(False, True), call_arm(False, False), ca.n)


def main() -> None:
    payloads()
    methods()
    callers()


# What a generic `T | None` result lends, by the method rule for a getter as
# for its method: fresh results off a live receiver, a method read off a
# temporary, `dict.get` forwarded, and a holder at a protocol parameter.
class Factory:
    def __init__(self, n: int32) -> None:
        self.n = n

    @property
    def fresh_prop(self) -> Own[C]:
        return C(self.n)

    def fresh_method(self) -> Own[C]:
        return C(self.n)


class H[T]:
    def __init__(self, x: T) -> None:
        self.x = x

    def get(self) -> T | None:
        return self.x

    @property
    def val(self) -> T | None:
        return self.x


def mk() -> Own[H[C]]:
    return H[C](C(12))


class Getter[T](Protocol):
    def get(self) -> T | None: ...


def accept[T](g: Getter[T], x: T) -> bool:
    return True


def look[K, V](d: dict[K, V], k: K) -> V | None:
    return d.get(k)  # dict.get's trait result forwarded  # tpyc: ok


def fresh() -> None:
    # a fresh result held past its temporary: the getter warns as its
    # method does (only the binding is tested, never read through)
    f = Factory(42)
    p1 = opt(f.fresh_method())  # tpyc: warning(/Result borrows from temporary argument/)
    p2 = opt(f.fresh_prop)  # tpyc: warning(/Result borrows from temporary argument/)
    print("lend fresh", p1 is not None, p2 is not None)


def temp_receiver() -> None:
    # a result read off a temporary receiver: the getter warns as its
    # method does (BUGS.md#readonly-borrow-of-temporary-receiver)
    p = mk().get()  # tpyc: warning(/Result borrows from temporary receiver/)
    q = mk().val  # tpyc: warning(/Result borrows from temporary receiver/)
    print("lend temp", p is not None, q is not None)


def dict_get() -> None:
    di = {"a": 1}
    dc = {"a": C(5)}
    r = look(dc, "a")
    if r is not None:
        r.n = 6  # the result is the dict's own object at a class
    print("lend dict", look(di, "a"), look(di, "zz"), dc["a"].n,
          look(dc, "zz") is None)


def protocol_param() -> None:
    # a holder whose `get` returns the trait meets a protocol's `T | None`
    print("lend proto", accept(H[C](C(1)), C(2)), accept(H[int32](3), 4))  # tpyc: ok


def main_lend() -> None:
    fresh()
    temp_receiver()
    dict_get()
    protocol_param()
