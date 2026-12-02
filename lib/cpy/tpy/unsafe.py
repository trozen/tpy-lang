"""
TurboPython unsafe pointer operations (tpy.unsafe).

CPython implementations of unsafe pointer operations. These simulate
the C++ pointer arithmetic that the compiler generates.
"""

from __future__ import annotations
from tpy import Ptr, _ConstPtr, _Ptr, take_ptr


def _target(p):
    # The pointer's storage, null included: these operations never
    # dereference, so a null pointer must not raise as `deref(p)` does.
    if p is None:
        return None
    return p._obj if hasattr(p, '_obj') else p.__deref__()


# ---------------------------------------------------------------------------
# Heap simulation helpers for unsafe_alloc / unsafe_alloc_n
# ---------------------------------------------------------------------------

class _HeapSlot:
    """Single-element heap slot. Delegates attribute access to stored value."""
    __slots__ = ('_value',)
    # Marks the slot as the ALLOCATION rather than a value, so tpy.copy() over
    # a Ptr into one copies the payload instead of the cell.
    __tpy_heap_slot__ = True

    def __init__(self):
        object.__setattr__(self, '_value', None)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_value'), name)

    def __setattr__(self, name, value):
        if name == '_value':
            object.__setattr__(self, name, value)
        else:
            setattr(object.__getattribute__(self, '_value'), name, value)

    def __getitem__(self, index):
        return object.__getattribute__(self, '_value')

    def __setitem__(self, index, value):
        object.__setattr__(self, '_value', value)

    def __eq__(self, other):
        v = object.__getattribute__(self, '_value')
        ov = object.__getattribute__(other, '_value') if isinstance(other, _HeapSlot) else other
        return v == ov

    def __lt__(self, other):
        v = object.__getattribute__(self, '_value')
        ov = object.__getattribute__(other, '_value') if isinstance(other, _HeapSlot) else other
        return v < ov

    def __le__(self, other):
        v = object.__getattribute__(self, '_value')
        ov = object.__getattribute__(other, '_value') if isinstance(other, _HeapSlot) else other
        return v <= ov

    def __gt__(self, other):
        v = object.__getattribute__(self, '_value')
        ov = object.__getattribute__(other, '_value') if isinstance(other, _HeapSlot) else other
        return v > ov

    def __ge__(self, other):
        v = object.__getattribute__(self, '_value')
        ov = object.__getattribute__(other, '_value') if isinstance(other, _HeapSlot) else other
        return v >= ov

    def __hash__(self):
        return hash(object.__getattribute__(self, '_value'))

    def __str__(self):
        return str(object.__getattribute__(self, '_value'))

    def __repr__(self):
        return repr(object.__getattribute__(self, '_value'))

    def __format__(self, spec):
        return format(object.__getattribute__(self, '_value'), spec)


class _HeapArray:
    """Multi-element heap storage. Delegates attribute access to element 0."""
    # A pointer into the allocation reads element 0 (`tpy._pointee`).
    __tpy_element_backing__ = True
    __slots__ = ('_slots',)

    def __init__(self, count):
        object.__setattr__(self, '_slots', [None] * count)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_slots')[0], name)

    def __setattr__(self, name, value):
        if name == '_slots':
            object.__setattr__(self, name, value)
        else:
            setattr(object.__getattribute__(self, '_slots')[0], name, value)

    def __getitem__(self, index):
        return object.__getattribute__(self, '_slots')[index]

    def __setitem__(self, index, value):
        object.__getattribute__(self, '_slots')[index] = value


class _HeapArrayView:
    """Offset view into a _HeapArray. Created by unsafe_ptr_add."""
    # A pointer into the allocation reads element 0 (`tpy._pointee`).
    __tpy_element_backing__ = True
    __slots__ = ('_slots', '_offset')

    def __init__(self, slots, offset):
        object.__setattr__(self, '_slots', slots)
        object.__setattr__(self, '_offset', offset)

    def __getattr__(self, name):
        slots = object.__getattribute__(self, '_slots')
        off = object.__getattribute__(self, '_offset')
        return getattr(slots[off], name)

    def __setattr__(self, name, value):
        if name in ('_slots', '_offset'):
            object.__setattr__(self, name, value)
        else:
            slots = object.__getattribute__(self, '_slots')
            off = object.__getattribute__(self, '_offset')
            setattr(slots[off], name, value)

    def __getitem__(self, index):
        slots = object.__getattribute__(self, '_slots')
        off = object.__getattribute__(self, '_offset')
        return slots[off + index]

    def __setitem__(self, index, value):
        slots = object.__getattribute__(self, '_slots')
        off = object.__getattribute__(self, '_offset')
        slots[off + index] = value


# ---------------------------------------------------------------------------
# Pointer operations
# ---------------------------------------------------------------------------

class _StrBytes:
    """A str read as TPy stores it -- UTF-8 bytes, NUL-terminated -- from
    byte `offset` on: element `i` is the char at that byte."""
    __slots__ = ('data', 'offset')

    def __init__(self, data: bytes, offset: int = 0):
        self.data = data
        self.offset = offset

    def __getitem__(self, index: int) -> str:
        i = self.offset + index
        return chr(self.data[i]) if 0 <= i < len(self.data) else '\0'

    def at(self, delta: int) -> '_StrBytes':
        return _StrBytes(self.data, self.offset + delta)

    def text(self, size: 'int | None' = None) -> str:
        """The text from here: `size` bytes, else up to the NUL."""
        rest = self.data[self.offset:]
        if size is not None:
            rest = rest[:size]
        else:
            rest = rest.split(b'\0', 1)[0]
        return rest.decode('utf-8', 'surrogateescape')


def _str_storage(s: str) -> _StrBytes:
    return _StrBytes(s.encode('utf-8', 'surrogateescape'))


class _FirstElementText:
    """The text of a pointer to a container's first element: TPy's
    `unsafe_ptr` points at element 0, so it prints that element, while the
    pointer keeps the whole container for unsafe_load / unsafe_store."""

    def _first(self):
        obj = object.__getattribute__(self, '_obj')
        return None if obj is None else obj[0]

    def __str__(self):
        return str(self._first())

    def __repr__(self):
        return repr(self._first())

    def __format__(self, spec):
        return format(self._first(), spec)

    def __bool__(self):
        # A str's element is a char, a one-character str (NUL included).
        obj = object.__getattribute__(self, '_obj')
        if isinstance(obj, _StrBytes):
            return True
        try:
            return bool(obj[0])
        except IndexError:
            # An empty container's element pointer is null, as compiled.
            return False

    def __copy__(self):
        return type(self)(self._obj)

    def __deepcopy__(self, memo):
        return type(self)(self._obj)

    def _advance(self, delta: int):
        obj = self._obj
        if isinstance(obj, _StrBytes):
            return type(self)(obj.at(delta))
        return type(self)(_element_view(obj, delta))


def _element_view(obj, delta: int):
    """`obj` read from element `delta` on, writes reaching `obj`."""
    if isinstance(obj, _HeapArrayView):
        return _HeapArrayView(object.__getattribute__(obj, '_slots'),
                              object.__getattribute__(obj, '_offset') + delta)
    return _HeapArrayView(obj, delta)


class _FirstElementPtr(_FirstElementText, _Ptr):
    pass


class _FirstElementConstPtr(_FirstElementText, _ConstPtr):
    pass


def unsafe_ptr(container):
    """Get a raw pointer from a container or string."""
    if isinstance(container, str):
        return _FirstElementConstPtr(_str_storage(container))
    if isinstance(container, list):
        return _FirstElementPtr(container)
    if hasattr(container, '_data'):
        return _FirstElementPtr(container._data)
    return _FirstElementPtr(container)


def unsafe_load(p, offset: int):
    """Read a value through a pointer at offset."""
    obj = _target(p)
    if isinstance(p, _CStrPtr):
        # A C string's element is a `uint8`, the NUL terminator 0.
        return ord(obj[offset])
    return obj[offset]


def unsafe_store(p, offset: int, value) -> None:
    """Write a value through a pointer at offset."""
    obj = _target(p)
    obj[offset] = value


def unsafe_copy_n(dest, src, count: int) -> None:
    """Copy N elements between pointers."""
    dest_obj = _target(dest)
    src_obj = _target(src)
    for i in range(count):
        dest_obj[i] = src_obj[i]


def unsafe_const_cast(p):
    """Remove const from a pointer (Ptr[readonly[T]] -> Ptr[T])."""
    obj = _target(p)
    if isinstance(p, _CStrPtr):
        return _CStrPtr(obj)
    if isinstance(p, _FirstElementText):
        return _FirstElementPtr(obj)
    return take_ptr(obj)


def unsafe_ptr_add(p, delta: int):
    """Advance a pointer by a signed element offset."""
    # A proxy pointing at one element of its storage (a C string's byte, a
    # container's element) advances to the element `delta` on.
    advance = getattr(type(p), '_advance', None)
    if advance is not None:
        return advance(p, int(delta))
    obj = _target(p)
    if isinstance(obj, _HeapArray):
        return take_ptr(_HeapArrayView(object.__getattribute__(obj, '_slots'), int(delta)))
    if isinstance(obj, _HeapArrayView):
        slots = object.__getattribute__(obj, '_slots')
        off = object.__getattribute__(obj, '_offset')
        return take_ptr(_HeapArrayView(slots, off + int(delta)))
    return p


def unsafe_ptr_diff(p1, p2) -> int:
    """Distance between two pointers in elements."""
    return 0


def unsafe_cast(p):
    """Reinterpret a pointer as a different pointee type."""
    return p


class _SubscriptableAlloc:
    """Callable that also supports subscript syntax: unsafe_alloc[T]()."""
    def __call__(self):
        return take_ptr(_HeapSlot())
    def __getitem__(self, type_arg):
        return self

unsafe_alloc = _SubscriptableAlloc()


class _SubscriptableAllocN:
    """Callable that also supports subscript syntax: unsafe_alloc_n[T](count)."""
    def __call__(self, count: int):
        return take_ptr(_HeapArray(int(count)))
    def __getitem__(self, type_arg):
        return self

unsafe_alloc_n = _SubscriptableAllocN()


def unsafe_free(p) -> None:
    """Free raw memory allocated by unsafe_alloc/unsafe_alloc_n."""
    pass


def unsafe_init(p, value) -> None:
    """Placement-new: construct an object at a pointer location."""
    obj = _target(p)
    obj[0] = value


def unsafe_move_out(p):
    """Move a value out of a pointer location without calling destructor."""
    obj = _target(p)
    val = obj[0]
    obj[0] = None
    return val


def unsafe_drop(p) -> None:
    """Call destructor on an object at a pointer location."""
    obj = _target(p)
    obj[0] = None


def unsafe_take(value):
    """Heap-allocate and move-in a value (alloc + init combined)."""
    slot = _HeapSlot()
    slot[0] = value
    return take_ptr(slot)


def unsafe_release(p) -> None:
    """Destruct and free a heap-allocated value (drop + free combined)."""
    obj = _target(p)
    obj[0] = None


def unsafe_replace(p, value):
    """Replace the heap-stored value at p, returning the live slot pointer."""
    obj = _target(p)
    obj[0] = value
    return p


def unsafe_transfer_ownership(p):
    """Adopt the heap-stored value at p as an owned value; clears the slot."""
    obj = _target(p)
    val = obj[0]
    obj[0] = None
    return val


class _CStrPtr(_ConstPtr):
    """`unsafe_cstr(s)`: a pointer to one byte of the string's UTF-8
    storage (`_StrBytes`), which past the last is the terminating NUL."""

    def __init__(self, data: _StrBytes):
        super().__init__(data)

    def __bool__(self) -> bool:
        return self._obj[0] != '\0'

    def _advance(self, delta: int):
        return _CStrPtr(self._obj.at(delta))

    def __copy__(self):
        return _CStrPtr(self._obj)

    def __deepcopy__(self, memo):
        return _CStrPtr(self._obj)


def unsafe_cstr(s: str):
    """Borrow an owned String as a null-terminated C string."""
    return _CStrPtr(_str_storage(s))


def unsafe_str_from_cstr(p) -> str:
    """Read a null-terminated C string into an owned str."""
    obj = _target(p)
    if isinstance(obj, _StrBytes):
        return obj.text()
    return obj if isinstance(obj, str) else ''.join(obj)


def unsafe_str_view(p, size: int) -> str:
    """Create a string view from a Ptr[char] and length."""
    obj = _target(p)
    if isinstance(obj, _StrBytes):
        return obj.text(size)
    return ''.join(obj[i] for i in range(size))
