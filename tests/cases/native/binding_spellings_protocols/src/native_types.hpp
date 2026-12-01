#pragma once
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <vector>

// Protocol readers.
namespace tpyapp::part_protocols { struct DynPeeks; }
template <class D = tpyapp::part_protocols::DynPeeks>
int32_t dyn_peek(std::type_identity_t<D>& p) { return p.peek(); }
struct Looker {
    int32_t k = 1;
    template <class P> int32_t look(const P& p) const { return p.tally() + k; }
};
template <class D> int32_t dyn_peek_mut(D& p) { return p.peek(); }
template <class D> int32_t dyn_peek_ro(const D& p) { return p.peek(); }
template <class D> int32_t dyn_peek_pure(const D& p) { return p.peek(); }
template <class P> int32_t peek_twice(P&& p) { return p.peek() * 2; }
template <class P> int32_t own_size(P&& p) { p.fresh(); return 1; }
template <class P> int32_t opt_size(P&& p) { auto o = p.maybe(); return o ? 1 : 0; }

// Value records reached through an accessor: a writer through a borrowing
// field needs the mutable accessor, a reader of a copy the const one.
struct NSpan { std::span<int32_t> s; };
template <class T> struct NHold { T s; };
struct NPt { int32_t x; };
namespace tpyapp::part_value_fields { struct TSpan; template<::tpy::ValueType T> struct OwnHold; }
struct SpanBag {
    int32_t v = 1;
    NSpan nbox() { return NSpan{std::span<int32_t>(&v, 1)}; }
    NHold<std::span<int32_t>> hbox() { return {std::span<int32_t>(&v, 1)}; }
    template <class S = tpyapp::part_value_fields::TSpan> S tbox() { return S(std::span<int32_t>(&v, 1)); }
    NPt pt() const { return NPt{v}; }
    template <class O = tpyapp::part_value_fields::OwnHold<int32_t>> O own_int() const { return O(v); }
};
inline void fill_nspan(NSpan w) { w.s[0] = 11; }
template <class W> void fill_tspan(W w) { w.s[0] = 12; }
inline void fill_hold(NHold<std::span<int32_t>> w) { w.s[0] = 13; }
inline int32_t read_pt(NPt p) { return p.x; }
template <class O> int32_t read_own_int(const O& o) { return o.s; }

// Writers reached from a closure, and a `@readonly` reader that runs its
// argument's own member.
inline int32_t push_one(std::vector<int32_t>& xs) { xs.push_back(42); return static_cast<int32_t>(xs.size()); }
struct ProtoReader {
    template <class P> int32_t read_proto(P& p) const { return p.peek(); }
};

// Protocol readers the twin-resolution sections run: a step, and a sum over
// whatever iterable the call hands over.
template <class P> int32_t step_once(P&& p) { return p.step(); }
template <class P> int32_t sum_iterable(P&& it) {
    int32_t total = 0;
    for (auto v : it) total += v;
    return total;
}

// A reader of a protocol's field, and a drain of a generic iterator.
template <class P> int32_t read_n_p(const P& p) { return p.n; }
template <class P> int32_t read_n_r(const P& p) { return p.n; }
template <class P> int32_t read_n_m(P& p) { return p.n; }
template <class P> int32_t read_nr_p(const P& p) { return p.n; }
template <class T> int32_t drain_count(T& it) {
    int32_t n = 0;
    while (it.__next__().has_value()) ++n;
    return n;
}

// A `@readonly` subscript whose key is read through its own `touch`.
struct KeyBag {
    template <class P> int32_t key_get(P& p) const { return p.touch(); }
};

// A `@pure` constructor that keeps nothing of its argument.
struct Taker {
    template <class P> explicit Taker(const P&) {}
};
