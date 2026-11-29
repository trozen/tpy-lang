/**
 * union_convert self-check.
 *
 * Pins the contract generated code relies on when it converts a union
 * between its forms with `::tpy::union_convert<Target, Plan>(src)`:
 *
 *   1. Which plans a source admits: `ref` borrows an lvalue only (a
 *      temporary's borrow would dangle), `pass` / `deref` / `take` accept a
 *      temporary borrow union, a const pointee is never moved out, and a plan
 *      has one step per alternative, each naming its own index. An
 *      alternative that is itself a pointer (a native `using Handle = int*`)
 *      converts as any other.
 *   2. Each op at run time: the index is kept, a borrow aliases the source,
 *      a copy and a move each happen once, built in place (a first member
 *      with no default constructor included).
 *   3. A field write (`field = union_convert<...>(borrow)`) copies or moves
 *      the pointee into a temporary once, then move-assigns it.
 *   4. A source valueless by exception: a borrowing plan answers the
 *      target's default (index 0), any other plan raises
 *      `std::bad_variant_access` as a visit does -- checked only where the
 *      standard library can leave a pointer union valueless, and reported
 *      as unchecked elsewhere.
 *
 * Exits non-zero on failure; the harness treats output as the assertion.
 */
#include <cstdint>
#include <cstdio>
#include <stdexcept>
#include <utility>
#include <variant>

#include "tpy/tpy.hpp"

namespace {

int failures = 0;

void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

namespace uc = ::tpy::uc;
using ::tpy::Union;
using ::tpy::union_convert;

template<class Target, class Plan, class Src>
concept converts = requires(Src&& s) {
    union_convert<Target, Plan>(std::forward<Src>(s));
};

struct Node { int v; };

// No default constructor: a target built by index never needs one.
struct NoDefault {
    constexpr explicit NoDefault(int x) : v(x) {}
    int v;
};

using Handle = int*;

// --- 1. admission -----------------------------------------------------------

using S = Union<Node, std::int32_t>;
using P = Union<Node*, std::int32_t*>;
using C = Union<const Node*, const std::int32_t*>;
using NS = Union<std::monostate, Node, std::int32_t>;
using NP = Union<std::monostate, Node*, std::int32_t*>;
using NC = Union<std::monostate, const Node*, const std::int32_t*>;

static_assert(converts<P, uc::ref_all, S&>);
static_assert(converts<C, uc::ref_all, S&>);
static_assert(converts<C, uc::ref_all, const S&>);
static_assert(!converts<P, uc::ref_all, const S&>);
static_assert(!converts<P, uc::ref_all, S&&>);
static_assert(!converts<C, uc::ref_all, const S&&>);
// A frame header spells the result through `decltype` over an lvalue
// `declval`.
static_assert(std::is_same_v<
    decltype(union_convert<C, uc::ref_all>(std::declval<S&>())), C>);
static_assert(converts<C, uc::pass_all, P&&>);
static_assert(converts<C, uc::pass_all, const P&>);
static_assert(!converts<P, uc::pass_all, const C&>);
static_assert(converts<S, uc::deref_all, C&&>);
static_assert(converts<S, uc::take_all, P&&>);
static_assert(!converts<S, uc::take_all, C&>);
static_assert(converts<NS, uc::steps<uc::pass<0>, uc::deref<1>, uc::deref<2>>,
                       const NC&>);
static_assert(converts<NP, uc::steps<uc::pass<0>, uc::ref<1>, uc::ref<2>>,
                       NS&>);
static_assert(!converts<NS, uc::steps<uc::pass<0>, uc::deref<1>>, const NC&>);
static_assert(!converts<NS, uc::steps<uc::pass<0>, uc::deref<2>, uc::deref<1>>,
                        const NC&>);
static_assert(!converts<S, uc::deref_all, const NC&>);
static_assert(!converts<NS, uc::ref_all, NS&>);
static_assert(uc::ref_all::borrows);
static_assert(uc::steps<uc::pass<0>, uc::ref<1>>::borrows);
static_assert(!uc::pass_all::borrows && !uc::deref_all::borrows
              && !uc::take_all::borrows);
static_assert(!uc::steps<uc::pass<0>, uc::deref<1>>::borrows);

// A pointer-valued alternative: the borrow points at the pointer.
using HS = Union<Node, Handle>;
using HP = Union<Node*, Handle*>;
using HC = Union<const Node*, const Handle*>;
static_assert(converts<HP, uc::ref_all, HS&>);
static_assert(converts<HC, uc::ref_all, const HS&>);
static_assert(converts<HC, uc::pass_all, HP&>);
static_assert(converts<HS, uc::deref_all, const HC&>);
static_assert(converts<HS, uc::take_all, HP&&>);
static_assert(!converts<HS, uc::take_all, const HC&>);

// A cv-qualified pointer alternative (`using Handle = int* const` /
// `int* volatile`): its own qualifier is part of the type, compared apart
// from the cv-stripped types; a step may add a qualifier, never drop one.
using KHandle = int* const;
using KS = Union<Node, KHandle>;
using KP = Union<Node*, KHandle*>;
using KC = Union<const Node*, const KHandle*>;
static_assert(converts<KP, uc::ref_all, KS&>);
static_assert(converts<KC, uc::ref_all, const KS&>);
static_assert(converts<KC, uc::pass_all, KP&>);
static_assert(converts<KS, uc::deref_all, const KC&>);
static_assert(converts<KS, uc::deref_all, KP&>);
static_assert(converts<KS, uc::take_all, KP&&>);
using VHandle = int* volatile;
using VS = Union<Node, VHandle>;
using VP = Union<Node*, VHandle*>;
using VC = Union<const Node*, const VHandle*>;
static_assert(converts<VP, uc::ref_all, VS&>);
static_assert(converts<VC, uc::ref_all, const VS&>);
static_assert(converts<VC, uc::pass_all, VP&>);
static_assert(converts<VS, uc::deref_all, const VC&>);
static_assert(converts<VS, uc::take_all, VP&&>);
// Dropping the alternative's volatile is refused.
static_assert(!converts<Union<Node*, Handle*>, uc::ref_all, VS&>);
static_assert(!converts<Union<Node*, Handle*>, uc::pass_all, VP&>);

void pointer_alternative() {
    int x = 5;
    HS s{std::in_place_index<1>, &x};
    HP p = union_convert<HP, uc::ref_all>(s);
    check(p.index() == 1 && std::get<1>(p) == &std::get<1>(s),
          "ref of a pointer alternative points at it");
    HC c = union_convert<HC, uc::pass_all>(p);
    HS back = union_convert<HS, uc::deref_all>(c);
    check(back.index() == 1 && std::get<1>(back) == &x,
          "deref of a pointer alternative copies the pointer it points at");
    KS ks{std::in_place_index<1>, &x};
    KC kc = union_convert<KC, uc::ref_all>(ks);
    KS kback = union_convert<KS, uc::deref_all>(kc);
    check(kback.index() == 1 && std::get<1>(kback) == &x,
          "deref of a const pointer alternative copies it");
    KS ktaken = union_convert<KS, uc::take_all>(
        union_convert<KP, uc::ref_all>(ks));
    check(ktaken.index() == 1 && std::get<1>(ktaken) == &x,
          "take of a const pointer alternative moves it");
    VS vs{std::in_place_index<1>, &x};
    VC vc = union_convert<VC, uc::ref_all>(vs);
    VS vback = union_convert<VS, uc::deref_all>(vc);
    check(vback.index() == 1 && std::get<1>(vback) == &x,
          "deref of a volatile pointer alternative copies it");
    VS vtaken = union_convert<VS, uc::take_all>(
        union_convert<VP, uc::ref_all>(vs));
    check(vtaken.index() == 1 && std::get<1>(vtaken) == &x,
          "take of a volatile pointer alternative moves it");
}

// --- 2. each op -------------------------------------------------------------

struct Counted {
    int* copies;
    int* moves;
    int* assigns;
    Counted(int* c, int* m, int* a) : copies(c), moves(m), assigns(a) {}
    Counted(const Counted& o) : copies(o.copies), moves(o.moves), assigns(o.assigns) {
        ++*copies;
    }
    Counted(Counted&& o) noexcept
        : copies(o.copies), moves(o.moves), assigns(o.assigns) {
        ++*moves;
    }
    Counted& operator=(const Counted&) {
        ++*copies;
        ++*assigns;
        return *this;
    }
    Counted& operator=(Counted&&) noexcept {
        ++*moves;
        ++*assigns;
        return *this;
    }
};

using CS = Union<Counted, std::int32_t>;
using CP = Union<Counted*, std::int32_t*>;

// A const pointee is never moved out, even into a const alternative,
// which would run its copy constructor instead.
static_assert(!converts<Union<const Counted, std::int32_t>, uc::take_all,
                        Union<const Counted*, std::int32_t*>&>);
static_assert(converts<Union<const Counted, std::int32_t>, uc::deref_all,
                       Union<const Counted*, std::int32_t*>&>);

void each_op() {
    using DS = Union<NoDefault, std::int32_t>;
    using DP = Union<NoDefault*, std::int32_t*>;
    using DC = Union<const NoDefault*, const std::int32_t*>;
    DS s{std::in_place_index<0>, 3};
    DP p = union_convert<DP, uc::ref_all>(s);
    std::get<0>(p)->v = 9;
    check(std::get<0>(s).v == 9, "ref aliases the source");
    DC c = union_convert<DC, uc::pass_all>(p);
    DS back = union_convert<DS, uc::deref_all>(c);
    check(back.index() == 0 && std::get<0>(back).v == 9,
          "deref keeps the index and copies the pointee");
    DS n{std::in_place_index<1>, 4};
    check(union_convert<DS, uc::take_all>(union_convert<DP, uc::ref_all>(n))
              .index() == 1,
          "take keeps the index");

    int copies = 0, moves = 0, assigns = 0;
    CS owner{std::in_place_index<0>, &copies, &moves, &assigns};
    CP borrow = union_convert<CP, uc::ref_all>(owner);
    CS copied = union_convert<CS, uc::deref_all>(borrow);
    check(copies == 1 && moves == 0, "deref copies the pointee once");
    CS moved = union_convert<CS, uc::take_all>(borrow);
    check(copies == 1 && moves == 1, "take moves the pointee once");
    check(copied.index() == 0 && moved.index() == 0, "both keep the index");

    Union<std::monostate, Node*> none{std::monostate{}};
    using NSN = Union<std::monostate, Node>;
    NSN ns = union_convert<NSN, uc::steps<uc::pass<0>, uc::deref<1>>>(none);
    check(ns.index() == 0, "a monostate passes");
}

// --- 3. a field write -------------------------------------------------------

void field_write() {
    int copies = 0, moves = 0, assigns = 0;
    CS source{std::in_place_index<0>, &copies, &moves, &assigns};
    CS field{std::in_place_index<0>, &copies, &moves, &assigns};
    CP borrow = union_convert<CP, uc::ref_all>(source);
    field = union_convert<CS, uc::deref_all>(borrow);
    check(copies == 1 && moves == 1 && assigns == 1,
          "a copied field write: one copy into the temporary, one move-assign");
    copies = moves = assigns = 0;
    field = union_convert<CS, uc::take_all>(borrow);
    check(copies == 0 && moves == 2 && assigns == 1,
          "a moved field write: one move into the temporary, one move-assign");
}

// --- 4. a valueless source --------------------------------------------------

// Not trivially copyable, so the variant cannot build it beside the old
// alternative first and a throwing build leaves it valueless.
struct Throws {
    Throws() = default;
    Throws(const Throws&) {}
    explicit Throws(int) { throw std::runtime_error("ctor"); }
};

// Converts to a pointer by throwing, so an `emplace` of the pointer
// alternative throws while the variant builds it.
struct ThrowingPtr {
    operator Node*() const { throw std::runtime_error("conv"); }
};

// Whether the non-borrowing plans' valueless outcome was checked: false
// where the standard library never leaves a pointer union valueless.
bool valueless() {
    using TS = Union<Node, Throws>;
    using TP = Union<Node*, Throws*>;
    TS s{std::in_place_index<0>, Node{1}};
    try {
        s.emplace<1>(0);
    } catch (const std::runtime_error&) {
    }
    check(s.valueless_by_exception(), "the storage source is valueless");
    TP borrowed = union_convert<TP, uc::ref_all>(s);
    check(borrowed.index() == 0 && std::get<0>(borrowed) == nullptr,
          "a borrowing plan answers the target's default");

    // A standard library may keep a pointer variant valued through a
    // throwing emplace (it builds the pointer before replacing the old
    // one, as libstdc++ does for every trivially copyable alternative):
    // then no source of a non-borrowing plan -- each a pointer union -- can
    // be valueless, and those outcomes are reported as unchecked.
    P p{std::in_place_index<1>, nullptr};
    try {
        p.emplace<0>(ThrowingPtr{});
    } catch (const std::runtime_error&) {
    }
    if (!p.valueless_by_exception()) {
        return false;
    }
    bool raised = false;
    try {
        (void)union_convert<S, uc::deref_all>(p);
    } catch (const std::bad_variant_access&) {
        raised = true;
    }
    check(raised, "deref of a valueless source raises");
    raised = false;
    try {
        (void)union_convert<C, uc::pass_all>(p);
    } catch (const std::bad_variant_access&) {
        raised = true;
    }
    check(raised, "pass of a valueless source raises");
    raised = false;
    try {
        (void)union_convert<S, uc::take_all>(p);
    } catch (const std::bad_variant_access&) {
        raised = true;
    }
    check(raised, "take of a valueless source raises");
    return true;
}

} // namespace

int main() {
    pointer_alternative();
    each_op();
    field_write();
    bool valueless_checked = valueless();
    if (failures != 0) {
        std::printf("%d union_convert check(s) failed\n", failures);
        return 1;
    }
    std::printf("union_convert forms OK\n");
    if (!valueless_checked) {
        std::printf("unchecked: pass / deref / take of a valueless source "
                    "(this standard library never leaves a pointer union "
                    "valueless)\n");
    }
    return 0;
}
