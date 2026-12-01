#pragma once
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <vector>

// The TPy override of a C++ virtual is emitted without `override`
// (BUGS.md#native-virtual-override-unmarked).
#pragma GCC diagnostic ignored "-Wsuggest-override"

// A C++ virtual base: an override reached through `super()` must not
// dispatch back to itself.
struct Shape {
    virtual ~Shape() = default;
    virtual int32_t area() { return 1; }
    virtual int32_t named_area() { return 2; }
};
inline int32_t area_free(Shape& s) { return s.Shape::area(); }

struct Vec2 {
    int32_t x;
    int32_t y;
    static Vec2 zero() { return Vec2{0, 0}; }
    static Vec2 zero_bare() { return Vec2{0, 0}; }
};
inline Vec2 zero_free() { return Vec2{0, 0}; }
struct Ops {};
inline int32_t take_plain(int32_t x) { return x * 100; }
inline bool ops_has(const Ops&, int32_t x) { return x == 3; }

// Writes through what it is lent.
struct Cell { int32_t v; };
struct Mutator {
    template <class It> void change(It&& it) {
        auto c = it.__next__();
        if (c) c.value().get().v = 7;
    }
    void fill(std::span<Cell> s) { for (auto& c : s) c.v = 8; }
    template <class C> int32_t size_of(C&& c) {
        return static_cast<int32_t>(std::size(c));
    }
    template <class It> int32_t count(It&& it) {
        int32_t n = 0;
        while (it.__next__()) ++n;
        return n;
    }
};

inline int32_t eq_calls = 0;
struct P {
    int32_t v;
    bool operator==(const P& o) const { ++eq_calls; return v == o.v; }
    bool same(const P& o) const { ++eq_calls; return v == o.v; }
    bool lt(const P& o) const { ++eq_calls; return v < o.v; }
};
inline int32_t calls() { return eq_calls; }

struct Pick {
    int32_t pick(int32_t v) { return v + 1; }
    int32_t pick(std::string_view s) { return static_cast<int32_t>(s.size()); }
};

struct Acc { int32_t v; };
inline int32_t twice(int32_t n) { return 2 * n; }

struct Holder { int32_t count() { return 4; } };
inline void fill_ints(std::span<int32_t> s) { for (auto& x : s) x = 9; }
struct Peeker {
    int32_t peek(std::span<const Cell> s) { return static_cast<int32_t>(s.size()); }
};

// Writers reached through a protocol, a field protocol and a view record.
template <class S> void bump_first(S&& s) { s[0].v += 1; }
template <class S> void zero_first(S&& s) { s[0] = 0; }
template <class B> void poke(B&& b) { b.bump(); }
template <class H> void poke_cell(H&& h) { h.cell.v = 5; }
template <class R> void fill_rec(R r) { for (auto& x : r.s) x = 4; }
template <class It> int32_t take_one(It&& it) { auto c = it.__next__(); return c ? 1 : 0; }
template <class T> T twice_free(T x) { return x + x; }
struct GOps { template <class T> static T twice(T x) { return x + x; } };
template <class C> int32_t size_of(C&& c) { return static_cast<int32_t>(std::size(c)); }
// Lent through a custom iterator protocol / an iterator a `@pure`
// binding still advances.
template <class It> void change_walk(It&& it) { auto c = it.__next__(); if (c) c.value().get().v = 99; }
template <class It> int32_t f_sum(It&& it) { int32_t s = 0; while (auto c = it.__next__()) s += ::tpy::unwrap_ref(*c); return s; }
inline void ext_bind(std::vector<int32_t>& ys, const std::vector<int32_t>& xs) { ys.insert(ys.end(), xs.begin(), xs.end()); }

// Binding members: a template constructor, a by-value `Own` constructor,
// unnamed free functions, property and view writers.
struct VecConsumer {
    int32_t n;
    template <class V> explicit VecConsumer(const V& v) : n(static_cast<int32_t>(v.size())) {}
    template <class V> int32_t take(const V& v) const { return static_cast<int32_t>(v.size()); }
};
struct IntHolder {
    int32_t got;
    explicit IntHolder(int32_t v) : got(v) {}
    void take_i(int32_t v) { got = v; }
};
struct UnnamedEq { int32_t v; explicit UnnamedEq(int32_t x) : v(x) {} };
inline bool __eq__(const UnnamedEq& a, const UnnamedEq& b) { return a.v == b.v; }
struct IntCount {
    int32_t i = 0;
    std::optional<int32_t> __next__() { if (i < 3) return ++i; return std::nullopt; }
};
struct IntBag {};
inline IntCount bag_iter(IntBag&) { return IntCount{}; }
template <class It> int32_t sum_it(It&& it) { int32_t s = 0; while (auto c = it.__next__()) s += *c; return s; }
struct RoWithInit { int32_t count() const { return 3; } };
inline int32_t use_ro(const RoWithInit& r) { return r.count(); }
struct PropRec {
    int32_t v = 1;
    int32_t val() const { return v; }
    void set_val(int32_t x) { v = x; }
};
inline void bump_prop(PropRec& r) { r.set_val(r.val() + 1); }
template <class P> int32_t peek_of(const P& p) { return p.peek(); }
struct Cursor { int32_t* p; };
struct Buffer { int32_t v = 1; Cursor cursor() { return Cursor{&v}; } };
inline void fill_cursor(Cursor c) { *c.p = 99; }
template <class T> void zero_w(T t) { for (auto& x : std::get<1>(t).s) x = 0; }
template <class C> void fill_child(C c) { for (auto& x : c.data) x = 4; }
namespace tpyapp::part_members { template<::tpy::ValueType T> struct OW; }
struct OwnSpanBag {
    int32_t v = 0;
    template<class S = std::span<int32_t>> auto box() { return tpyapp::part_members::OW<S>(S(&v, 1)); }
    template<class S = std::span<const int32_t>> auto box() const { return tpyapp::part_members::OW<S>(S(&v, 1)); }
};
template <class B> void fill_own(B b) { b.s[0] = 77; }
template <class B> void poke_item(B& b) { b.item.v = 5; }
inline void fill_owned(std::span<int32_t> s) { s[0] = 9; }

// A `@pure` comparison that raises on equal operands.
struct PureStrict {
    int32_t n;
    bool operator==(const PureStrict& o) const {
        if (n == o.n) throw ::tpy::ValueError("equal");
        return false;
    }
};
