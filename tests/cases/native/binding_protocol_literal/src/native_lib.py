# Bindings whose parameter is the structural protocol `Sized`.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Sized
from tpy import int32, readonly
from tpy.extern import cpp_template, native


@native("ext_len")
def ext_len(s: Sized) -> int32: ...


@readonly
@native("ext_len_ro")
def ext_len_ro(s: Sized) -> int32: ...


@native
class Reader:
    n: int32
    def __init__(self) -> None: ...
    def read_mut(self, s: Sized) -> int32: ...
    @readonly
    def read(self, s: Sized) -> int32: ...
    @readonly
    def __getitem__(self, s: Sized) -> int32: ...
    def __delitem__(self, s: Sized) -> None: ...


@native
class Bag:
    def __init__(self) -> None: ...
    @readonly
    def __contains__(self, s: Sized) -> bool: ...


@native
class BagMut:
    def __init__(self) -> None: ...
    def __contains__(self, s: Sized) -> bool: ...


@native
class ViewReader:
    def __init__(self) -> None: ...
    @readonly
    def read(self, s: Sized) -> int32: ...


@cpp_template("ext_len({0})")
def ext_len_tpl(s: Sized) -> int32: ...


@native
class NamedBag:
    def __init__(self) -> None: ...
    @readonly
    @native("has")
    def __contains__(self, s: Sized) -> bool: ...


@native
class RwBag:
    def __init__(self) -> None: ...
    @readonly(False)
    def __contains__(self, s: Sized) -> bool: ...


@native
class EqBag:
    def __init__(self) -> None: ...
    @readonly
    def __eq__(self, s: Sized) -> bool: ...


@native
class FreeBag:
    n: int32
    def __init__(self) -> None: ...
    @readonly
    @native("free_has", function=True)
    def __contains__(self, s: Sized) -> bool: ...
    @native("free_del", function=True)
    def __delitem__(self, s: Sized) -> None: ...
