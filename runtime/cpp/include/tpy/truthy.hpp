/**
 * TurboPython Runtime - Python's truth test
 *
 * `::tpy::truthy(x)` is the one runtime answer to `bool(x)`, `if x:` and every
 * other truth position (all / any / filter(None, ..), an open `T`, an `Any`
 * payload). CPython's order: the type's `__bool__`, else `__len__() != 0`,
 * else True; None is False; an optional or a pointer is engaged AND its
 * payload's truth; a union is its active member's truth; a tuple is
 * non-empty. A C++ class TPy did not write is tested by its `operator
 * bool` member, else its `__bool__` member, else a free `__bool__` (its
 * result converted), else its `__len__`. Where the TPy type holds a class,
 * the compiler calls the class's own truth dunder instead (the explicit
 * `x.__bool__()` / `x.__len__()` call, checked by `len_truth` /
 * `bool_result_truth`); this test answers the builtin values and the
 * positions where only the C++ type is known.
 *
 * The argument is taken by forwarding reference, so a dunder runs with the
 * access the caller has: a mutating `__bool__` runs on a mutable argument, and
 * on a const one the test raises TypeError (the dunder cannot run there).
 *
 * Included by every runtime header that instantiates it (builtins.hpp,
 * itertools.hpp, any.hpp); the free `__bool__` / `__len__` / `storage_empty`
 * calls are unqualified, so overloads declared after this header (in the
 * argument's namespace) are found at instantiation.
 */

#pragma once

#include <array>
#include <cstdint>
#include <limits>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

#include "bigint.hpp"
#include "core.hpp"
#include "dunder.hpp"
#include "enum.hpp"
#include "ordered_map.hpp"
#include "type_name.hpp"
#include "type_traits.hpp"
#include "union_type.hpp"

namespace tpy {

struct Any;
// Defined in any.hpp; declared here so the qualified calls below (an
// optional, a pointer, a union member, a container element) find them.
inline bool truthy(const Any& a);
// A `__bool__ -> Any` result: the bool it holds, else TypeError.
inline bool any_bool_result(const Any& a);
// A `__len__ -> Any` (or `__index__ -> Any`) result: the integer it holds,
// read as a length, else TypeError.
inline bool any_length_nonzero(const Any& a, bool from_index);
template<typename T> class ordered_set;
template<typename K, typename V> struct dict_keys_view;
template<typename K, typename V> struct dict_values_view;
template<typename K, typename V> struct dict_items_view;

// Full-width emptiness of a builtin storage, read through its C++ base so a
// subclass's own `empty()` never decides.
template<typename T, typename A>
constexpr bool storage_empty(const std::vector<T, A>& x) noexcept { return x.empty(); }
template<typename C, typename Tr, typename A>
constexpr bool storage_empty(const std::basic_string<C, Tr, A>& x) noexcept { return x.empty(); }
template<typename C, typename Tr>
constexpr bool storage_empty(std::basic_string_view<C, Tr> x) noexcept { return x.empty(); }
template<typename T, std::size_t E>
constexpr bool storage_empty(std::span<T, E> x) noexcept { return x.empty(); }
template<typename T, std::size_t N>
constexpr bool storage_empty(const std::array<T, N>&) noexcept { return N == 0; }
template<typename K, typename V>
bool storage_empty(const ordered_map<K, V>& x) noexcept { return x.empty(); }
template<typename T>
bool storage_empty(const ordered_set<T>& x) noexcept { return x.empty(); }
template<typename K, typename V>
bool storage_empty(const dict_keys_view<K, V>& x) noexcept { return x.empty(); }
template<typename K, typename V>
bool storage_empty(const dict_values_view<K, V>& x) noexcept { return x.empty(); }
template<typename K, typename V>
bool storage_empty(const dict_items_view<K, V>& x) noexcept { return x.empty(); }

namespace truth_detail {

template<typename T> struct is_optional : std::false_type {};
template<typename T> struct is_optional<std::optional<T>> : std::true_type {};
template<typename T> struct is_unique_ptr : std::false_type {};
template<typename T, typename D> struct is_unique_ptr<std::unique_ptr<T, D>> : std::true_type {};

// `std::variant` itself or a class deriving one (`::tpy::Union`).
template<typename... Ts>
const std::variant<Ts...>& as_variant(const std::variant<Ts...>& v) noexcept { return v; }
template<typename... Ts>
std::variant<Ts...>& as_variant(std::variant<Ts...>& v) noexcept { return v; }
template<typename T>
concept variant_like = requires(T& t) { as_variant(t); };

// The wrapper struct of a recursive union alias (`type Tree = int32 |
// list[Tree]`): its union is the `value` member. The wrapper carries no tag
// of its own; its `variant_type` being a `::tpy::Union` is what tells it
// from a C++ class that happens to declare the same member names.
template<typename T>
concept recursive_union_wrapper = requires {
    typename T::variant_type;
    requires is_tpy_union_v<typename T::variant_type>;
    requires std::same_as<decltype(T::value), typename T::variant_type>;
};

template<typename T>
concept tuple_like = requires { std::tuple_size<T>::value; };

using dunder_detail::member_bool_any;
using dunder_detail::free_len;
template<typename T>
concept member_len_any = requires(T& t) { t.__len__(); } || requires(const T& t) { t.__len__(); }
                         || requires(T&& t) { std::move(t).__len__(); };
template<typename T>
concept free_bool = requires(const T& t) { static_cast<bool>(__bool__(t)); };
template<typename T>
concept storage = requires(const T& t) { storage_empty(t); };

template<typename T>
TPY_COLD_NORETURN inline void raise_mutating(const char* dunder) {
    raise_type_error("cannot test the truth of {} here: its {} mutates self",
                     ::tpy::type_name<T>(), dunder);
}

// A dunder result is checked by the value it holds, not its declared C++
// type: an Optional, a union or an `Any` result is valid when its active
// value is, as CPython only ever sees that value.
template<typename R>
concept none_value = std::is_void_v<R> || std::is_same_v<R, std::monostate>
                     || std::is_same_v<R, std::nullopt_t> || std::is_same_v<R, std::nullptr_t>;

template<typename R>
std::string result_type_name() {
    if constexpr (none_value<R>) return "NoneType";
    else return ::tpy::type_name<R>();
}

// A `__bool__` result: CPython accepts only a bool.
template<typename R>
constexpr bool bool_result(R&& r) {
    using B = std::remove_cvref_t<R>;
    if constexpr (std::is_same_v<B, bool>) {
        return r;
    } else if constexpr (std::is_same_v<B, Any>) {
        return any_bool_result(r);
    } else if constexpr (is_optional<B>::value) {
        if (r.has_value()) return bool_result(*r);
        raise_type_error("__bool__ should return bool, returned NoneType");
    } else if constexpr (recursive_union_wrapper<B>) {
        return bool_result(r.value);
    } else if constexpr (variant_like<B>) {
        return std::visit([](auto&& m) -> bool { return bool_result(m); }, as_variant(r));
    } else {
        raise_type_error("__bool__ should return bool, returned {}", result_type_name<B>());
    }
}

// `x.__bool__()` / `__bool__(x)` run once, then checked.
template<typename Call>
constexpr bool checked_bool(Call&& call) {
    if constexpr (std::is_void_v<decltype(call())>) {
        call();
        raise_type_error("__bool__ should return bool, returned NoneType");
    } else {
        return bool_result(call());
    }
}

template<typename E>
constexpr bool enum_truth(E e) noexcept {
    if constexpr (requires { ::tpy::EnumUtil<E>::int_valued; }) {
        if constexpr (!::tpy::EnumUtil<E>::int_valued) return true;
        else return std::to_underlying(e) != 0;
    } else {
        return std::to_underlying(e) != 0;
    }
}

}  // namespace truth_detail

namespace dunder_detail {

template<typename R>
concept integer_result =
    std::is_same_v<R, bool> || (std::is_integral_v<R> && !std::is_same_v<R, char>)
    || std::derived_from<R, BigInt>
    || (std::is_enum_v<R> && requires { requires ::tpy::EnumUtil<R>::int_valued; });

// An `__index__` result: an integer, read as a length (one step, as
// CPython: an `__index__` result's own `__index__` is never called).
template<typename I>
bool index_result_nonzero(I&& v) {
    using R = std::remove_cvref_t<I>;
    using namespace truth_detail;
    if constexpr (integer_result<R>) {
        return length_nonzero(v);
    } else if constexpr (std::is_same_v<R, Any>) {
        return any_length_nonzero(v, true);
    } else if constexpr (is_optional<R>::value) {
        if (v.has_value()) return index_result_nonzero(*v);
        raise_type_error("__index__ returned non-int (type NoneType)");
    } else if constexpr (recursive_union_wrapper<R>) {
        return index_result_nonzero(v.value);
    } else if constexpr (variant_like<R>) {
        return std::visit([](auto&& m) -> bool { return index_result_nonzero(m); },
                          as_variant(v));
    } else {
        raise_type_error("__index__ returned non-int (type {})", result_type_name<R>());
    }
}

// A `__len__` result's truth, as CPython's `PyNumber_Index` reads it: an
// integer, else the result's `__index__` -- always called, so its effects
// and exceptions happen -- whose own result must be an integer.
template<typename N>
bool len_result_nonzero(N&& n) {
    using R = std::remove_cvref_t<N>;
    using namespace truth_detail;
    if constexpr (integer_result<R>) {
        return length_nonzero(n);
    } else if constexpr (std::is_same_v<R, Any>) {
        return any_length_nonzero(n, false);
    } else if constexpr (is_optional<R>::value) {
        if (n.has_value()) return len_result_nonzero(*n);
        raise_type_error("'NoneType' object cannot be interpreted as an integer");
    } else if constexpr (std::is_pointer_v<R>) {
        // A borrowed Optional of a class (`Idx | None`): present, its class.
        if (n != nullptr) return len_result_nonzero(*n);
        raise_type_error("'NoneType' object cannot be interpreted as an integer");
    } else if constexpr (none_value<R>) {
        raise_type_error("'NoneType' object cannot be interpreted as an integer");
    } else if constexpr (recursive_union_wrapper<R>) {
        return len_result_nonzero(n.value);
    } else if constexpr (variant_like<R>) {
        return std::visit([](auto&& m) -> bool { return len_result_nonzero(m); },
                          as_variant(n));
    } else if constexpr (requires { n.__index__(); }) {
        if constexpr (std::is_void_v<decltype(n.__index__())>) {
            n.__index__();
            raise_type_error("__index__ returned non-int (type NoneType)");
        } else {
            return index_result_nonzero(n.__index__());
        }
    } else if constexpr (requires(R& r) { r.__index__(); }) {
        raise_type_error("cannot call {}.__index__ here: it mutates self",
                         ::tpy::type_name<R>());
    } else {
        raise_type_error("'{}' object cannot be interpreted as an integer",
                         result_type_name<R>());
    }
}

// The class's own `__len__` call, its result read as a length.
template<typename F>
bool member_len_truth(F&& call) {
    if constexpr (std::is_void_v<decltype(call())>) {
        call();
        raise_type_error("'NoneType' object cannot be interpreted as an integer");
    } else {
        return len_result_nonzero(call());
    }
}

}  // namespace dunder_detail

template<typename T>
    requires (!std::is_array_v<std::remove_reference_t<T>>)
             && (!std::same_as<std::remove_cvref_t<T>, Any>)
TPY_ALWAYS_INLINE constexpr bool truthy(T&& x);

// A string literal is a str: true unless it is "".
template<std::size_t N>
constexpr bool truthy(const char (&)[N]) noexcept { return N > 1; }

namespace truth_detail {

template<typename P>
constexpr bool pointer_truth(P p) {
    using E = std::remove_cv_t<std::remove_pointer_t<P>>;
    if constexpr (std::is_void_v<E> || std::is_function_v<E>) {
        return p != nullptr;
    } else if constexpr (!requires { sizeof(E); }
                         || !requires(P q) { ::tpy::truthy(*q); }) {
        // Stopgap: an opaque native handle (`Ptr[Opaque]`, no C++
        // definition) or a pointee no truth operation takes (a C array)
        // cannot be tested through, so only its null test runs. Removed by
        // TODO.md "Optional borrow form gets its own C++ type".
        return p != nullptr;
    } else {
        return p != nullptr && ::tpy::truthy(*p);
    }
}

// A class's own `__bool__`, run with the access the caller has and its
// result checked as CPython checks it.
template<typename T>
constexpr bool member_bool_truth(T& x) {
    if constexpr (requires { x.__bool__(); }) {
        return checked_bool([&]() -> decltype(auto) { return x.__bool__(); });
    } else if constexpr (requires { std::move(std::as_const(x)).__bool__(); }) {
        // A readonly consuming `__bool__` writes nothing, so it runs on the
        // value it is handed, as on a copy, without taking it over.
        return checked_bool([&]() -> decltype(auto) {
            return std::move(std::as_const(x)).__bool__();
        });
    } else {
        raise_mutating<std::remove_cvref_t<T>>("__bool__");
    }
}

}  // namespace truth_detail

template<typename T>
    requires (!std::is_array_v<std::remove_reference_t<T>>)
             && (!std::same_as<std::remove_cvref_t<T>, Any>)
TPY_ALWAYS_INLINE constexpr bool truthy(T&& x) {
    using D = std::remove_cvref_t<T>;
    using namespace truth_detail;
    if constexpr (std::is_same_v<D, bool>) {
        return x;
    } else if constexpr (std::is_same_v<D, std::nullptr_t> || std::is_same_v<D, std::monostate>) {
        return false;
    } else if constexpr (std::is_same_v<D, char>) {
        // A one-character str, NUL included.
        return true;
    } else if constexpr (vector_bool_proxy<D>) {
        return static_cast<bool>(x);
    } else if constexpr (std::is_arithmetic_v<D>) {
        return x != 0;
    } else if constexpr (std::is_enum_v<D>) {
        return enum_truth(x);
    } else if constexpr (std::is_pointer_v<D>) {
        return pointer_truth(x);
    } else if constexpr (is_optional<D>::value) {
        return x.has_value() && ::tpy::truthy(*x);
    } else if constexpr (is_unique_ptr<D>::value) {
        // `Own[@dynamic P]`: the protocol's own `__bool__`, the one truth the
        // erased object carries.
        if constexpr (member_bool_any<typename D::element_type>) {
            return x != nullptr && ::tpy::truthy(*x);
        } else {
            if (x == nullptr) return false;
            raise_type_error("cannot test the truth of a {} value: its protocol declares no __bool__",
                             ::tpy::type_name<typename D::element_type>());
        }
    } else if constexpr (recursive_union_wrapper<D>) {
        return ::tpy::truthy(x.value);
    } else if constexpr (variant_like<D>) {
        return std::visit([](auto&& m) -> bool { return ::tpy::truthy(m); }, as_variant(x));
    } else if constexpr (std::derived_from<D, BigInt>) {
        // An `int` subclass's own `__bool__` comes before `int.__bool__`,
        // which comes before its own `__len__` in the MRO.
        if constexpr (member_bool_any<D>) return member_bool_truth(x);
        else return static_cast<bool>(static_cast<const BigInt&>(x));
    } else if constexpr (requires(const D& d) { d.operator bool(); }) {
        // A C++ class's own truth (an `operator bool` member), which a TPy
        // class never declares: what a value whose TPy type is not known
        // here tests by, before a member `__bool__` or an incidental C++
        // `__len__`. A conversion to an integer or a pointer is no truth of
        // its own.
        return std::as_const(x).operator bool();
    } else if constexpr (member_bool_any<D>) {
        return member_bool_truth(x);
    } else if constexpr (is_dyn_protocol_base_v<D>) {
        raise_type_error("cannot test the truth of a {} value: its protocol declares no __bool__",
                         ::tpy::type_name<D>());
    } else if constexpr (free_bool<D>) {
        // A C++ free `__bool__` a TPy class never declares: its result
        // converts to bool, as a C++ caller reads it.
        return static_cast<bool>(__bool__(std::as_const(x)));
    } else if constexpr (member_len_any<D>) {
        if constexpr (requires { x.__len__(); }) {
            return dunder_detail::member_len_truth([&]() -> decltype(auto) { return x.__len__(); });
        } else if constexpr (requires { std::move(std::as_const(x)).__len__(); }) {
            // A readonly consuming `__len__` writes nothing, so it runs on
            // the value it is handed, as `member_bool_truth` runs a
            // `__bool__`.
            return dunder_detail::member_len_truth([&]() -> decltype(auto) {
                return std::move(std::as_const(x)).__len__();
            });
        } else {
            raise_mutating<D>("__len__");
        }
    } else if constexpr (storage<D>) {
        return !storage_empty(x);
    } else if constexpr (tuple_like<D>) {
        return std::tuple_size<D>::value > 0;
    } else if constexpr (free_len<D>) {
        return dunder_detail::len_result_nonzero(__len__(std::as_const(x)));
    } else {
        return true;
    }
}

// -- the result checks of a truth dunder the compiler calls itself --
//
// Where the compiler builds the truth test as the TPy call CPython makes
// (`x.__len__()`, `x.__bool__()`), these check its result as CPython's
// truth test does: generic over the result's own type, so a length is
// never narrowed or widened on the way (`tpy._core._functions.len_truth`).

// A `__len__` result: ValueError when negative, else nonzero; an Optional,
// union or `Any` result by the value it holds.
template<typename N>
constexpr bool len_truth(N&& n) { return dunder_detail::len_result_nonzero(std::forward<N>(n)); }

// The result of the `__index__` call made on a `__len__` result.
template<typename I>
constexpr bool index_truth(I&& i) { return dunder_detail::index_result_nonzero(std::forward<I>(i)); }

// A `__bool__` result whose declared type is not `bool`: CPython accepts
// only a bool.
template<typename R>
constexpr bool bool_result_truth(R&& r) { return truth_detail::bool_result(std::forward<R>(r)); }

// The TypeError a truth test raises where CPython's call does
// (`tpy._core._functions.truth_raise`).
[[noreturn]] inline bool truth_raise(std::string_view message) {
    raise_type_error("{}", message);
}

// The truth of a value whose operation is `truthy`'s own: the predicate an
// `Any` box takes where the compiler passes none.
struct truth_default_fn {
    template<typename T>
    constexpr bool operator()(T&& x) const { return ::tpy::truthy(std::forward<T>(x)); }
};
inline constexpr truth_default_fn truth_default{};

// `None.__bool__` and `int.__bool__` of an int-valued enum member (an
// IntEnum, an `(int, Enum)` mixin), so the C++ `Truthy` concept agrees with
// sema; a plain Enum has none, as in CPython.
constexpr bool __bool__(std::monostate) noexcept { return false; }
constexpr bool __bool__(std::nullopt_t) noexcept { return false; }
template<typename E>
    requires std::is_enum_v<E> && requires { requires ::tpy::EnumUtil<E>::int_valued; }
constexpr bool __bool__(E e) noexcept { return std::to_underlying(e) != 0; }

// The free `__bool__` of a pointer: Optional truth, as `bool(p)` tests a
// `Ptr` (its stub has no `__bool__`; `p.__bool__()` is the pointee's). Taken
// as `const P&` so a string literal never deduces as a pointer here.
template<typename P>
    requires std::is_pointer_v<P>
constexpr bool __bool__(const P& p) { return ::tpy::truthy(p); }

}  // namespace tpy
