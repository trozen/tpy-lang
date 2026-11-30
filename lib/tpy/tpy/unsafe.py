__tpy__ = {"mod": "native"}
from ._bootstrap._decorators import dispatch
from tpy.extern import native, cpp_template
from tpy import Ptr, Own, int8, int16, int32, int64, uint8, uint16, uint32, uint64, float32, StrView, String, char, Array, readonly

# unsafe_ptr: get a raw pointer from a container or string. The `str`
# overload points at view storage that is NOT null-terminated -- use
# unsafe_cstr() when handing a string to a C function.
@dispatch
@cpp_template("{0}.data()")
def unsafe_ptr(s: str) -> Ptr[readonly[char]]: ...

@dispatch
@cpp_template("{0}.data()")
def unsafe_ptr[T, N: int](a: Array[T, N]) -> Ptr[T]: ...

@dispatch
@cpp_template("{0}.data()")
def unsafe_ptr[T](l: list[T]) -> Ptr[T]: ...

@dispatch
@cpp_template("{0}.data()")
def unsafe_ptr(b: bytes) -> Ptr[readonly[uint8]]: ...

# unsafe_cast: reinterpret a pointer as a different pointee type
# TODO: add @compiler_check decorator to make sema validation visible here
# (currently keyed on qualified_name in calls.py: const-safety, type hint checks)
#
# Uses `{cpp}` (the return-type spelling) rather than `{T}*` so the
# PtrType -> void* special-case for `T = None` is preserved -- bare
# `{T}*` substitutes T via to_cpp_stored() and produces
# `std::monostate*`, defeating the opaque-pointer-for-@native-C-interop
# convention of `Ptr[None]`.
@dispatch
@cpp_template("reinterpret_cast<{cpp}>({0})")
def unsafe_cast[T, U](p: Ptr[U]) -> Ptr[T]: ...

@dispatch
@cpp_template("reinterpret_cast<{cpp}>({0})")
def unsafe_cast[T, U](p: Ptr[readonly[U]]) -> Ptr[readonly[T]]: ...

# unsafe_load: read a value through a pointer at offset
@dispatch
@cpp_template("{0}[{1}]")
def unsafe_load[T](p: Ptr[T], offset: uint32) -> Own[T]: ...

@dispatch
@cpp_template("{0}[{1}]")
def unsafe_load[T](p: Ptr[readonly[T]], offset: uint32) -> Own[T]: ...

# unsafe_store: move a value into the pointee at offset. `Own[T]` (not a borrow):
# the pointee is owned storage, so a borrowed reference-type value would be copied
# where the source stays aliased -- consuming it keeps the copy from being silent.
@cpp_template("{0}[{1}] = {2}")
def unsafe_store[T](p: Ptr[T], offset: uint32, value: Own[T]) -> None: ...

# unsafe_copy_n: copy N elements between pointers
@dispatch
@cpp_template("std::copy_n({1}, {2}, {0})")
def unsafe_copy_n[T](dest: Ptr[T], src: Ptr[T], count: uint32) -> None: ...

@dispatch
@cpp_template("std::copy_n({1}, {2}, {0})")
def unsafe_copy_n[T](dest: Ptr[T], src: Ptr[readonly[T]], count: uint32) -> None: ...

# unsafe_const_cast: remove const from a pointer
@cpp_template("const_cast<::tpy::storage_t<{T}>*>({0})")
def unsafe_const_cast[T](p: Ptr[readonly[T]]) -> Ptr[T]: ...

# unsafe_ptr_add: advance a pointer by a signed element offset
@dispatch
@cpp_template("({0} + {1})")
def unsafe_ptr_add[T](p: Ptr[T], delta: int64) -> Ptr[T]: ...

@dispatch
@cpp_template("({0} + {1})")
def unsafe_ptr_add[T](p: Ptr[readonly[T]], delta: int64) -> Ptr[readonly[T]]: ...

# unsafe_ptr_diff: distance between two pointers in elements
@dispatch
@cpp_template("static_cast<int64_t>({0} - {1})")
def unsafe_ptr_diff[T](p1: Ptr[T], p2: Ptr[T]) -> int64: ...

@dispatch
@cpp_template("static_cast<int64_t>({0} - {1})")
def unsafe_ptr_diff[T](p1: Ptr[readonly[T]], p2: Ptr[readonly[T]]) -> int64: ...

# unsafe_alloc: allocate raw memory for a single element
@cpp_template("static_cast<::tpy::storage_t<{T}>*>(::operator new(sizeof(::tpy::storage_t<{T}>), std::align_val_t(alignof(::tpy::storage_t<{T}>))))")
def unsafe_alloc[T]() -> Ptr[T]: ...

# unsafe_alloc_n: allocate raw memory for N elements
@cpp_template("static_cast<::tpy::storage_t<{T}>*>(::operator new(sizeof(::tpy::storage_t<{T}>) * {0}, std::align_val_t(alignof(::tpy::storage_t<{T}>))))")
def unsafe_alloc_n[T](count: uint32) -> Ptr[T]: ...

# unsafe_free: free raw memory
@cpp_template("::operator delete({0}, std::align_val_t(alignof(::tpy::storage_t<{T}>)))")
def unsafe_free[T](p: Ptr[T]) -> None: ...

# unsafe_init: placement-new construct an object
@cpp_template("::new(static_cast<void*>({0})) ::tpy::storage_t<{T}>({1})")
def unsafe_init[T](p: Ptr[T], value: Own[T]) -> None: ...

# unsafe_drop: call destructor
@native("tpy::destroy_at")
def unsafe_drop[T](p: Ptr[T]) -> None: ...

# unsafe_take: heap-allocate and move-in a value (combined alloc + init).
# Abstract-T case is handled by C++ overload resolution: heap_take has
# both a T&& primary and a unique_ptr<T> overload.
@native("tpy::heap_take")
def unsafe_take[T](value: Own[T]) -> Ptr[T]: ...

# unsafe_release: destruct and free a heap-allocated T (combined drop + free).
@native("tpy::heap_release")
def unsafe_release[T](p: Ptr[T]) -> None: ...

# unsafe_replace: replace the heap-stored T at p with value, returning the
# live slot pointer. Caller must write the returned pointer back to its
# storage slot -- for abstract @dynamic T the slot changes.
# Precondition: value must not alias *p.
@native("tpy::heap_replace")
def unsafe_replace[T](p: Ptr[T], value: Own[T]) -> Ptr[T]: ...

# unsafe_transfer_ownership: adopt a heap-allocated Ptr[T] as Own[T].
# After the call the input pointer is invalidated.
@native("tpy::transfer_ownership")
def unsafe_transfer_ownership[T](p: Ptr[T]) -> Own[T]: ...

# unsafe_move_out: move a value out of a pointer location
@cpp_template("std::move(*{0})")
def unsafe_move_out[T](p: Ptr[T]) -> Own[T]: ...

# unsafe_read_*: read typed values from a byte buffer at a byte offset.
# Uses reinterpret_cast -- safe on little-endian targets (x86, ARM).
@cpp_template("*reinterpret_cast<const int8_t*>({0}.data() + {1})")
def unsafe_read_i8(data: bytes, offset: int32) -> int8: ...

@cpp_template("({0})[{1}]")
def unsafe_read_u8(data: bytes, offset: int32) -> uint8: ...

@cpp_template("*reinterpret_cast<const int16_t*>({0}.data() + {1})")
def unsafe_read_i16(data: bytes, offset: int32) -> int16: ...

@cpp_template("*reinterpret_cast<const uint16_t*>({0}.data() + {1})")
def unsafe_read_u16(data: bytes, offset: int32) -> uint16: ...

@cpp_template("*reinterpret_cast<const int32_t*>({0}.data() + {1})")
def unsafe_read_i32(data: bytes, offset: int32) -> int32: ...

@cpp_template("*reinterpret_cast<const uint32_t*>({0}.data() + {1})")
def unsafe_read_u32(data: bytes, offset: int32) -> uint32: ...

@cpp_template("*reinterpret_cast<const int64_t*>({0}.data() + {1})")
def unsafe_read_i64(data: bytes, offset: int32) -> int64: ...

@cpp_template("*reinterpret_cast<const uint64_t*>({0}.data() + {1})")
def unsafe_read_u64(data: bytes, offset: int32) -> uint64: ...

@cpp_template("*reinterpret_cast<const float*>({0}.data() + {1})")
def unsafe_read_f32(data: bytes, offset: int32) -> float32: ...

@cpp_template("*reinterpret_cast<const double*>({0}.data() + {1})")
def unsafe_read_f64(data: bytes, offset: int32) -> float: ...

@native("tpy::bytes_read_sub")
def unsafe_read_bytes(data: bytes, offset: int32, count: int32) -> bytes: ...

# unsafe_str_view: create a StrView from a pointer and length
@dispatch
@cpp_template("std::string_view({0}, {1})")
def unsafe_str_view(p: Ptr[char], size: uint32) -> StrView: ...

@dispatch
@cpp_template("std::string_view({0}, {1})")
def unsafe_str_view(p: Ptr[readonly[char]], size: uint32) -> StrView: ...

# unsafe_str_from_cstr: read a null-terminated C string into an owned TPy
# str. Caller ensures the pointer is valid and there is a \0 within the
# intended range. Typical use: wrap a `const char*` returned by a libc
# call (strerror, inet_ntop, gai_strerror, ...).
@cpp_template("std::string(reinterpret_cast<const char*>({0}))")
def unsafe_str_from_cstr(p: Ptr[readonly[uint8]]) -> str: ...

# unsafe_cstr: borrow an owned String as a null-terminated C string. The
# outbound half of the unsafe_str_from_cstr pair. The String parameter
# names the form that is actually safe to borrow -- owned, so its buffer
# is null-terminated and outlives the call -- but it does not ENFORCE it:
# a str argument converts, and what the pointer then addresses is the
# conversion's temporary.
#
# The result borrows the argument's buffer and, like every unsafe_ptr
# overload, is not tracked: it stays valid only as long as that buffer
# does. Passing a `str` (or a literal) converts, so the string the pointer
# points into dies with the enclosing expression -- hold the pointer past
# that statement only when the argument was a String the caller owns, and
# only while that String is neither mutated nor reallocated.
@native("tpy::cstr")
def unsafe_cstr(s: String) -> Ptr[readonly[uint8]]: ...

# unsafe_str_from_buf: build an owned TPy str from a raw byte buffer of
# `size` bytes. No null terminator required. Typical use: decode the
# written portion of a pre-sized output buffer (pcre2 substitute, iconv,
# ...). Companion to unsafe_str_view above -- that one borrows, this one
# copies into owned storage.
@cpp_template("std::string(reinterpret_cast<const char*>({0}), static_cast<size_t>({1}))")
def unsafe_str_from_buf(p: Ptr[readonly[uint8]], size: uint64) -> str: ...

# unsafe_bytes_from_buf: construct an owned bytes from a raw byte buffer
# of `size` bytes. Caller ensures the pointer + range is valid for read.
# CPython's `bytes()` does not accept raw pointers (no buffer protocol
# exposure at that layer), so this can't be a bytes constructor overload;
# it lives here alongside other raw-memory constructors.
@native("tpy::bytes_from_buf")
def unsafe_bytes_from_buf(p: Ptr[uint8], size: uint64) -> bytes: ...
