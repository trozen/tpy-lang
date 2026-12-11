/**
 * Twin-form (`detail::lent`) and None-helper self-check.
 *
 * `detail::lent<T>` names the concrete twin's form of a type argument at
 * each slot (tests/test_runtime_form_parity.py holds it to the compiler).
 * This TU binds every member at every column to the operands the twin
 * hands it -- a storage lvalue where the form is a reference, the borrow
 * built from that storage otherwise -- and checks a write through the
 * bound form reaches the storage. The None helpers (`none_of`,
 * `opt_has_value`, `opt_payload`) answer alike at the storage and the
 * borrow form of each `T | None`.
 */
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

#include "tpy/tpy.hpp"

namespace {

using namespace tpy;
using detail::lent;

struct Rec { int n; };
struct Other { int n; };
struct VRec { int n; };

}  // namespace

template<> struct tpy::is_value_type<VRec> : std::true_type {};

namespace {

template <class A, class B>
constexpr bool same = std::is_same_v<A, B>;

int failures = 0;
void check(bool ok, const char* what) {
    if (!ok) {
        std::fprintf(stderr, "FAIL: %s\n", what);
        ++failures;
    }
}

// `X | None` over a reference X: every slot lends the pointer.
void optional_reference() {
    using L = lent<std::optional<Rec>>;
    std::optional<Rec> o{Rec{1}};
    L::param p = &*o;
    p->n = 2;
    L::cparam cp = p;
    L::result r = p;
    L::elem e = r;
    check(o->n == 2 && cp == &*o && e == &*o, "Rec | None lends the pointer");
    static_assert(same<L::cparam, const Rec*>);

    using LV = lent<std::optional<std::vector<int32_t>>>;
    std::optional<std::vector<int32_t>> ov{std::vector<int32_t>{1}};
    LV::param pv = &*ov;
    pv->push_back(2);
    check(ov->size() == 2, "list | None lends the pointer");
}

// A union holding a reference lends its member pointers; a tuple element
// and a read parameter the read-only ones.
void reference_union() {
    using U = Union<Other, Rec>;
    using L = lent<U>;
    U u{Rec{1}};
    L::param p{&std::get<Rec>(u)};
    std::get<Rec*>(p)->n = 3;
    L::result r = p;
    L::cparam cp{static_cast<const Rec*>(std::get<Rec*>(r))};
    L::elem e = cp;
    check(std::get<Rec>(u).n == 3 && std::get<const Rec*>(e)->n == 3,
          "Rec | Other lends member pointers");
    static_assert(same<L::elem, Union<const Other*, const Rec*>>);

    using LN = lent<Union<std::monostate, Other, Rec>>;
    LN::param none = none_of<LN::param>();
    check(!opt_has_value(none), "Rec | Other | None: the borrow's None");
}

// A tuple lends element by element; one owning an element moves in.
void reference_tuple() {
    using L = lent<std::tuple<Rec, int32_t>>;
    std::tuple<Rec, int32_t> t{Rec{1}, 5};
    L::result r{&std::get<0>(t), std::get<1>(t)};
    L::param p = r;
    std::get<0>(p)->n = 4;
    L::elem e = r;
    std::tuple<const Rec*, int32_t> cb{&std::get<0>(t), 5};
    L::cparam cp = cb;
    check(std::get<0>(t).n == 4 && std::get<0>(e) == &std::get<0>(t)
          && std::get<0>(cp)->n == 4, "tuple[Rec, int32] lends its element");
    static_assert(same<L::param, const std::tuple<Rec*, int32_t>&>);

    using LO = lent<part_own_arg<std::tuple<Rec, int32_t>, 1, 0>>;
    static_assert(same<LO::param, std::tuple<Rec, int32_t>&&>);
    std::tuple<Rec, int32_t> owned{Rec{6}, 7};
    LO::param po = std::move(owned);
    LO::result ro = std::move(po);
    check(std::get<0>(ro).n == 6, "tuple[Own[Rec], int32] takes the tuple over");

    // An element the twin copies (`str`) stays a copy in the borrow tuple.
    using LS = lent<std::tuple<Rec, std::string>>;
    static_assert(same<LS::elem, std::tuple<Rec*, std::string>>);
}

// Values, views, leaves and the tags.
void values_and_leaves() {
    using LU = lent<Union<int32_t, std::string>>;
    Union<int32_t, std::string> vu{std::string("a")};
    LU::param pu = vu;
    check(&pu == &vu, "a union of values passes by const reference");
    LU::result ru = pu;
    check(std::get<std::string>(ru) == "a", "a union of values returns by value");

    using LSO = lent<std::optional<std::string>>;
    std::optional<std::string> so{"abc"};
    LSO::param ps{std::string_view(*so)};
    check(ps->data() == so->data(), "str | None passes the view of the caller's string");
    LSO::result rs = so;
    check(*rs == "abc", "str | None returns its own string");

    using LS = lent<std::string>;
    std::string s = "xy";
    LS::param vs = s;
    check(vs.data() == s.data(), "str passes the view");

    using LR = lent<Rec>;
    Rec rec{1};
    LR::param pr = rec;
    pr.n = 8;
    LR::elem er = &rec;
    LR::cparam cr = rec;
    check(rec.n == 8 && er == &rec && &cr == &rec, "a reference leaf lends itself");
    static_assert(same<lent<const Rec>::param, const Rec&>);
    static_assert(same<lent<const Rec>::elem, const Rec*>);

    using LO = lent<own_arg<Rec>>;
    Rec moved{9};
    LO::param po = std::move(moved);
    LO::result ro = std::move(po);
    check(ro.n == 9, "Own[Rec] moves in and out");

    static_assert(same<lent<int32_t>::param, int32_t>);
    static_assert(same<lent<VRec>::param, VRec>);
    static_assert(same<lent<BigInt>::param, const BigInt&>);
    static_assert(same<lent<Any>::param, Any>);
    static_assert(same<lent<int32_t*>::cparam, int32_t*>);
    static_assert(same<lent<std::monostate>::param, std::monostate>);
    static_assert(same<lent<std::monostate>::result, void>);
    static_assert(same<lent<std::optional<int32_t>>::param, std::optional<int32_t>>);

    // A Callable keeps the slot traits' forms (it lends out of storage).
    using F = std::function<int32_t()>;
    static_assert(same<lent<F>::param, F&>);
    static_assert(same<lent<F>::result, F&>);
    static_assert(same<lent<F>::elem, F*>);
    static_assert(same<lent<std::optional<F>>::param, param_val_or_ref_t<std::optional<F>>>);
}

// None at both forms of a `T | None`: the storage and the borrow.
void none_helpers() {
    std::optional<Rec> so = none_of<std::optional<Rec>>();
    Rec* bo = none_of<Rec*>();
    check(!opt_has_value(so) && !opt_has_value(bo), "none_of builds None at either form");
    so = Rec{1};
    bo = &*so;
    check(opt_has_value(so) && opt_has_value(bo), "an engaged slot has a value at either form");
    opt_payload<Rec>(so).n = 2;
    check(bo->n == 2, "opt_payload reads the storage's payload in place");
    opt_payload<Rec>(bo).n = 3;
    check(so->n == 3, "opt_payload reads the borrow's pointee in place");

    using SU = Union<std::monostate, Other, Rec>;
    using BU = Union<std::monostate, Other*, Rec*>;
    SU su = none_of<SU>();
    BU bu = none_of<BU>();
    check(!opt_has_value(su) && !opt_has_value(bu), "a union's None member at either form");
    su = Rec{4};
    bu = &std::get<Rec>(su);
    check(opt_has_value(su) && opt_has_value(bu), "a union's other member has a value");
    check(&opt_payload<SU>(su) == &su, "a union holding None is its own payload");
    check(&opt_payload<SU>(bu) == &bu, "the borrow form of a union holding None is its own payload");

    Any an = none_of<Any>();
    check(!opt_has_value(an), "Any's None cell");
    Any av = make_any(int32_t{1});
    check(opt_has_value(av), "Any holding a value");
    check(!opt_has_value(std::monostate{}), "None has no value");

    // A declared slot type's reference and const are looked through: the
    // None is a prvalue of the slot's own type, which initializes even a
    // payload that cannot move.
    struct Pinned {
        int32_t n = 0;
        Pinned() = default;
        Pinned(const Pinned&) = delete;
        Pinned(Pinned&&) = delete;
    };
    static_assert(std::is_same_v<decltype(none_of<const std::optional<Pinned>&>()),
                                 std::optional<Pinned>>);
    std::optional<Pinned> pn = none_of<std::optional<Pinned>&&>();
    check(!opt_has_value(pn), "None is built for a payload that cannot move");
    Any any_none = none_of<const Any&>();
    check(!opt_has_value(any_none), "Any's None through a declared reference");
}

}  // namespace

int main() {
    optional_reference();
    reference_union();
    reference_tuple();
    values_and_leaves();
    none_helpers();
    return failures == 0 ? 0 : 1;
}
