# A Ptr's truth is an Optional's: null is false, else the pointee's truth.
from typing import Any
from tpy import Ptr, take_ptr, int32, String, Truthy, Representable
from tpy.mem import UninitArrayStorage, UninitStorage
from tpy.unsafe import unsafe_alloc, unsafe_alloc_n, unsafe_free, unsafe_ptr_add, unsafe_store, unsafe_cstr, unsafe_const_cast, unsafe_load, unsafe_ptr
from fixtures import Plain, Flag


def ptr_truth(p: Ptr[Flag]) -> bool:
    return bool(p)  # tpyc: ok


def guarded_truth(p: Ptr[Flag]) -> bool:
    # narrowed non-null: the pointee's test, no second null check
    return p is not None and bool(p)  # tpyc: ok


def plain_truth(p: Ptr[Plain]) -> bool:
    return bool(p)


def basics() -> None:
    off = Flag(False)
    on = Flag(True)
    print("ptr", ptr_truth(Ptr[Flag]()), ptr_truth(take_ptr(off)), ptr_truth(take_ptr(on)))  # tpyc: ok
    print("ptr guarded", guarded_truth(Ptr[Flag]()), guarded_truth(take_ptr(off)), guarded_truth(take_ptr(on)))
    pl = Plain(0)
    print("ptr plain", plain_truth(take_ptr(pl)), plain_truth(Ptr[Plain]()))
    # filter(None, ...) keeps the pointers whose pointee is true
    ps: list[Ptr[Flag]] = []
    ps.append(take_ptr(off))
    ps.append(take_ptr(on))
    ps.append(Ptr[Flag]())
    print("ptr filter", len(list(filter(None, ps))))  # tpyc: ok
    p = take_ptr(off)
    if not p:
        print("ptr not")
    # the pointee's later state is what the test reads
    off.on = True
    if p:
        print("ptr if")
    q = Ptr[None]()
    print("ptr none", bool(q))


def ptr_truthy(p: Representable) -> bool:
    # Ptr defines __bool__
    if isinstance(p, Truthy):
        return True
    return False


def backings() -> None:
    # the compiled pointer and the CPython stub read the same pointee
    h = unsafe_alloc[int32]()
    unsafe_store(h, 0, 0)
    print("ptr heap slot", bool(h))
    unsafe_free(h)
    arr = unsafe_alloc_n[int32](2)
    unsafe_store(arr, 0, 0)
    unsafe_store(arr, 1, 7)
    print("ptr heap array", bool(arr), bool(unsafe_ptr_add(arr, 1)))
    unsafe_free(arr)
    st = UninitArrayStorage[int32, 2]()
    st.init0(0)
    st.init(1, 1)
    # the storage object itself is true; its element pointer reads element 0
    print("ptr array storage", bool(take_ptr(st)), bool(st.ptr()))
    # an advanced element pointer reads the element it points at
    print("ptr array storage add", bool(unsafe_ptr_add(st.ptr(), 1)))
    st.drop0()
    st.drop(1)
    one = UninitStorage[int32]()
    one.construct(0)
    print("ptr slot", bool(one.ptr()))
    one.reset()
    empty = String("")
    nul = String("\0x")
    word = String("x")
    # a C string's first byte: the terminator of an empty string, then NUL
    print("ptr cstr", bool(unsafe_cstr(empty)), bool(unsafe_cstr(nul)), bool(unsafe_cstr(word)))
    # a cast keeps the byte; an advanced pointer reads the next one
    p = unsafe_cstr(nul)
    print("ptr cstr cast add", bool(unsafe_const_cast(p)), bool(unsafe_ptr_add(p, 1)), bool(unsafe_ptr_add(unsafe_cstr(word), 1)))


class ArgFlag:
    def __bool__(self, flag: bool) -> bool:
        return flag


def explicit_arg(p: Ptr[ArgFlag]) -> bool:
    # the explicit call through a pointer is the pointee's own method
    return p.__bool__(True)  # tpyc: ok


def empty_elements(xs: list[int32], bs: bytes) -> str:
    # an empty container's element pointer is null
    return f"{bool(unsafe_ptr(xs))} {bool(unsafe_ptr(bs))}"  # tpyc: ok


def explicit_and_ends() -> None:
    a = ArgFlag()
    print("ptr explicit arg", explicit_arg(take_ptr(a)))
    xs: list[int32] = []
    print("ptr empty element", empty_elements(xs, b""))
    # the byte past a C string's last one is its terminator, a zero uint8
    s = String("A")
    print("ptr cstr load", bool(unsafe_load(unsafe_cstr(s), 1)), bool(unsafe_load(unsafe_cstr(s), 0)))  # tpyc: ok


def ints() -> None:
    zero = 0
    one = 1
    pz = take_ptr(zero)
    print("ptr int", bool(pz), bool(take_ptr(one)), ptr_truthy(pz))
    ps: list[Ptr[int32]] = []
    ps.append(pz)
    ps.append(take_ptr(one))
    print("ptr int filter", len(list(filter(None, ps))))
    off = Flag(False)
    a: Any = take_ptr(off)
    print("ptr any", bool(a))
    # an Any boxing a pointer to a builtin: the pointee's truth
    az: Any = take_ptr(zero)  # tpyc: ok
    ao: Any = take_ptr(one)
    print("ptr any int", bool(az), bool(ao))


def ptr_int_if(p: Ptr[int32]) -> bool:
    # a pointer to a builtin in an `if` head: present and the pointee's truth
    if p:  # tpyc: ok
        return True
    return False


def ptr_int_not(p: Ptr[int32]) -> bool:
    return not p  # tpyc: ok


def ptr_int_ternary(p: Ptr[int32]) -> int32:
    return 1 if p else 0  # tpyc: ok


class Items(list[int32]):
    pass


def ptr_opt_base(p: Ptr[Items | None]) -> bool:
    # a pointer to an Optional of a list subclass: present, then the list's
    return bool(p)  # tpyc: ok


def int_positions() -> None:
    zero = 0
    one = 1
    print("ptr int if", ptr_int_if(take_ptr(zero)), ptr_int_if(take_ptr(one)), ptr_int_if(Ptr[int32]()))
    print("ptr int not", ptr_int_not(take_ptr(zero)), ptr_int_not(take_ptr(one)), ptr_int_not(Ptr[int32]()))
    print("ptr int ternary", ptr_int_ternary(take_ptr(zero)), ptr_int_ternary(take_ptr(one)))
    # only the null pointer: `take_ptr` of an Optional does not lower
    print("ptr opt base", ptr_opt_base(Ptr[Items | None]()))


class PtrHolder:
    p: Ptr[Flag]

    def __init__(self, p: Ptr[Flag]) -> None:
        self.p = p

    def explicit_call(self) -> bool:
        # the pointee's own call behind the written null test
        return self.p is not None and self.p.__bool__()  # tpyc: ok


class Ix:
    def __index__(self) -> int32:
        return 5


def box_ptr(p: Ptr[Ix]) -> Any:
    # a pointer boxed into Any is no integer to a length read
    return p  # tpyc: ok


def box_opt(o: Ix | None) -> Any:
    return o  # tpyc: ok


def fields() -> None:
    on = Flag(True)
    off = Flag(False)
    hs = [PtrHolder(take_ptr(on)), PtrHolder(take_ptr(off)), PtrHolder(Ptr[Flag]())]
    # a Ptr field read and tested where it is stored
    print("ptr field", [bool(h.p) for h in hs], [h.explicit_call() for h in hs])  # tpyc: ok
    # the pointee's later state is what both read
    off.on = True
    print("ptr field after", bool(hs[1].p), hs[1].explicit_call())
    x = Ix()
    print("ptr boxed", bool(box_ptr(take_ptr(x))), bool(box_opt(x)), bool(box_opt(None)))


def main() -> None:
    fields()
    basics()
    backings()
    explicit_and_ends()
    ints()
    int_positions()

