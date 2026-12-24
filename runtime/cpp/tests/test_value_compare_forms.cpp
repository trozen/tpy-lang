// value_eq / value_ne / value_cmp (value_lt ...) over two values of one type parameter:
// at the forms the slot traits give today the answer is the bare operator
// (with `!=` asking a declared `!=` and an ordering asking the reflected
// operator where the left one is missing); at the borrow forms a generic
// will take later (`X*` for `X | None`, a union of borrows, a tuple of
// borrows) the answer is the one the storage form gives.
#include "tpy/tpy.hpp"

#include <cstdio>
#include <limits>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

namespace t {
struct Rec {
    int n;
    bool operator==(const Rec& o) const { return n == o.n; }
    bool operator<(const Rec& o) const { return n < o.n; }
};
inline int ne_calls = 0;
// A declared `__ne__` that is not the negation of `__eq__`.
struct NeRec {
    int n;
    bool operator==(const NeRec& o) const { return n == o.n; }
    bool operator!=(const NeRec&) const { ++ne_calls; return true; }
};
struct Other {
    int m;
    bool operator==(const Other& o) const { return m == o.m; }
    bool operator<(const Other& o) const { return m < o.m; }
};
struct NoEq { int n; };
struct LeOnly {
    int n;
    bool operator<=(const LeOnly& o) const { return n <= o.n; }
};
}  // namespace t

static int failures = 0;
#define CHECK(cond)                                                        \
    do {                                                                   \
        if (!(cond)) {                                                     \
            std::printf("FAIL line %d: %s\n", __LINE__, #cond);            \
            ++failures;                                                    \
        }                                                                  \
    } while (0)

using tpy::CmpOp;
using tpy::value_cmp;
using tpy::value_eq;
using tpy::value_ge;
using tpy::value_gt;
using tpy::value_le;
using tpy::value_lt;
using tpy::value_ne;
using t::Rec;

// The forms the slot traits give today: the operator itself.
static void storage_forms() {
    CHECK((value_eq<int32_t, int32_t>(1, 1)));
    CHECK((value_ne<int32_t, int32_t>(1, 2)));
    CHECK((value_cmp<CmpOp::Lt, int32_t, int32_t>(1, 2)));
    CHECK((value_lt<int32_t, int32_t>(1, 2)));
    CHECK((value_le<int32_t, int32_t>(2, 2)));
    CHECK((value_gt<int32_t, int32_t>(3, 2)));
    CHECK((!value_ge<int32_t, int32_t>(1, 2)));
    std::string s = "a";
    std::string_view sv = "a";
    CHECK((value_eq<std::string, std::string>(sv, s)));
    // a span against the list it views: element by element
    std::vector<int32_t> xs{1, 2};
    std::span<const int32_t> sp(xs);
    CHECK((value_eq<std::span<const int32_t>, std::span<const int32_t>>(sp, xs)));
    using SO = std::optional<Rec>;
    SO o1 = Rec{1}, o2 = Rec{1}, on;
    CHECK((value_eq<SO, SO>(o1, o2)));
    CHECK((!value_eq<SO, SO>(o1, on)));
    CHECK((value_cmp<CmpOp::Lt, SO, SO>(on, o1)));  // std::optional's order
    using ST = std::tuple<Rec, int32_t>;
    CHECK((value_eq<ST, ST>(ST{Rec{1}, 2}, ST{Rec{1}, 2})));
    CHECK((value_cmp<CmpOp::Lt, ST, ST>(ST{Rec{1}, 2}, ST{Rec{1}, 3})));
    using SU = tpy::Union<t::Other, Rec>;
    CHECK((value_eq<SU, SU>(SU{Rec{1}}, SU{Rec{1}})));
    CHECK((!value_eq<SU, SU>(SU{Rec{1}}, SU{t::Other{1}})));
    // `Ptr` compares addresses, as the bare operator does
    Rec r1{1}, r2{1};
    CHECK((!value_eq<Rec*, Rec*>(&r1, &r2)));
    CHECK((value_eq<Rec*, Rec*>(&r1, &r1)));
    // NaN inside a tuple: std::tuple's own answer
    using TF = std::tuple<double, int32_t>;
    const double nan = std::numeric_limits<double>::quiet_NaN();
    TF a{nan, 1}, b{0.0, 2};
    CHECK(((value_cmp<CmpOp::Lt, TF, TF>(a, b)) == (a < b)));
    CHECK(((value_cmp<CmpOp::Le, TF, TF>(a, b)) == (a <= b)));
    CHECK(((value_eq<TF, TF>(a, a)) == (a == a)));
    // the owned and readonly tags peel to the storage type
    CHECK((value_eq<tpy::own_arg<SO>, const SO>(o1, o2)));
}

// The two differences from the bare operator, both the concrete twin's.
static void twin_answers() {
    t::NeRec a{1}, b{1};
    t::ne_calls = 0;
    CHECK((value_ne<t::NeRec, t::NeRec>(a, b)));
    CHECK(t::ne_calls == 1);
    // `a > b` with only `<`: `b < a`
    CHECK((value_cmp<CmpOp::Gt, Rec, Rec>(Rec{2}, Rec{1})));
    CHECK((!value_cmp<CmpOp::Gt, Rec, Rec>(Rec{1}, Rec{2})));
    // `a >= b` with only `<=`: `b <= a`
    CHECK((value_cmp<CmpOp::Ge, t::LeOnly, t::LeOnly>(t::LeOnly{2}, t::LeOnly{1})));
    CHECK((!value_cmp<CmpOp::Ge, t::LeOnly, t::LeOnly>(t::LeOnly{1}, t::LeOnly{2})));
}

// The borrow forms: each answers as the storage form does.
static void borrow_forms() {
    using SO = std::optional<Rec>;
    SO s1 = Rec{1}, s2 = Rec{1}, s3 = Rec{2}, none;
    Rec* p1 = &*s1; Rec* p2 = &*s2; Rec* pn = nullptr;
    const Rec* c2 = p2;
    CHECK((value_eq<SO, SO>(p1, p2)));
    CHECK((value_eq<SO, SO>(p1, c2)));
    CHECK((value_eq<SO, SO>(s1, p2)));
    CHECK((!value_eq<SO, SO>(s3, p2)));
    CHECK((value_eq<SO, SO>(none, pn)));
    CHECK((!value_eq<SO, SO>(p1, pn)));
    CHECK((value_ne<SO, SO>(p1, pn)));
    CHECK((value_cmp<CmpOp::Lt, SO, SO>(pn, p1)));
    CHECK((value_cmp<CmpOp::Lt, SO, SO>(p1, &*s3)));
    tpy::val_or_ref<SO> slot(s1);
    CHECK((value_eq<SO, SO>(slot, s2)));

    using SU = tpy::Union<t::Other, Rec>;
    Rec r1{1}, r2{1}, r3{2};
    t::Other o1{1};
    tpy::Union<t::Other*, Rec*> b1{&r1}, b2{&r2}, b3{&r3}, bo{&o1};
    tpy::Union<const t::Other*, const Rec*> cb2{static_cast<const Rec*>(&r2)};
    SU u1{Rec{1}};
    CHECK((value_eq<SU, SU>(b1, b2)));
    CHECK((value_eq<SU, SU>(b1, cb2)));
    CHECK((value_eq<SU, SU>(u1, b2)));
    CHECK((!value_eq<SU, SU>(b1, b3)));
    CHECK((!value_eq<SU, SU>(b1, bo)));
    CHECK((value_cmp<CmpOp::Lt, SU, SU>(b1, b3)));
    // two borrows of one object with no `__eq__`: identity, the union's rule
    using SN = tpy::Union<t::Other, t::NoEq>;
    t::NoEq n1{1}, n2{1};
    tpy::Union<t::Other*, t::NoEq*> bn1{&n1}, bn1b{&n1}, bn2{&n2};
    CHECK((value_eq<SN, SN>(bn1, bn1b)));
    CHECK((!value_eq<SN, SN>(bn1, bn2)));

    using ST = std::tuple<Rec, int32_t>;
    ST t1{Rec{1}, 2};
    std::tuple<Rec*, int32_t> l2{&r2, 2}, l3{&r3, 2};
    std::tuple<const Rec*, int32_t> cl2{&r2, 2};
    CHECK((value_eq<ST, ST>(t1, l2)));
    CHECK((value_eq<ST, ST>(l2, cl2)));
    CHECK((!value_eq<ST, ST>(t1, l3)));
    CHECK((value_ne<ST, ST>(t1, l3)));
    CHECK((value_cmp<CmpOp::Lt, ST, ST>(t1, l3)));
    CHECK((value_cmp<CmpOp::Gt, ST, ST>(l3, t1)));
    CHECK((value_cmp<CmpOp::Le, ST, ST>(l2, t1)));
    CHECK((!value_cmp<CmpOp::Lt, ST, ST>(l2, t1)));
    // an Optional element of a borrow tuple
    using SOT = std::tuple<std::optional<Rec>, int32_t>;
    SOT ot{Rec{1}, 2}, otn{std::nullopt, 2};
    std::tuple<Rec*, int32_t> ln{nullptr, 2};
    CHECK((value_eq<SOT, SOT>(ot, l2)));
    CHECK((value_eq<SOT, SOT>(otn, ln)));
    CHECK((!value_eq<SOT, SOT>(ot, ln)));
}

// A subclass of `int` with its own `__eq__`.
struct Same : tpy::BigInt {
    using tpy::BigInt::BigInt;
    bool operator==(const tpy::BigInt&) const { return true; }
};

// The builtins' comparison methods called by name.
void by_name() {
    // literals compare as text, whatever their lengths
    CHECK((tpy::gt("b", "a")));
    CHECK((!tpy::ne("a", "a")));
    CHECK((tpy::ne("a", "ab")));
    CHECK((tpy::le(std::string("a"), "a")));
    CHECK((tpy::ge(std::string_view("b"), std::string("a"))));
    CHECK((tpy::str_contains("cat", std::string_view("at"))));
    CHECK((tpy::str_contains("cat", 'c')));
    CHECK((tpy::str_contains("cat", std::string_view(""))));
    CHECK((!tpy::str_contains("cat", std::string_view("tac"))));
    CHECK((tpy::gt(tpy::BigInt(5), tpy::BigInt(4))));
    // an inherited method compares by value, whatever the subclass's `==`
    CHECK((tpy::ne(Same(3), Same(4))));
    CHECK((tpy::ne(tpy::BigInt(3), Same(4))));
    CHECK((!tpy::ne(Same(3), Same(3))));
    const tpy::Bytes ba(tpy::bytes_literal("a", 1)), bb(tpy::bytes_literal("b", 1));
    CHECK((tpy::gt(bb, ba)));
    CHECK((tpy::ne(ba, tpy::BytesView(bb))));
    CHECK((!tpy::ne(tpy::BytesView(ba), ba)));
}

int main() {
    by_name();
    storage_forms();
    twin_answers();
    borrow_forms();
    if (failures != 0) {
        std::printf("%d failure(s)\n", failures);
        return 1;
    }
    std::printf("ok\n");
    return 0;
}
