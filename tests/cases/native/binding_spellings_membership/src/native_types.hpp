#pragma once
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <vector>

// `take` has only the rvalue overload an `Own[Node]` twin declares; `keep`
// has an lvalue overload too that would write the caller's object.
struct Node { int32_t v; };
struct Sink {
    int32_t got = 0;
    void take(Node&& n) { got = n.v; n.v = -1; }
    void keep(Node&& n) { got = n.v; n.v = -1; }
    void keep(Node& n) { got = n.v; n.v = -1; }
    void take_i(int32_t i) { got = i; }
    void take_s(std::string s) { got = static_cast<int32_t>(s.size()); }
};


// Membership by every spelling; `OwnBag` takes the needle over (and
// spoils it, so a caller copy shows).
struct Bag {
    bool __contains__(int32_t x) { return x == 1; }
    bool has(int32_t x) { return x == 1; }
};
struct BareBag : Bag {};
struct NamedBag : Bag {};
struct TmplBag : Bag {};
struct OwnBag {
    bool __contains__(Node&& n) { bool r = n.v == 3; n.v = 99; return r; }
};
struct OwnFreeBag {};
inline bool own_bag_has(OwnFreeBag&, Node&& n) { bool r = n.v == 3; n.v = 99; return r; }
template <class T> struct OwnGenBag {
    bool has(T&& n) { bool r = n.v == 3; n.v = 99; return r; }
};
struct OptBag {
    bool __contains__(const Node* n) const { return n != nullptr && n->v == 3; }
};
struct WideBag {
    bool __contains__(int64_t v) const { return v == 5000000000LL || v == 3; }
};
struct UnnamedFreeBag {};
inline bool __contains__(const UnnamedFreeBag&, int32_t x) { return x == 3; }
struct OwnTmplBag {};
inline bool own_tmpl_has(OwnTmplBag&, Node&& n) { bool r = n.v == 3; n.v = 99; return r; }
struct MutBag {};
inline bool mut_has(const MutBag&, Node& n) { n.v = 77; return true; }
struct BumpBag { template <class B> bool has_bumped(B& b) const { b.bump(); return true; } };
struct RoBag { bool ro_has(const Node& n) const { return n.v == 3; } };


// A renamed `@dispatch` member: a bare `const char*` would bind `bool`.
struct PinBag {
    bool pin_has(std::string_view) const { return true; }
    bool pin_has(bool) const { return false; }
};

// A free-function `__contains__` set C++ picks among again: the `str`
// variant answers true, the `bool` one false.
struct FreePinBag {};
inline bool free_pin_has(const FreePinBag&, std::string_view) { return true; }
inline bool free_pin_has(const FreePinBag&, bool) { return false; }

// `@pure` membership whose needle is never touched: the narrowing a test
// keeps is all that differs.
struct PureBagP { template <class C> bool __contains__(C&& c) const { return true; } };
struct PureBagC { template <class C> bool __contains__(C&& c) const { return true; } };
struct PureBagR { template <class C> bool __contains__(const C& c) const { return true; } };

// A named binding's iterator over a list (part_narrowing `walk`).
struct WalkIt {
    const std::vector<int32_t>* xs;
    std::size_t i = 0;
    WalkIt& __iter__() { return *this; }
    std::optional<int32_t> __next__() {
        if (i < xs->size()) return (*xs)[i++];
        return std::nullopt;
    }
};
template <class V> WalkIt walk_impl(V& xs) { return WalkIt{&xs}; }

