/**
 * TurboPython Runtime - Any (typing.Any)
 *
 * Type-erased value cell. Holds any concrete copyable value via std::any
 * plus a per-type ops table for the universal operations (print, str,
 * repr, bool, equals, hash) that the compiler dispatches on raw `Any`.
 *
 * v1 stores copyable contents only -- the std::any backing requires
 * CopyConstructible. Move-only support is deferred (would require a
 * custom wrapper with destroy/move slots replacing std::any).
 *
 * See docs/ANY_TYPE_DESIGN.md for the full design.
 *
 * Depends on: dunder.hpp (__str__, __repr__, __hash__), truthy.hpp
 * (truthy), variant_ref.hpp (union_convert), core.hpp (raise<E>,
 * tpy_panic, demangle_type_name),
 * type_name.hpp (user-facing TPy type names), value_compare.hpp (the
 * cross-type numeric equality leaf, shared with the value union).
 */

#pragma once

#include <any>
#include <concepts>
#include <cstdint>
#include <format>
#include <optional>
#include <ostream>
#include <string>
#include <string_view>
#include <type_traits>
#include <typeinfo>
#include <utility>
#include <variant>

#include "truthy.hpp"
#include "union_type.hpp"
#include "value_compare.hpp"
#include "variant_ref.hpp"

namespace tpy {

// Forward declarations from other tpy headers; these resolve via ADL when
// any.hpp is included after dunder.hpp / builtins.hpp / core.hpp via the
// umbrella tpy.hpp. We do not include them directly to keep this header
// self-contained when read in isolation.

struct AnyOps;

// ---------------------------------------------------------------------
// Any: std::any storage + per-type ops table
// ---------------------------------------------------------------------

struct Any {
    std::any value;
    const AnyOps* ops;

    // Default-constructed Any is the empty/moved-from state. TPy source
    // does not allow this (no default-init for non-trivial types); it
    // arises only from std::any moves. Operations on an empty Any panic
    // -- see any_cast_or_panic / any_eq / any_hash below.
    Any() noexcept : value(), ops(nullptr) {}

    Any(std::any v, const AnyOps* o) noexcept
        : value(std::move(v)), ops(o) {}

    TPY_ALWAYS_INLINE bool empty() const noexcept { return !value.has_value(); }
};

// `isinstance(a, (A, B))` over an Any: one read of `a`. An empty cell's
// `type()` is `typeid(void)`, which matches no member.
template<typename... Ms>
bool any_isinstance(const Any& a) noexcept {
    const std::type_info& t = a.value.type();
    return ((t == typeid(Ms)) || ...);
}

// ---------------------------------------------------------------------
// AnyOps: dispatch table for universal operations
// ---------------------------------------------------------------------
//
// `equals` and `hash` are populated only for types that satisfy the
// corresponding compile-time concept (operator== / tpy::__hash__). When
// null, the runtime path panics or returns False per the design doc.

// A number's canonical value for a comparison across two cells of
// DIFFERENT types: Python's numeric tower compares by value, so `1`,
// `True` and `1.0` are one key. Integers widen to BigInt and floats to
// double, the two spellings the comparison leaf (value_compare.hpp)
// already knows how to pair.
using AnyNumber = std::variant<BigInt, double>;

struct AnyOps {
    void (*print)(std::ostream&, const std::any&);
    void (*str)(std::string&, const std::any&);
    void (*repr)(std::string&, const std::any&);
    bool (*truthy)(const std::any&);
    bool (*equals)(const std::any&, const std::any&);   // null if T not Eq
    std::uint64_t (*hash)(const std::any&);             // null if T not Hashable
    AnyNumber (*as_number)(const std::any&);            // null if T not a number
    // The payload read as a `__len__` result (`from_index`: as an
    // `__index__` result), as CPython's `PyNumber_Index` reads it.
    bool (*length_nonzero)(const std::any&, bool from_index);
    // User-facing TPy type name of the cell's T (e.g. "int", "str",
    // "module.MyClass"). Cold-path; only consulted by panic messages.
    std::string (*type_name)();
};

// ---------------------------------------------------------------------
// Per-T conditional slot generation
// ---------------------------------------------------------------------

namespace detail {

template <typename T>
concept any_str_capable = requires(const T& t) {
    { ::tpy::__str__(t) } -> std::convertible_to<std::string>;
};

// The concept stays on `::tpy::__repr__` rather than `::tpy::repr_of`
// because repr_of is a single template that always SFINAE-passes here
// (then hard-errors inside), so it can't act as a capability check.
// `::tpy::__repr__(t)` resolves against the explicit overload set: if no
// matching __repr__ exists for T (e.g. raw containers like
// std::vector<T>, ordered_set<T> -- they print via *Printer wrappers,
// not free __repr__), the requires-clause cleanly fails and the slot
// falls back to __str__/typeid. The actual call site uses repr_of so
// ADL into a user record's namespace still picks up per-record default
// overrides.
template <typename T>
concept any_repr_direct = requires(const T& t) {
    { ::tpy::__repr__(t) } -> std::convertible_to<std::string>;
};
// A pointer's repr lives on `repr_of` (its pointee's, `None` when null), not
// on a `__repr__` overload: the constraint that overload carries answers for
// it (a pointer would convert to bool and pass `any_repr_direct`).
template <typename T>
concept any_repr_capable =
    (object_pointer<T> && detail::pointee_caps<T>::repr)
    || (!object_pointer<T> && any_repr_direct<T>);

template <typename T>
concept any_eq_capable = requires(const T& a, const T& b) {
    { a == b } -> std::convertible_to<bool>;
};

template <typename T>
concept any_hash_capable = requires(const T& t) {
    { ::tpy::__hash__(t) } -> std::convertible_to<std::uint64_t>;
};

// Mangled typeid name as the fallback for types without __str__/__repr__.
// Python's default is `<ClassName object at 0x...>`; TPy has no class-name
// registry, so the typeid's mangled name is the best we can do.
inline std::string fallback_object_repr(const std::any& a) {
    std::string s = "<";
    s += a.type().name();
    s += " object>";
    return s;
}

// Resolve the per-T value of type T from std::any once, then pick a
// rendering: prefer_repr=false favours __str__ over __repr__ (str/print
// slots); prefer_repr=true inverts (repr slot). Sink can be either
// std::string& (append) or std::ostream& (operator<<); _emit_to is
// overloaded for both.
inline void _emit_to(std::string& buf, std::string_view s) { buf.append(s); }
inline void _emit_to(std::ostream& os, std::string_view s) { os << s; }

template <typename T, bool prefer_repr, typename Sink>
inline void _write_str_or_repr(Sink& sink, const std::any& a) {
    if constexpr (prefer_repr) {
        if constexpr (any_repr_capable<T>) {
            _emit_to(sink, ::tpy::repr_of(std::any_cast<const T&>(a)));
            return;
        } else if constexpr (any_str_capable<T>) {
            _emit_to(sink, ::tpy::__str__(std::any_cast<const T&>(a)));
            return;
        }
    } else {
        if constexpr (any_str_capable<T>) {
            _emit_to(sink, ::tpy::__str__(std::any_cast<const T&>(a)));
            return;
        } else if constexpr (any_repr_capable<T>) {
            _emit_to(sink, ::tpy::repr_of(std::any_cast<const T&>(a)));
            return;
        }
    }
    _emit_to(sink, fallback_object_repr(a));
}

template <typename T>
constexpr void (*str_slot_for() noexcept)(std::string&, const std::any&) {
    return +[](std::string& buf, const std::any& a) {
        _write_str_or_repr<T, /*prefer_repr=*/false>(buf, a);
    };
}

template <typename T>
constexpr void (*print_slot_for() noexcept)(std::ostream&, const std::any&) {
    return +[](std::ostream& os, const std::any& a) {
        _write_str_or_repr<T, /*prefer_repr=*/false>(os, a);
    };
}

template <typename T>
constexpr void (*repr_slot_for() noexcept)(std::string&, const std::any&) {
    return +[](std::string& buf, const std::any& a) {
        _write_str_or_repr<T, /*prefer_repr=*/true>(buf, a);
    };
}

// No `__index__` the compiler resolved for a boxed class payload.
struct no_index_fn {};

// The payload read as a `__len__` result (`from_index`: as an `__index__`
// result), as CPython's `PyNumber_Index` reads it. A class payload's
// `__index__` is `I`, the call the compiler resolved from its TPy type at
// boxing; the C++ type is never asked for one, so an unrelated host member
// of that name is never instantiated.
template <typename T, typename I>
bool payload_length(const T& v, bool from_index) {
    using namespace truth_detail;
    if constexpr (dunder_detail::integer_result<T>) {
        return dunder_detail::length_nonzero(v);
    } else if constexpr (is_optional<T>::value) {
        if (v.has_value()) return payload_length<typename T::value_type, I>(*v, from_index);
        return payload_length<std::monostate, no_index_fn>(std::monostate{}, from_index);
    } else if constexpr (recursive_union_wrapper<T>) {
        return payload_length<std::remove_cvref_t<decltype(v.value)>, no_index_fn>(v.value, from_index);
    } else if constexpr (variant_like<T>) {
        return std::visit([&](const auto& m) -> bool {
            return payload_length<std::remove_cvref_t<decltype(m)>, no_index_fn>(m, from_index);
        }, as_variant(v));
    } else if constexpr (!std::is_same_v<I, no_index_fn>) {
        if (from_index) {
            raise_type_error("__index__ returned non-int (type {})", result_type_name<T>());
        }
        return dunder_detail::index_result_nonzero(I{}(v));
    } else if (from_index) {
        raise_type_error("__index__ returned non-int (type {})", result_type_name<T>());
    } else {
        raise_type_error("'{}' object cannot be interpreted as an integer",
                         result_type_name<T>());
    }
}

// The payload's truth test `P` the compiler built for its class, an
// Optional's or a pointer's presence tested first (`P` takes the payload).
template <typename P, typename T>
bool payload_truth(const T& v) {
    if constexpr (truth_detail::is_optional<T>::value) {
        return v.has_value() && payload_truth<P>(*v);
    } else if constexpr (std::is_pointer_v<T>) {
        return v != nullptr && payload_truth<P>(*v);
    } else if constexpr (!std::is_invocable_v<P, const T&>
                         && read_borrow_union<T>::value) {
        // The box gives read access only, so the test sees the const form.
        return P{}(::tpy::union_convert<typename read_borrow_union<T>::type,
                                        ::tpy::uc::pass_all>(v));
    } else {
        return P{}(v);
    }
}

template <typename T, typename I = no_index_fn>
constexpr bool (*length_slot_for() noexcept)(const std::any&, bool) {
    return +[](const std::any& a, bool from_index) -> bool {
        return payload_length<T, I>(std::any_cast<const T&>(a), from_index);
    };
}

template <typename T>
constexpr bool (*truthy_slot_for() noexcept)(const std::any&) {
    return +[](const std::any& a) -> bool {
        return ::tpy::truthy(std::any_cast<const T&>(a));
    };
}

template <typename T>
constexpr bool (*equals_slot_for() noexcept)(const std::any&, const std::any&) {
    if constexpr (any_eq_capable<T>) {
        return +[](const std::any& a, const std::any& b) -> bool {
            return std::any_cast<const T&>(a) == std::any_cast<const T&>(b);
        };
    } else {
        return nullptr;
    }
}

template <typename T>
constexpr std::uint64_t (*hash_slot_for() noexcept)(const std::any&) {
    if constexpr (any_hash_capable<T>) {
        return +[](const std::any& a) -> std::uint64_t {
            return ::tpy::__hash__(std::any_cast<const T&>(a));
        };
    } else {
        return nullptr;
    }
}

// Numbers only: `char` is a C++ integer but a TPy str-of-one, and the
// value-union leaf keeps it out of the tower for the same reason
// (`vc_char_vs_number`), so the two type-erased forms agree.
template <typename T>
concept any_number_capable =
    std::same_as<T, bool> || vc_cmp_integer<T> || vc_bigint<T>
    || std::is_floating_point_v<T>;

template <typename T>
constexpr AnyNumber (*as_number_slot_for() noexcept)(const std::any&) {
    if constexpr (vc_bigint<T>) {
        return +[](const std::any& a) -> AnyNumber {
            return std::any_cast<const T&>(a);
        };
    } else if constexpr (std::is_floating_point_v<T>) {
        return +[](const std::any& a) -> AnyNumber {
            return static_cast<double>(std::any_cast<const T&>(a));
        };
    } else if constexpr (any_number_capable<T>) {
        return +[](const std::any& a) -> AnyNumber {
            return BigInt(std::any_cast<const T&>(a));
        };
    } else {
        return nullptr;
    }
}

template <typename T>
constexpr std::string (*type_name_slot_for() noexcept)() {
    return +[]() -> std::string { return ::tpy::type_name<T>(); };
}

}  // namespace detail

// `inline constexpr` template variables guarantee a single instance per
// T across translation units in a single binary. Cross-shared-library
// identity is out of scope (TPy builds as one binary).
//
// Every slot is conditionally generated. Slots whose underlying op is
// missing fall back to a sensible default (Python-conformant where
// possible): str/print/repr render `<typeid object>`, truthy is the
// payload's truth test, equals/hash stay null and trigger the documented runtime
// behaviour (== returns False; hash() panics).
template <typename T>
inline constexpr AnyOps any_ops_for = {
    /*print=*/detail::print_slot_for<T>(),
    /*str=*/detail::str_slot_for<T>(),
    /*repr=*/detail::repr_slot_for<T>(),
    /*truthy=*/detail::truthy_slot_for<T>(),
    /*equals=*/detail::equals_slot_for<T>(),
    /*hash=*/detail::hash_slot_for<T>(),
    /*as_number=*/detail::as_number_slot_for<T>(),
    /*length_nonzero=*/detail::length_slot_for<T>(),
    /*type_name=*/detail::type_name_slot_for<T>(),
};

// ---------------------------------------------------------------------
// make_any<T>: factory that wires the value to its per-T ops table
// ---------------------------------------------------------------------
//
// Codegen emits `::tpy::make_any(value)` and lets argument deduction
// pick T -- so the source is `make_any(BigInt(42))` rather than the
// hand-spelled `Any{std::any{BigInt(42)}, &any_ops_for<BigInt>}`.
// Callers must build `value` so its decayed C++ type *is* the desired
// storage typeid (e.g. `BigInt(42)` not `42`, `std::string("hi")` not
// `"hi"`); the codegen layer's _any_storage_form ensures that.

template <typename T>
inline Any make_any(T value) {
    return Any{std::any{std::move(value)}, &any_ops_for<T>};
}

// A payload whose class's truth test the compiler built from its TPy type:
// the cell's truth slot runs that test `P` through const access, rebuilt as
// `P{}` -- the callback is a captureless lambda. Only that slot is built, so
// the default test of `T` is never instantiated. `I` is the payload class's
// `__index__` call (`length_slot_for`).
template <typename T, typename P, typename I>
inline constexpr AnyOps any_ops_with_truth = {
    /*print=*/detail::print_slot_for<T>(),
    /*str=*/detail::str_slot_for<T>(),
    /*repr=*/detail::repr_slot_for<T>(),
    /*truthy=*/+[](const std::any& a) -> bool {
        return detail::payload_truth<P>(std::any_cast<const T&>(a));
    },
    /*equals=*/detail::equals_slot_for<T>(),
    /*hash=*/detail::hash_slot_for<T>(),
    /*as_number=*/detail::as_number_slot_for<T>(),
    /*length_nonzero=*/detail::length_slot_for<T, I>(),
    /*type_name=*/detail::type_name_slot_for<T>(),
};

template <typename T, typename P>
inline Any make_any(T value, P) {
    return Any{std::any{std::move(value)}, &any_ops_with_truth<T, P, detail::no_index_fn>};
}

template <typename T, typename P, typename I>
inline Any make_any(T value, P, I) {
    return Any{std::any{std::move(value)}, &any_ops_with_truth<T, P, I>};
}

// ---------------------------------------------------------------------
// any_cast_or_panic<T>: checked extraction
// ---------------------------------------------------------------------
//
// const-ref overload copies the contents out (auto-coerce paths use
// this). The rvalue overload moves out at last use.

namespace detail {

template <typename T>
TPY_ALWAYS_INLINE void check_any_cast(const Any& a) {
    if (a.empty()) [[unlikely]] {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    if (a.value.type() != typeid(T)) [[unlikely]] {
        ::tpy::raise_type_error("Any holds {}, cannot cast to {}",
                                a.ops->type_name(),
                                ::tpy::type_name<T>());
    }
}

}  // namespace detail

template <typename T>
TPY_ALWAYS_INLINE T any_cast_or_panic(const Any& a) {
    detail::check_any_cast<T>(a);
    return std::any_cast<T>(a.value);
}

template <typename T>
TPY_ALWAYS_INLINE T any_cast_or_panic(Any&& a) {
    detail::check_any_cast<T>(a);
    T moved = std::any_cast<T>(std::move(a.value));
    // Clear the source so the documented "use of empty/moved-from Any"
    // panic fires on subsequent access. std::any_cast<T>(rvalue) does
    // not necessarily empty the source.
    a.value.reset();
    a.ops = nullptr;
    return moved;
}

// ---------------------------------------------------------------------
// any_eq / any_eq_concrete / any_hash
// ---------------------------------------------------------------------
//
// `==` semantics: two cells of ONE type compare through that type's `==`
// (null slot -> False, the only honest answer when T has no notion of
// equality). Two cells of DIFFERENT types are equal only when both are
// numbers with the same value -- the value union's rule, reached through
// the same leaf -- and False otherwise (Python: values of unrelated types
// are never equal). Empty/moved-from Any is never equal to anything.

inline bool any_eq(const Any& a, const Any& b) {
    if (a.empty() || b.empty()) return false;
    if (a.ops == nullptr || b.ops == nullptr) return false;
    if (a.value.type() != b.value.type()) {
        if (a.ops->as_number == nullptr || b.ops->as_number == nullptr) {
            return false;
        }
        return std::visit(
            [](const auto& x, const auto& y) { return detail::py_eq(x, y); },
            a.ops->as_number(a.value), b.ops->as_number(b.value));
    }
    if (a.ops->equals == nullptr) return false;
    return a.ops->equals(a.value, b.value);
}

template <typename U>
bool any_eq_concrete(const Any& a, const U& b) {
    if (a.empty()) return false;
    if (a.value.type() != typeid(U)) return false;
    return std::any_cast<const U&>(a.value) == b;
}

template <typename U>
bool any_eq_concrete(const U& a, const Any& b) {
    return any_eq_concrete<U>(b, a);
}

// Hashing: panics if the contained T is not Hashable, or if the cell
// is empty. Compile-time `hash(any_var)` cannot fail at type check
// because Any satisfies the Hashable concept at the type-system level
// -- the runtime check is the trade-off for accepting arbitrary T.
inline std::uint64_t any_hash(const Any& a) {
    if (a.empty()) {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    if (a.ops == nullptr || a.ops->hash == nullptr) {
        std::string name = (a.ops != nullptr)
            ? a.ops->type_name()
            : ::tpy::demangle_type_name(a.value.type().name());
        ::tpy::raise_type_error("unhashable type: '{}'", name);
    }
    return a.ops->hash(a.value);
}

// Container-element printing routes through `tpy::detail::print_element`,
// which renders strings as `'foo'` (repr-flavoured) so `print(d)` for
// `dict[str, str]` reads `{'k': 'v'}`. Any values inside containers
// follow the same convention -- route through the repr slot rather
// than the str slot used by top-level operator<<.
namespace detail {
inline void print_element(std::ostream& os, const ::tpy::Any& a) {
    if (a.empty()) {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    std::string buf;
    a.ops->repr(buf, a.value);
    os << buf;
}
}  // namespace detail

// ---------------------------------------------------------------------
// Integration with TPy runtime primitives
// ---------------------------------------------------------------------
//
// `__str__(Any)` falls through to `operator<<` via dunder.hpp's
// generic-fallback chain -- defining `operator<<` is enough.
// `__repr__(Any)` needs an explicit definition because the fallback
// would route through `operator<<` (which renders via the str slot,
// not the repr slot) and silently produce the str representation.

inline std::ostream& operator<<(std::ostream& os, const Any& a) {
    if (a.empty()) {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    a.ops->print(os, a.value);
    return os;
}

inline std::string __repr__(const Any& a) {
    if (a.empty()) {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    std::string buf;
    a.ops->repr(buf, a.value);
    return buf;
}

inline std::uint64_t __hash__(const Any& a) {
    return any_hash(a);
}

// The payload's truth through the cell's slot; `truthy`'s template
// excludes `Any`, so its own `empty()` is never read as a container's.
inline bool truthy(const Any& a) {
    if (a.empty()) {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    return a.ops->truthy(a.value);
}

namespace detail {
// CPython names None's type in a dunder-result TypeError.
inline std::string any_result_type_name(const Any& a) {
    std::string name = a.ops->type_name();
    return name == "None" ? "NoneType" : name;
}
}  // namespace detail

inline bool any_bool_result(const Any& a) {
    if (const bool* b = std::any_cast<bool>(&a.value)) return *b;
    raise_type_error("__bool__ should return bool, returned {}",
                     detail::any_result_type_name(a));
}

inline bool any_length_nonzero(const Any& a, bool from_index) {
    if (a.empty()) {
        ::tpy::tpy_panic("use of empty/moved-from Any");
    }
    return a.ops->length_nonzero(a.value, from_index);
}

// Equality: see any_eq. `!=` is the C++20 rewrite of `==`, which is the
// derivation CPython performs for a type with no `__ne__`.

inline bool operator==(const Any& a, const Any& b) {
    return any_eq(a, b);
}

template <typename U>
    requires (!std::same_as<U, Any>)
inline bool operator==(const Any& a, const U& b) {
    return any_eq_concrete<U>(a, b);
}

template <typename U>
    requires (!std::same_as<U, Any>)
inline bool operator==(const U& a, const Any& b) {
    return any_eq_concrete<U>(b, a);
}

// `Any`'s None (`none_of`, `opt_has_value`): the cell holding None, as the
// concrete twin builds (`make_any(std::monostate{})`) and tests it.
template<> inline Any none_of<Any>() {
    return make_any(std::monostate{});
}

inline bool opt_has_value(const Any& x) {
    return !(x.value.has_value() && x.value.type() == typeid(std::monostate));
}

}  // namespace tpy

// std::hash<tpy::Any> for use as a key in std::unordered_map / set
// based containers (TPy's ordered_map / ordered_set). Routes through
// the per-type hash slot; panics if the contained T isn't Hashable.
template <>
struct std::hash<::tpy::Any> {
    std::size_t operator()(const ::tpy::Any& a) const {
        return static_cast<std::size_t>(::tpy::any_hash(a));
    }
};

// std::format / f-string support: route through the str slot. Format
// specs are not currently supported on Any (the design defers richer
// dispatch); only `{}` is accepted.
template <>
struct std::formatter<::tpy::Any> {
    constexpr auto parse(std::format_parse_context& ctx) {
        auto it = ctx.begin();
        if (it != ctx.end() && *it != '}') {
            throw std::format_error(
                "format specs on Any are not supported -- narrow first");
        }
        return it;
    }

    auto format(const ::tpy::Any& a, std::format_context& ctx) const {
        if (a.empty()) {
            ::tpy::tpy_panic("use of empty/moved-from Any");
        }
        std::string buf;
        a.ops->str(buf, a.value);
        return std::format_to(ctx.out(), "{}", buf);
    }
};
