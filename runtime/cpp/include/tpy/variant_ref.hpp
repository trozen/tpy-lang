/**
 * Converters between a union's two forms.
 *
 * Non-value unions (e.g. Dog | Cat where members are records) use a two-layer
 * representation, both spelled with the one type (union_type.hpp):
 *   - Storage: ::tpy::Union<Dog, Cat>    (owns the values)
 *   - Borrow:  ::tpy::Union<Dog*, Cat*>  (borrows them)
 *
 * union_convert<Target, Plan>() converts one form into the other (and a
 * mutable borrow into its read borrow), alternative by alternative at the
 * source's index, with the per-alternative plan the compiler decided.
 * std::monostate members (representing None in nullable unions) pass through.
 *
 * `Union` is DERIVED from std::variant, so every trait here asks for a base
 * by deduction rather than matching an exact type.
 */

#pragma once

#include <cstddef>
#include <memory>
#include <tuple>
#include <type_traits>
#include <utility>
#include <variant>

#include "union_type.hpp"

namespace tpy {

namespace detail {
// Deduce the std::variant a type IS or DERIVES FROM; void for anything else.
// A partial specialisation on `std::variant<Ts...>` misses a derived class,
// and every storage-form union (`::tpy::Union<Ts...>`) is one.
template<typename... Ts> std::variant<Ts...> variant_base_of(const std::variant<Ts...>&);
void variant_base_of(...);
}  // namespace detail

template<typename T>
using variant_base_t =
    decltype(detail::variant_base_of(std::declval<const std::remove_cvref_t<T>&>()));


// --- union_convert: one union form into another, alternative by alternative ---
//
// The compiler decides, per alternative, what its value becomes at the
// target holder and spells it as a plan: `union_convert<Target, Plan>(src)`.
// The target keeps the source's alternative INDEX -- the two holders have one
// member set -- so nothing is selected by C++ type, and the target is built
// in place (`std::in_place_index<I>`), never default-constructed first.
//
//   pass<I>   the alternative as it is: a monostate, or a pointer (possibly
//             gaining const on its pointee)
//   ref<I>    the address of the source's alternative (storage -> borrow);
//             the source must be an lvalue, or the borrow dangles
//   deref<I>  a copy of the pointee (borrow -> storage), from the lvalue
//             `*p` as the pointee's own copy takes it
//   take<I>   the pointee moved out (borrow -> storage of pointees the
//             caller owns and gives up); a const pointee is refused
//
// `steps<S...>` lists one step per alternative; `pass_all` / `ref_all` /
// `deref_all` / `take_all` name a plan whose every alternative takes the one
// op (no monostate among them).
namespace uc {

enum class op { pass, ref, deref, take };

template<op K, std::size_t I>
struct step_of {
    static constexpr op kind = K;
    static constexpr std::size_t index = I;
};

template<std::size_t I> struct pass : step_of<op::pass, I> {};
template<std::size_t I> struct ref : step_of<op::ref, I> {};
template<std::size_t I> struct deref : step_of<op::deref, I> {};
template<std::size_t I> struct take : step_of<op::take, I> {};

template<class... S>
struct steps {
    static constexpr bool borrows = ((S::kind == op::ref) || ...);
    static constexpr std::size_t count = sizeof...(S);
    template<std::size_t I>
    using at = std::tuple_element_t<I, std::tuple<S...>>;
};

template<template<std::size_t> class Step, bool Borrows>
struct uniform {
    static constexpr bool borrows = Borrows;
    static constexpr std::size_t count = std::size_t(-1);
    template<std::size_t I>
    using at = Step<I>;
};

struct pass_all : uniform<pass, false> {};
struct ref_all : uniform<ref, true> {};
struct deref_all : uniform<deref, false> {};
struct take_all : uniform<take, false> {};

}  // namespace uc

namespace detail {

template<typename P>
using uc_pointee = std::remove_pointer_t<std::remove_cv_t<P>>;

// Whether `To` is at least as cv-qualified as `From`: a step may add a
// qualifier, never drop one.
template<class To, class From>
inline constexpr bool uc_cv_covers =
    (std::is_const_v<To> || !std::is_const_v<From>)
    && (std::is_volatile_v<To> || !std::is_volatile_v<From>);

// Whether step `Step` takes source alternative `A` (cv-qualified as the
// source is) to target alternative `T`. A plan that disagrees with either
// holder is a build error, never a conversion by type. Types compare with
// their cv-qualifiers stripped on both sides; the qualifiers are checked
// apart, since an alternative may be a cv-qualified native type itself (a
// `using Handle = int* const`).
template<class Step, class T, class A>
consteval bool uc_step_ok() {
    using AV = std::remove_cv_t<A>;
    if constexpr (Step::kind == uc::op::pass) {
        if constexpr (std::same_as<AV, std::monostate>) {
            return std::same_as<T, std::monostate>;
        } else if constexpr (std::is_pointer_v<AV> && std::is_pointer_v<T>) {
            return std::same_as<std::remove_cv_t<uc_pointee<T>>,
                                std::remove_cv_t<uc_pointee<AV>>>
                && uc_cv_covers<uc_pointee<T>, uc_pointee<AV>>;
        } else {
            return false;
        }
    } else if constexpr (Step::kind == uc::op::ref) {
        // The alternative may itself be a pointer (a native `using Handle =
        // int*`): what is checked is that the target points at it.
        if constexpr (std::same_as<AV, std::monostate>
                      || !std::is_pointer_v<T>) {
            return false;
        } else {
            return std::same_as<std::remove_cv_t<uc_pointee<T>>, AV>
                && uc_cv_covers<uc_pointee<T>, A>;
        }
    } else {
        // The target alternative may itself be a pointer, as `ref`'s source.
        if constexpr (!std::is_pointer_v<AV>) {
            return false;
        } else {
            // A const pointee is never moved out, even into a const
            // target: std::move(*p) would bind the copy constructor. A
            // scalar (a native `int* const` alternative) has none.
            using E = uc_pointee<AV>;
            return std::same_as<std::remove_cv_t<T>, std::remove_cv_t<E>>
                && (Step::kind == uc::op::deref
                    || (uc_cv_covers<T, E>
                        && (!std::is_const_v<E> || std::is_scalar_v<E>)));
        }
    }
}

template<class Target, class Plan, class B, std::size_t... I>
consteval bool uc_steps_ok(std::index_sequence<I...>) {
    return ((Plan::template at<I>::index == I
             && uc_step_ok<typename Plan::template at<I>,
                           std::variant_alternative_t<I, variant_base_t<Target>>,
                           std::conditional_t<
                               std::is_const_v<B>,
                               const std::variant_alternative_t<
                                   I, std::remove_const_t<B>>,
                               std::variant_alternative_t<I, B>>>())
            && ...);
}

// `B`: the source's variant base, const as the source is.
template<class Target, class Plan, class B>
consteval bool uc_plan_ok() {
    constexpr std::size_t n = std::variant_size_v<std::remove_const_t<B>>;
    if constexpr (n != std::variant_size_v<variant_base_t<Target>>
                  || (Plan::count != std::size_t(-1) && Plan::count != n)) {
        // The two holders have one member set; one step per alternative.
        return false;
    } else {
        return uc_steps_ok<Target, Plan, B>(std::make_index_sequence<n>{});
    }
}

template<class Src>
using uc_base = std::conditional_t<
    std::is_const_v<std::remove_reference_t<Src>>,
    const variant_base_t<Src>, variant_base_t<Src>>;

template<class Target, class Plan, class Src>
concept uc_unions = !std::is_void_v<variant_base_t<Src>>
    && !std::is_void_v<variant_base_t<Target>>;

template<class Target, class Plan, class Src>
concept uc_plan_fits = uc_unions<Target, Plan, Src>
    && (uc_plan_ok<Target, Plan, uc_base<Src>>());

template<class Step, class A>
constexpr decltype(auto) uc_value(A& a) {
    if constexpr (Step::kind == uc::op::pass) {
        return std::remove_cv_t<A>(a);
    } else if constexpr (Step::kind == uc::op::ref) {
        return std::addressof(a);
    } else if constexpr (Step::kind == uc::op::take) {
        return std::move(*a);
    } else {
        // The lvalue `*p`, as the pointee's own copy takes it.
        return *a;
    }
}

// The index chain: alternative I of `base`, else the next. Past the last
// index the source is valueless by exception: a borrowing plan answers the
// target's default (index 0, as a default-constructed borrow is), any other
// plan raises as a visit does.
template<class Target, class Plan, std::size_t I, class B>
constexpr Target uc_at(B& base) {
    if constexpr (I == std::variant_size_v<std::remove_const_t<B>>) {
        if constexpr (Plan::borrows) {
            return Target{};
        } else {
            vc_valueless();
        }
    } else {
        // Qualified: an alternative's namespace must not offer its own
        // `uc_value` / `uc_at` to argument-dependent lookup.
        if (base.index() == I) {
            return Target(std::in_place_index<I>,
                          ::tpy::detail::uc_value<
                              typename Plan::template at<I>>(
                              *std::get_if<I>(std::addressof(base))));
        }
        return ::tpy::detail::uc_at<Target, Plan, I + 1>(base);
    }
}

}  // namespace detail

template<class Target, class Plan, class Src>
    requires detail::uc_plan_fits<Target, Plan, Src>
             && (!Plan::borrows || std::is_lvalue_reference_v<Src>)
constexpr Target union_convert(Src&& src) {
    return ::tpy::detail::uc_at<Target, Plan, 0>(
        static_cast<detail::uc_base<Src>&>(src));
}

// A borrow of a temporary would dangle at the end of the full expression.
template<class Target, class Plan, class Src>
    requires detail::uc_plan_fits<Target, Plan, Src>
             && (Plan::borrows && !std::is_lvalue_reference_v<Src>)
Target union_convert(Src&& src) = delete;

// A mutable borrow union's read-borrow sibling: the same pointers, const.
template <typename T> struct read_borrow_union : std::false_type {};
template <typename... Ts> requires (std::is_pointer_v<Ts> && ...)
struct read_borrow_union<::tpy::Union<Ts...>> : std::true_type {
    using type = ::tpy::Union<const std::remove_pointer_t<Ts>*...>;
};

namespace detail {

// The trait answers generated code relies on, pinned in-header (compiled by
// every generated TU) because a union is a DERIVED variant: a trait that
// stopped deducing through the base would answer for the wrong type silently.
struct variant_ref_pins {
    struct A { int x; };
    struct B { int y; };
    using SU = Union<A, B>;
    using BU = Union<A*, B*>;
    static_assert(std::is_same_v<variant_base_t<SU>, std::variant<A, B>>);
    static_assert(std::is_same_v<variant_base_t<BU>, std::variant<A*, B*>>);
};

}  // namespace detail

} // namespace tpy
