#pragma once
#include <cstdint>
#include <string>
#include <variant>
#include <vector>

struct Bag {
    std::vector<int32_t> v;
    int32_t size() const { return static_cast<int32_t>(v.size()); }
    void add(int32_t x) { v.push_back(x); }
};
struct Flag {
    bool on;
    bool is_on() const { return on; }
};
struct Lamp {
    bool lit;
};
struct Crate {
    int32_t n;
};
inline int32_t crate_count(const Crate& c) { return c.n; }
namespace shop {
struct Shelf {
    int32_t n;
    int32_t count() const { return n; }
};
}
// A truth dunder with a parameter the stub defaults.
struct Dflt {
    int32_t n;
    int32_t count(int32_t extra) const { return n + extra; }
};
// A C predicate returning int, which the stub declares `-> bool`.
struct CHandle {
    int fd;
    int is_open() const { return fd >= 0 ? 1 : 0; }
};
namespace tmpl {
template<typename T>
struct Box {
    bool has;
    bool full() const { return has; }
};
}
struct Flag2 {
    bool on;
    bool live() const { return on; }
};
using FlagAlias = Flag2;
// One C++ type, two bindings with opposite truth operations.
struct Dual {
    bool on;
    bool is_on() const { return on; }
    bool is_off() const { return !on; }
};
// A C++ class carrying its own truth beside the stub's renamed one, and an
// incidental `__len__` the stub does not bind.
namespace mixed {
struct Mixed {
    bool on;
    bool is_on() const { return on; }
    explicit operator bool() const { return on; }
    int __len__() const { return 1; }
};
}
namespace n {
struct Outer {
    struct Inner {
        bool b;
    };
};
}
inline std::string word() { return "w"; }
using IntVec = std::vector<int32_t>;
// A C++ class whose own truth is False, which its stub does not bind.
struct Lit {
    explicit operator bool() const { return false; }
    int32_t __len__() const { return 0; }
};
// Opaque handles: an incomplete struct, and a typedef of one.
struct Opaque2;
struct opaque_s;
typedef opaque_s HandleT;
inline Opaque2* mk_handle() {
    static int token;
    return reinterpret_cast<Opaque2*>(&token);
}
inline HandleT* mk_typedef() {
    static int token;
    return reinterpret_cast<HandleT*>(&token);
}
// The truth dunder's call as the explicit call resolves it (part_resolved).
struct Pick {
    int32_t val;
    bool test(int32_t n) const { return val == n; }
};
struct Ratio {
    int32_t val;
    int32_t test() const { return val; }
};
struct Idx {
    int32_t val;
    int32_t to_index() const { return val; }
};
// A C++ `__bool__` the stub does not bind, returning an incomplete type.
struct Pending;
struct Host {
    int32_t n;
    bool on() const { return n != 0; }
    const Pending& __bool__() const;
};
// A C++ class whose own truth is True, below a TPy `__len__`.
struct LitTrue {
    bool on;
    explicit operator bool() const { return true; }
};
// A C++ `__bool__` member opposite the stub's renamed one (part_erased).
struct Dual2 {
    bool on;
    bool value() const { return on; }
    bool __bool__() const { return !on; }
};
// Hosts the C++ type alone answers (part_erased): an `explicit operator
// bool` opposite a `__bool__` member, and a free `__bool__` returning a C
// `int`, which converts.
struct ConvOverBool {
    bool on;
    bool value() const { return on; }
    explicit operator bool() const { return on; }
    bool __bool__() const { return !on; }
};
struct IntFreeHost { int32_t n; };
inline int __bool__(const IntFreeHost& h) { return h.n; }
// An unrelated C++ `__index__` returning an incomplete type: boxing one
// into an `Any` never instantiates it (part_resolved).
struct PendingIdx;
struct IdxHost {
    int32_t n;
    const PendingIdx& __index__() const;
};
// A generic host whose member answers False, below a generic TPy subclass.
template<typename T>
struct Cell {
    bool held() const { return false; }
    int32_t count() const { return 0; }
};
// A list-deriving binding whose host type happens to have a `__bool__`
// member, which is not its TPy truth (the inherited list's is).
struct Bags : std::vector<int32_t> {
    bool __bool__() const { return true; }
};
// A host predicate returning a C int, bound through a template and a free
// function, both declared `-> bool`.
struct Number {
    int as_int() const { return 2; }
};
inline int number_value(const Number&) { return 2; }
// A free `__bool__` returning void, which no truth test can read, and a C++
// class declaring a recursive-union wrapper's member names without being
// one: the runtime's test passes over both to the class's own truth (part_handles).
struct VoidFreeHost {
    friend void __bool__(const VoidFreeHost&) {}
};
struct ValueNamedHost {
    using variant_type = int;
    int value = 0;
    explicit operator bool() const { return true; }
};
// The same names over a plain `std::variant`: still no wrapper.
struct VariantNamedHost {
    using variant_type = std::variant<int, float>;
    variant_type value = 0;
    explicit operator bool() const { return true; }
};
// An undecorated member binding whose host result is an int the stub
// declares bool.
struct HostRoot {
    bool __bool__() const { return false; }
    int flag() const { return 7; }
};
