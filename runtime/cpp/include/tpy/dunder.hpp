/**
 * TurboPython Runtime - Dunder Free Functions
 *
 * Protocol free functions (__len__, __getitem__, __setitem__) that bridge
 * Python dunder methods to C++ types. Overloads handle index normalization
 * and bounds checking (Python semantics). Default templates forward to the
 * user type's own dunder method.
 */

#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <expected>

#include "lookup_key.hpp"
#include <format>
#include <functional>
#include <limits>
#include <memory>
#include <ranges>
#include <span>
#include <sstream>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <vector>

#include "bigint.hpp"
#include "buffer_types.hpp"
#include "enum.hpp"
#include "format.hpp"
#include "container_ops.hpp"
#include "next_iter.hpp"
#include "ordered_map.hpp"
#include "own_iter.hpp"
#include "span_iter.hpp"
#include "type_name.hpp"

namespace tpy {

// =============================================
// tpy::__len__
// =============================================

// Overload: std::vector (most specific, checked first)
template<typename T>
int32_t __len__(const std::vector<T>& x) {
    return static_cast<int32_t>(x.size());
}

// Overload: std::array
template<typename T, std::size_t N>
int32_t __len__(const std::array<T, N>& x) {
    return static_cast<int32_t>(x.size());
}

// Overload: std::span (const and non-const)
template<typename T>
int32_t __len__(std::span<const T> x) {
    return static_cast<int32_t>(x.size());
}

template<typename T>
int32_t __len__(std::span<T> x) {
    return static_cast<int32_t>(x.size());
}

// Overload: std::string
inline int32_t __len__(const std::string& x) {
    return static_cast<int32_t>(x.size());
}

// Overload: std::string_view
inline int32_t __len__(std::string_view x) {
    return static_cast<int32_t>(x.size());
}

// Overloads: the owning byte buffers. Deduction DOES see through a derived
// class, so the std::vector overload above is viable for them -- these exist
// because they are non-template EXACT matches, which beat that template's
// derived-to-base conversion, and because keeping the answer beside the type
// is what lets a future buffer differ.
inline int32_t __len__(const Bytes& x) {
    return static_cast<int32_t>(x.size());
}

inline int32_t __len__(const ByteArray& x) {
    return static_cast<int32_t>(x.size());
}

// Overload: a string literal. A `char*` is a pointer to one char, never a
// C string (see `object_pointer`).
template<std::size_t N>
inline int32_t __len__(const char (&x)[N]) {
    return static_cast<int32_t>(literal_view(x).size());
}

// Overload: char (char type -- always length 1)
inline int32_t __len__(char) {
    return 1;
}

// Overload: ordered_map (dict)
template<typename K, typename V>
int32_t __len__(const ordered_map<K, V>& x) {
    return x.size();
}

// Default template: user types that define __len__() method
// This is checked last due to the requires clause
template<typename T>
    requires requires(const T& t) { { t.__len__() } -> std::convertible_to<int32_t>; }
TPY_ALWAYS_INLINE int32_t __len__(const T& x) {
    // CPython validates the length slot's result for every consumer (len(),
    // truthiness, reversed(), ...), not just for len(); guard here so all share it.
    int32_t n = x.__len__();
    if (n < 0) [[unlikely]] raise_value_error("__len__() should return >= 0");
    return n;
}

// User types returning BigInt from __len__()
template<typename T>
    requires (requires(const T& t) { { t.__len__() } -> std::same_as<BigInt>; }
              && !requires(const T& t) { { t.__len__() } -> std::convertible_to<int32_t>; })
TPY_ALWAYS_INLINE int32_t __len__(const T& x) {
    // to_fixed_check narrows the BigInt (OverflowError on an oversized result); a
    // negative in-range result is still ValueError, like the int-convertible branch.
    int32_t n = x.__len__().template to_fixed_check<int32_t>();
    if (n < 0) [[unlikely]] raise_value_error("__len__() should return >= 0");
    return n;
}

// =============================================
// tpy::__getitem__
// =============================================

// Overload: std::vector
template<typename T>
TPY_ALWAYS_INLINE decltype(auto) __getitem__(const std::vector<T>& x, int32_t i) {
    auto idx = normalize_index(x, i, "list index out of range");
    return x[idx];
}

template<typename T>
TPY_ALWAYS_INLINE decltype(auto) __getitem__(std::vector<T>& x, int32_t i) {
    auto idx = normalize_index(x, i, "list index out of range");
    return x[idx];
}

// Overload: std::array
template<typename T, std::size_t N>
TPY_ALWAYS_INLINE decltype(auto) __getitem__(const std::array<T, N>& x, int32_t i) {
    auto idx = normalize_index(x, i, "array index out of range");
    return x[idx];
}

template<typename T, std::size_t N>
TPY_ALWAYS_INLINE decltype(auto) __getitem__(std::array<T, N>& x, int32_t i) {
    auto idx = normalize_index(x, i, "array index out of range");
    return x[idx];
}

// Overload: std::span (const)
template<typename T>
TPY_ALWAYS_INLINE decltype(auto) __getitem__(std::span<const T> x, int32_t i) {
    auto idx = normalize_index(x, i, "span index out of range");
    return x[idx];
}

// Overload: std::span (mutable)
template<typename T>
TPY_ALWAYS_INLINE T& __getitem__(std::span<T> x, int32_t i) {
    auto idx = normalize_index(x, i, "span index out of range");
    return x[idx];
}

// Overload: std::string
inline char __getitem__(const std::string& x, int32_t i) {
    auto idx = normalize_index(x, i, "string index out of range");
    return x[idx];
}

// Overload: std::string_view
inline char __getitem__(std::string_view x, int32_t i) {
    auto idx = normalize_index(x, i, "string index out of range");
    return x[idx];
}

// Overload: ordered_map (dict) -- the key is forwarded in the form it arrives
// in; ordered_map::find decides whether it can probe the table directly.
template<typename K, typename V, typename KeyArg>
const V& __getitem__(const ordered_map<K, V>& m, const KeyArg& key) {
    auto it = m.find(key);
    if (it == m.items_end()) raise_key_error("KeyError");
    return (*it).second;
}

template<typename K, typename V, typename KeyArg>
V& __getitem__(ordered_map<K, V>& m, const KeyArg& key) {
    auto it = m.find(key);
    if (it == m.items_end()) raise_key_error("KeyError");
    return (*it).second;
}

// Default template: user types that define __getitem__() method. The key is a
// deduced K, as for __setitem__ / __delitem__: a fixed int32_t parameter would
// truncate a wider key (an int64 one) before the user method sees it.
template<typename T, typename K>
    requires requires(const T& t, K&& k) { t.__getitem__(std::forward<K>(k)); }
decltype(auto) __getitem__(const T& x, K&& k) {
    return x.__getitem__(std::forward<K>(k));
}

template<typename T, typename K>
    requires requires(T& t, K&& k) { t.__getitem__(std::forward<K>(k)); }
decltype(auto) __getitem__(T& x, K&& k) {
    return x.__getitem__(std::forward<K>(k));
}

// =============================================
// tpy::__setitem__
// =============================================

// Overload: std::vector
template<typename T, typename V>
TPY_ALWAYS_INLINE void __setitem__(std::vector<T>& x, int32_t i, V&& v) {
    auto idx = normalize_index(x, i, "list assignment index out of range");
    x[idx] = std::forward<V>(v);
}

// Overload: std::array
template<typename T, std::size_t N, typename V>
TPY_ALWAYS_INLINE void __setitem__(std::array<T, N>& x, int32_t i, V&& v) {
    auto idx = normalize_index(x, i, "array index out of range");
    x[idx] = std::forward<V>(v);
}

// Overload: std::span (mutable)
template<typename T, typename V>
TPY_ALWAYS_INLINE void __setitem__(std::span<T> x, int32_t i, V&& v) {
    auto idx = normalize_index(x, i, "span index out of range");
    x[idx] = std::forward<V>(v);
}

// Overload: ordered_map (dict)
template<typename K, typename V, typename KeyArg, typename ValArg>
void __setitem__(ordered_map<K, V>& m, const KeyArg& key, ValArg&& value) {
    // K(key) avoids double-conversion (find takes const K&); value is
    // forwarded raw into insert_or_assign's universal-ref VV.
    m.insert_or_assign(K(key), std::forward<ValArg>(value));
}

// Default template: user types that define __setitem__() method. The key is a
// deduced K (not just int32_t) so a non-int key (e.g. a str-keyed mapping)
// dispatches to the user method; the `requires` gate keeps non-mapping types
// out, and the concrete container overloads above stay more-specialized.
template<typename T, typename K, typename V>
    requires requires(T& t, K&& k, V&& val) { t.__setitem__(std::forward<K>(k), std::forward<V>(val)); }
void __setitem__(T& x, K&& k, V&& v) {
    x.__setitem__(std::forward<K>(k), std::forward<V>(v));
}

// =============================================
// tpy::__delitem__
// =============================================

// Overload: std::vector (list)
template<typename T>
TPY_ALWAYS_INLINE void __delitem__(std::vector<T>& x, int32_t i) {
    auto idx = normalize_index(x, i, "list assignment index out of range");
    x.erase(x.begin() + static_cast<std::ptrdiff_t>(idx));
}

// Overload: ordered_map (dict) -- throws KeyError on missing key
template<typename K, typename V, typename KeyArg>
void __delitem__(ordered_map<K, V>& m, const KeyArg& key) {
    if (!m.erase(key)) {
        raise_key_error("KeyError");
    }
}

// Default template: user types that define __delitem__() method. Deduced key K
// (not just int32_t) so a non-int key dispatches to the user method.
template<typename T, typename K>
    requires requires(T& t, K&& k) { t.__delitem__(std::forward<K>(k)); }
void __delitem__(T& x, K&& k) {
    x.__delitem__(std::forward<K>(k));
}

// =============================================
// tpy::__bool__
// =============================================

// Only the builtins that define `__bool__` in Python have an overload here:
// str, bytes, dict, set and list do not, so their truth test (and a
// subclass's `__len__` override) is `::tpy::truthy`'s (truthy.hpp).

namespace dunder_detail {
// A class's own `__bool__` of any constness and any result type: an
// expression test rather than `&T::__bool__`, which an overload set fails.
// A consuming one (`self: Own[Self]`) is an rvalue member.
template<typename T>
concept member_bool_any = requires(T& t) { t.__bool__(); } || requires(const T& t) { t.__bool__(); }
                          || requires(T&& t) { std::move(t).__bool__(); };
template<typename T>
concept member_len = requires(const T& t) { t.__len__(); };
// An integer result as CPython reads a length: ValueError when negative,
// OverflowError past Py_ssize_t, never narrowed to `int32_t`. A `char` is
// a str, not an integer; an int-valued enum member is one. A result of any
// other type is checked by value first (truthy.hpp `len_result_nonzero`).
template<typename R>
bool length_nonzero(const R& n) {
    if constexpr (std::is_same_v<R, bool>) {
        return n;
    } else if constexpr (std::is_integral_v<R> && !std::is_same_v<R, char>) {
        if constexpr (std::is_signed_v<R>) {
            if (n < 0) [[unlikely]] raise_value_error("__len__() should return >= 0");
        } else if constexpr (sizeof(R) >= sizeof(int64_t)) {
            if (n > static_cast<R>(std::numeric_limits<int64_t>::max())) [[unlikely]]
                raise_overflow_error("cannot fit 'int' into an index-sized integer");
        }
        return n != 0;
    } else if constexpr (std::derived_from<R, BigInt>) {
        const BigInt& b = n;
        int64_t v = 0;
        if (!b.to_i64_checked(v)) [[unlikely]] {
            if (b.sign() < 0) raise_value_error("__len__() should return >= 0");
            raise_overflow_error("cannot fit 'int' into an index-sized integer");
        }
        if (v < 0) [[unlikely]] raise_value_error("__len__() should return >= 0");
        return v != 0;
    } else if constexpr (std::is_enum_v<R> && requires { ::tpy::EnumUtil<R>::int_valued; }) {
        if constexpr (::tpy::EnumUtil<R>::int_valued) {
            return length_nonzero(std::to_underlying(n));
        } else {
            raise_type_error("'{}' object cannot be interpreted as an integer",
                             ::tpy::type_name<R>());
        }
    } else {
        raise_type_error("'{}' object cannot be interpreted as an integer",
                         ::tpy::type_name<R>());
    }
}
} // namespace dunder_detail

// A `list[bool]` element: a bit proxy class, not a `bool` (libc++'s
// `const_reference` is a class too; libstdc++'s is plain `bool`).
template<typename T>
concept vector_bool_proxy =
    (std::same_as<T, std::vector<bool>::reference>
     || std::same_as<T, std::vector<bool>::const_reference>)
    && (!std::same_as<T, bool>);

// A `bool` compares with a `BigInt` through its conversion, which a proxy
// would need a second one for.
template<vector_bool_proxy R>
bool operator==(const R& a, const BigInt& b) { return static_cast<bool>(a) == b; }
template<vector_bool_proxy R>
bool operator<(const R& a, const BigInt& b) { return static_cast<bool>(a) < b; }
template<vector_bool_proxy R>
bool operator<(const BigInt& a, const R& b) { return a < static_cast<bool>(b); }
template<vector_bool_proxy R>
bool operator<=(const R& a, const BigInt& b) { return static_cast<bool>(a) <= b; }
template<vector_bool_proxy R>
bool operator<=(const BigInt& a, const R& b) { return a <= static_cast<bool>(b); }
template<vector_bool_proxy R>
bool operator>(const R& a, const BigInt& b) { return static_cast<bool>(a) > b; }
template<vector_bool_proxy R>
bool operator>(const BigInt& a, const R& b) { return a > static_cast<bool>(b); }
template<vector_bool_proxy R>
bool operator>=(const R& a, const BigInt& b) { return static_cast<bool>(a) >= b; }
template<vector_bool_proxy R>
bool operator>=(const BigInt& a, const R& b) { return a >= static_cast<bool>(b); }

// The builtins that define `__bool__`: `bool(x)` renders this one call for
// every argument. Each overload takes its type exactly, or a class deriving
// it -- an implicit conversion to `bool`, `BigInt` or `std::string_view`
// would make every pointer, `std::optional` or class with a conversion
// operator look Truthy to the concept.
template<typename T>
    requires std::same_as<T, bool>
constexpr bool __bool__(T x) noexcept { return x; }
template<typename T>
    requires std::integral<T> && (!std::same_as<T, bool>) && (!std::same_as<T, char>)
constexpr bool __bool__(T x) noexcept { return x != 0; }
// A `char` is a one-character str, which has no `__bool__`: its truth test is
// its `__len__`, and the deletion keeps it from promoting to the int overload.
bool __bool__(char) = delete;
template<std::floating_point T>
constexpr bool __bool__(T x) noexcept { return x != 0; }
// An `int` subclass inherits `int.__bool__` unless it defines its own,
// whatever its constness or result type. The test reads through the base,
// so a subclass's own `!=` is not what runs.
template<typename T>
    requires std::derived_from<T, BigInt> && (!dunder_detail::member_bool_any<T>)
inline bool __bool__(const T& x) { return static_cast<bool>(static_cast<const BigInt&>(x)); }
template<vector_bool_proxy R>
constexpr bool __bool__(const R& x) noexcept { return static_cast<bool>(x); }

// Default template: user types that define __bool__() method
template<typename T>
    requires requires(const T& t) { { t.__bool__() } -> std::convertible_to<bool>; }
bool __bool__(const T& x) {
    return x.__bool__();
}
// Mutable access calls the member mutable access selects: a C++ class's
// non-const `__bool__` (a TPy class's truth dunder is always readonly).
template<typename T>
    requires (!std::is_const_v<T>)
        && requires(T& t) { { t.__bool__() } -> std::convertible_to<bool>; }
bool __bool__(T& x) {
    return x.__bool__();
}

// =============================================
// Customization points: __bool__ / __len__ / truthiness
// =============================================

// `len_dunder`: the entry a runtime consumer of a length (reversed) reaches
// `__len__` through. The class's own member wins -- a user record's, or an
// override on a class deriving a builtin container -- else the free overload
// of the builtin it is or derives from. The free call is unqualified:
// argument-dependent lookup at instantiation also sees overloads declared
// after this header (`ordered_set`'s in set_ops.hpp), through a derived
// class's base.
namespace dunder_detail {
template<typename T>
concept free_len = requires(const T& t) { { __len__(t) } -> std::convertible_to<int32_t>; };

struct len_fn {
    template<typename T>
        requires member_len<T> || free_len<T>
    int32_t operator()(const T& x) const {
        // The member-forwarding overload validates the result (>= 0, BigInt
        // narrowed) for every consumer.
        if constexpr (member_len<T>) return ::tpy::__len__(x);
        else return __len__(x);
    }
};
} // namespace dunder_detail

inline constexpr dunder_detail::len_fn len_dunder{};

// =============================================
// tpy::__str__
// =============================================

namespace detail {
// What a pointer's pointee can do: render as str, as repr, hash. Defined in
// tpy.hpp after every overload, so a pointer overload is viable exactly when
// the call it forwards to the pointee is, and an `Any` holding a pointer to a
// type with no text falls back as that type itself does.
template<typename P> struct pointee_caps;
}  // namespace detail

// None or the payload's text. Declared here, defined in tpy.hpp after every
// container overload, so a payload of any kind (a list, a union) is reached
// from the templates below that call through them.
template<typename T> std::string __str__(const std::optional<T>& x);
// Taken as `const P&`, not `T*`: a `T*` template ties with the literal-array
// overload below for a `const char[N]` argument (both exact matches, neither
// more specialized), while `const P&` never deduces an array as a pointer.
template<typename P>
    requires object_pointer<P> && detail::pointee_caps<P>::str
std::string __str__(const P& p);
// A pointer to a type with no text has none: without this it would convert to
// bool and print `True`.
template<typename P>
    requires object_pointer<P> && (!detail::pointee_caps<P>::str)
std::string __str__(const P& p) = delete;
template<typename... Ts> std::string __str__(const std::variant<Ts...>& v);

// Builtin type overloads (needed for generic T contexts)
inline std::string __str__(bool x) { return x ? "True" : "False"; }
inline std::string __str__(std::nullptr_t) { return "None"; }
inline std::string __str__(std::monostate) { return "None"; }
inline std::string __str__(char x) { return std::string(1, x); }
inline std::string __str__(int8_t x) { return std::to_string(x); }
inline std::string __str__(int16_t x) { return std::to_string(x); }
inline std::string __str__(int32_t x) { return std::to_string(x); }
inline std::string __str__(int64_t x) { return std::to_string(x); }
inline std::string __str__(uint8_t x) { return std::to_string(x); }
inline std::string __str__(uint16_t x) { return std::to_string(x); }
inline std::string __str__(uint32_t x) { return std::to_string(x); }
inline std::string __str__(uint64_t x) { return std::to_string(x); }
inline std::string __str__(double x) { return format_float(x); }
inline std::string __str__(float x) { return format_float(static_cast<double>(x)); }
inline std::string __str__(const std::string& x) { return x; }
// A temporary's buffer moves into the result instead of being copied.
inline std::string __str__(std::string&& x) { return std::move(x); }
// A `String` is an exact match for the formattable fallback below, which would
// out-rank `const std::string&`'s derived-to-base conversion. Same trap as
// `__repr__`; the answer is the same either way today, and this keeps it so.
inline std::string __str__(const String& x) { return x; }
inline std::string __str__(String&& x) { return std::move(x); }
inline std::string __str__(std::string_view x) { return std::string(x); }
// A string literal. The only C-string text overload: every `char*` is a
// pointer to one char and renders through the pointer overload above.
template<std::size_t N>
inline std::string __str__(const char (&x)[N]) { return std::string(literal_view(x)); }
inline std::string __str__(const BigInt& x) { return x.to_string(); }
// A `list[bool]` element is a bit proxy, not a `bool`: the fallbacks below
// would print it as `1`. They exclude it, so this is its only candidate.
template<vector_bool_proxy R>
inline std::string __str__(const R& x) { return static_cast<bool>(x) ? "True" : "False"; }

namespace dunder_detail {
template<typename T>
concept member_str = requires(const T& t) { t.__str__(); };
template<typename T>
concept member_repr = requires(const T& t) { t.__repr__(); };
// A class deriving `str`, `String` or `StrView`: `str.__str__` is the text
// itself, so the class's own `__repr__` is not what `str()` of it reads.
template<typename T>
concept derived_text = (std::derived_from<T, std::string> || std::derived_from<T, std::string_view>)
    && (!std::same_as<T, std::string>) && (!std::same_as<T, String>)
    && (!std::same_as<T, std::string_view>);
// A `__str__` / `__repr__` result is a str, but its C++ form need not be a
// string: a `char` (a one-character str) or an `Any` holding one is rendered
// through its own text.
template<typename R>
auto as_text(R&& r) {
    if constexpr (std::convertible_to<R, std::string_view>) return std::forward<R>(r);
    else return std::string(__str__(r));
}
template<typename T>
concept derived_bigint = std::derived_from<T, BigInt> && (!std::same_as<T, BigInt>);
} // namespace dunder_detail

// Default template: user types that define __str__() method
template<typename T>
    requires dunder_detail::member_str<T>
auto __str__(const T& x) {
    return dunder_detail::as_text(x.__str__());
}

// A class deriving a builtin inherits its text unless it defines its own
// `__str__`, read through the base so the class's generated `operator<<`
// (its default object form) is not what runs. `int` has no `__str__` of its
// own in Python (`object.__str__` calls `repr`), so an `int` subclass's own
// `__repr__` is its text too, through the fallback below.
template<typename T>
    requires dunder_detail::derived_text<T> && (!dunder_detail::member_str<T>)
std::string __str__(const T& x) {
    if constexpr (std::derived_from<T, std::string_view>)
        return std::string(static_cast<const std::string_view&>(x));
    else return static_cast<const std::string&>(x);
}
template<typename T>
    requires dunder_detail::derived_bigint<T> && (!dunder_detail::member_str<T>)
          && (!dunder_detail::member_repr<T>)
std::string __str__(const T& x) { return static_cast<const BigInt&>(x).to_string(); }

// Fallback: types with __repr__ but no __str__ (matches Python behavior)
template<typename T>
    requires (!dunder_detail::member_str<T>) && dunder_detail::member_repr<T>
          && (!dunder_detail::derived_text<T>)
auto __str__(const T& x) {
    return dunder_detail::as_text(x.__repr__());
}

// Fallback for formattable types without __str__/__repr__ (e.g. int, double).
template<typename T>
    requires (!dunder_detail::member_str<T>) && (!dunder_detail::member_repr<T>)
          && (!object_pointer<T>)
          && (!vector_bool_proxy<T>)
          && (!dunder_detail::derived_text<T>) && (!dunder_detail::derived_bigint<T>)
          && std::formattable<T, char>
auto __str__(const T& x) {
    return std::format("{}", x);
}

// Enum str: "TypeName.MEMBER", or the value for an IntEnum.
template<::tpy::detail::util_enum T>
inline std::string __str__(T x) {
    return ::tpy::detail::enum_str_string(x);
}

// Fallback for types with operator<< but no __str__/__repr__/formattable.
// Excludes enums so the enum __str__ above is the only candidate for them.
template<typename T>
    requires (!dunder_detail::member_str<T>) && (!dunder_detail::member_repr<T>)
          && (!std::is_enum_v<T>)
          && (!object_pointer<T>)
          && (!vector_bool_proxy<T>)
          && (!std::formattable<T, char>)
          && (!dunder_detail::derived_text<T>) && (!dunder_detail::derived_bigint<T>)
          && requires(std::ostream& os, const T& t) { os << t; }
std::string __str__(const T& x) {
    std::ostringstream ss;
    ss << x;
    return ss.str();
}

// =============================================
// tpy::__repr__
// =============================================

// Forward decl: repr_of is the user-facing dispatch helper, defined in
// tpy.hpp after every header that contributes __repr__ overloads (notably
// bytes_ops.hpp which adds __repr__ for raw Bytes). Optional/variant repr
// templates above use it for ADL into per-record __repr__ overrides;
// qualified lookup of `::tpy::repr_of` from a template body needs the
// name visible at parse time, so the forward declaration precedes those
// template bodies.
template<typename T> auto repr_of(const T& x);
template<typename P>
    requires object_pointer<P> && detail::pointee_caps<P>::repr
std::string repr_of(const P& p);
// As for __str__: the generic repr_of would reach `__repr__(bool)`.
template<typename P>
    requires object_pointer<P> && (!detail::pointee_caps<P>::repr)
std::string repr_of(const P& p) = delete;
template<typename... Ts> std::string __repr__(const std::variant<Ts...>& v);

// Default template: user types that define __repr__() method
template<typename T>
    requires requires(const T& t) { t.__repr__(); }
auto __repr__(const T& x) {
    return x.__repr__();
}

// User records without __repr__: emit the Python default
// `<ClassName object at 0xADDR>` form. The class name comes from a
// `static constexpr __tpy_class_name__` member emitted by codegen.
template<typename T>
    requires (!requires(const T& t) { t.__repr__(); })
          && requires { T::__tpy_class_name__; }
inline std::string __repr__(const T& x) {
    std::ostringstream ss;
    ::tpy::print_object_default(ss, T::__tpy_class_name__, x);
    return ss.str();
}

// Bool: Python repr uses True/False (not C++ true/false)
inline std::string_view __repr__(bool x) {
    return x ? "True" : "False";
}
// A `list[bool]` element's bit proxy, which the fallbacks below exclude.
template<vector_bool_proxy R>
inline std::string_view __repr__(const R& x) {
    return static_cast<bool>(x) ? "True" : "False";
}

// None: repr matches str ("None")
inline std::string_view __repr__(std::nullptr_t) {
    return "None";
}

// std::monostate is the TPy unit type at value-bearing positions
// (Future[None], list[None], ...). Mirror the nullptr_t overload so
// any_repr_capable<monostate> matches and Any cells holding None
// route to "None" rather than the typeid fallback.
inline std::string_view __repr__(std::monostate) {
    return "None";
}

// Strings: Python repr quotes and escapes control chars / quote / backslash.
// The literal-array overload steals string-literal calls before the templated
// formattable fallback (which would otherwise emit raw bytes via std::format).
inline std::string __repr__(const std::string& x) {
    return repr_quote_string(x);
}
inline std::string __repr__(std::string_view x) {
    return repr_quote_string(x);
}
template<std::size_t N>
inline std::string __repr__(const char (&x)[N]) {
    return repr_quote_string(literal_view(x));
}
// A `String` is an exact match for the formattable fallback below, which would
// out-rank `const std::string&`'s derived-to-base conversion and print the
// characters raw instead of quoting them.
inline std::string __repr__(const String& x) {
    return repr_quote_string(x);
}
// Python has no char type: a char is a one-character str, so it reprs quoted.
inline std::string __repr__(char x) {
    return repr_quote_string(std::string_view(&x, 1));
}

// Optional: None or repr(value).
template<typename T>
std::string __repr__(const std::optional<T>& x) {
    if (!x.has_value()) return "None";
    if constexpr (std::same_as<T, std::string> || std::same_as<T, String>
                  || std::same_as<T, std::string_view>) {
        return repr_quote_string(*x);
    } else if constexpr (std::same_as<T, bool>) {
        return *x ? "True" : "False";
    } else if constexpr (std::floating_point<T>) {
        return format_float(static_cast<double>(*x));
    } else {
        // repr_of (not direct ::tpy::__repr__) so ADL into T's namespace
        // can reach per-record overrides; a qualified call from a runtime
        // template body would freeze the candidate set at definition.
        return std::string(::tpy::repr_of(*x));
    }
}

// Python-faithful repr for floating point: always shows trailing .0
inline std::string __repr__(double x) { return format_float(x); }
inline std::string __repr__(float x) { return format_float(static_cast<double>(x)); }

// Fallback for formattable types without __repr__ (e.g. int).
template<typename T>
    requires (!requires(const T& t) { t.__repr__(); })
          && (!std::same_as<T, std::string>)
          && (!std::same_as<T, String>)
          && (!std::same_as<T, std::string_view>)
          && (!std::floating_point<T>)
          && (!object_pointer<T>)
          && (!vector_bool_proxy<T>)
          && std::formattable<T, char>
auto __repr__(const T& x) {
    return std::format("{}", x);
}

// Enum repr: any enum type with an EnumUtil specialization renders as
// "<TypeName.MEMBER: value>". The operator<<-fallback below explicitly
// excludes enums via `!std::is_enum_v<T>`, so this template is the only
// candidate for enum types (partitioning, not partial ordering -- the
// constraint sets are disjoint, not subsumption-related). The generated
// operator<< writes the str() text, which is not the repr.
template<::tpy::detail::util_enum T>
inline std::string __repr__(T x) {
    return ::tpy::detail::enum_repr_string(x);
}

// Fallback for types with operator<< but no __repr__/formattable.
// Excludes TPy records (`__tpy_class_name__`-tagged) so the default-repr
// template above wins unambiguously -- otherwise both templates match
// for records without __repr__. Also excludes enums so the
// EnumUtil-driven template above wins for enum types (constraint sets
// don't subsume, so we disambiguate by partitioning).
template<typename T>
    requires (!requires(const T& t) { t.__repr__(); })
          && (!requires { T::__tpy_class_name__; })
          && (!std::is_enum_v<T>)
          && (!object_pointer<T>)
          && (!vector_bool_proxy<T>)
          && (!std::formattable<T, char>)
          && requires(std::ostream& os, const T& t) { os << t; }
std::string __repr__(const T& x) {
    std::ostringstream ss;
    ss << x;
    return ss.str();
}


// =============================================
// tpy::__hash__
// =============================================

// Integral types (int8_t through uint64_t, bool, char) hash by VALUE, not
// by width: an int64-range value as std::hash<int64_t>, a uint64 above
// INT64_MAX as the BigInt it widens to -- BigInt::hash() takes the same
// two paths -- so every spelling of one number in the tower hashes alike,
// which is what a dict keyed on a value union or an Any needs from the
// equality leaf's `1 == 1.0 == True`.
template<typename T>
    requires std::integral<T>
uint64_t __hash__(T x) {
    if constexpr (std::is_signed_v<T> || sizeof(T) < sizeof(int64_t)) {
        return static_cast<uint64_t>(std::hash<int64_t>{}(static_cast<int64_t>(x)));
    } else {
        if (x <= static_cast<T>(INT64_MAX)) {
            return static_cast<uint64_t>(std::hash<int64_t>{}(static_cast<int64_t>(x)));
        }
        return BigInt(static_cast<uint64_t>(x)).hash();
    }
}

// Floating-point. A finite integral-valued float hashes as the int it
// equals: Python's `hash(1.0) == hash(1) == hash(True)`, the contract the
// equality leaf already commits to.
inline uint64_t __hash__(double x) {
    if (std::isfinite(x) && x == std::trunc(x)) {
        return BigInt::from_float(x).hash();
    }
    return static_cast<uint64_t>(std::hash<double>{}(x));
}

// std::monostate is the TPy unit type at value-bearing positions; map
// to Python's hash(None) (== 0 on most CPython builds, but the only
// requirement is stability + matching None==None equality).
inline uint64_t __hash__(std::monostate) {
    return 0;
}

// Strings
inline uint64_t __hash__(const std::string& x) {
    return static_cast<uint64_t>(std::hash<std::string>{}(x));
}
inline uint64_t __hash__(std::string_view x) {
    return static_cast<uint64_t>(std::hash<std::string_view>{}(x));
}
template<std::size_t N>
inline uint64_t __hash__(const char (&x)[N]) {
    return static_cast<uint64_t>(std::hash<std::string_view>{}(literal_view(x)));
}

// The bytes family hashes as one (buffer_types.hpp), so `hash(b)` on a view
// agrees with the table that stores the owner.
inline uint64_t __hash__(const Bytes& x) {
    return static_cast<uint64_t>(std::hash<Bytes>{}(x));
}
inline uint64_t __hash__(BytesView x) {
    return static_cast<uint64_t>(std::hash<BytesView>{}(x));
}

// Enum types
template<typename T>
    requires std::is_enum_v<T>
uint64_t __hash__(T x) {
    return static_cast<uint64_t>(std::hash<std::underlying_type_t<T>>{}(
        static_cast<std::underlying_type_t<T>>(x)));
}

// Default: user types with __hash__() method
template<typename T>
    requires requires(const T& t) { { t.__hash__() } -> std::convertible_to<uint64_t>; }
uint64_t __hash__(const T& x) {
    return static_cast<uint64_t>(x.__hash__());
}

// User types with __hash__() returning BigInt
template<typename T>
    requires (requires(const T& t) { { t.__hash__() } -> std::same_as<BigInt>; }
              && !requires(const T& t) { { t.__hash__() } -> std::convertible_to<uint64_t>; })
uint64_t __hash__(const T& x) {
    return x.__hash__().hash();
}

// A `T*` value is a tuple / Optional borrow slot, not a raw address: hash the
// referent (a null pointer-repr Optional slot hashes as None), a `char*`
// included. Taken as `const P&` so a literal array never deduces as a
// pointer. Only a hashable pointee makes the pointer hashable
// (`pointee_caps`), so an `Any` holding a pointer to a list stays unhashable
// instead of failing to build. Declared here, defined in tpy.hpp next to
// `pointee_caps`, as `__str__` / `repr_of` are, so the trait and the call
// see one overload set.
template<typename P>
    requires object_pointer<P> && detail::pointee_caps<P>::hash
uint64_t __hash__(const P& x);

// =============================================
// tpy::hash_combine -- Boost-style hash combining for dataclass __hash__
// =============================================

inline uint64_t hash_combine(uint64_t seed) {
    return seed;
}

template<typename T, typename... Rest>
uint64_t hash_combine(uint64_t seed, const T& val, const Rest&... rest) {
    seed ^= __hash__(val) + 0x9e3779b97f4a7c15ULL + (seed << 6) + (seed >> 2);
    return hash_combine(seed, rest...);
}

// Tuple types
template<typename... Ts>
uint64_t __hash__(const std::tuple<Ts...>& t) {
    return std::apply([](const auto&... elems) {
        return hash_combine(0, elems...);
    }, t);
}

// =============================================
// native_iterator: wraps C++ begin/end into __next__() / __iter__()
// Inherits begin()/end() from next_iter_mixin so the result of
// tpy::__iter__() can also be used in C++ range-for loops.
//
// __next__() returns val_or_ref<deref_type> to preserve reference
// semantics: value types are copied, non-value types are returned
// as pointers (transparent via .get()). This allows protocol-typed
// iteration (Iterable[T], Iterator[T]) to mutate container elements.
// =============================================

template<typename Iter, typename T>
struct native_iterator
    : next_iter_mixin<native_iterator<Iter, T>, val_or_ref<std::remove_reference_t<decltype(*std::declval<Iter&>())>>> {
    using deref_type = std::remove_reference_t<decltype(*std::declval<Iter&>())>;
    using next_type = val_or_ref<deref_type>;

    Iter current_;
    Iter end_;

    native_iterator(Iter begin, Iter end) : current_(begin), end_(end) {}

    std::expected<next_type, StopIteration> __next__() {
        if (current_ == end_) return tpy::make_unexpected(StopIteration{});
        return next_type(*current_++);
    }

    native_iterator& __iter__() { return *this; }

    // Opaque repr, matching CPython's behavior for iterator objects.
    friend std::ostream& operator<<(std::ostream& os, const native_iterator&) {
        return os << "<iterator>";
    }
};

// =============================================
// tpy::__iter__
// =============================================

// A TEMPORARY container (`iter([P(1)])`): the iterator owns it, as a Python
// iterator keeps its list alive, and hands out its own elements mutably.
// Steps index the owned storage, so the iterator stays valid when it moves
// (into a frame field, out of a factory).
template<typename C>
struct owning_native_iterator
    : next_iter_mixin<owning_native_iterator<C>,
                      val_or_ref<typename C::value_type>> {
    using next_type = val_or_ref<typename C::value_type>;

    C items_;
    std::size_t pos_ = 0;

    explicit owning_native_iterator(C&& items) : items_(std::move(items)) {}
    // Move-only like the other owning iterators: a copy would duplicate the
    // whole container behind the caller's back.
    owning_native_iterator(const owning_native_iterator&) = delete;
    owning_native_iterator& operator=(const owning_native_iterator&) = delete;
    owning_native_iterator(owning_native_iterator&&) = default;
    owning_native_iterator& operator=(owning_native_iterator&&) = default;

    std::expected<next_type, StopIteration> __next__() {
        if (pos_ == items_.size()) return tpy::make_unexpected(StopIteration{});
        return next_type(items_[pos_++]);
    }

    owning_native_iterator& __iter__() { return *this; }

    friend std::ostream& operator<<(std::ostream& os, const owning_native_iterator&) {
        return os << "<iterator>";
    }
};

namespace detail {
// An iterator that holds its sequence by value and indexes it
// (`iter(mk())`, `reversed(mk())` over a list or an array): nothing but the
// iterator reaches the elements, so they are its own.
template<typename X> struct holds_sequence_by_value : std::false_type {};
template<typename C>
struct holds_sequence_by_value<owning_native_iterator<C>> : std::true_type {};
} // namespace detail

template<typename T>
auto __iter__(std::vector<T>&& x) {
    return owning_native_iterator<std::vector<T>>(std::move(x));
}

template<typename T, std::size_t N>
auto __iter__(std::array<T, N>&& x) {
    return owning_native_iterator<std::array<T, N>>(std::move(x));
}

// Overload: std::vector (mutable -- preserves element references)
template<typename T>
auto __iter__(std::vector<T>& x) {
    return native_iterator<typename std::vector<T>::iterator, T>{x.begin(), x.end()};
}

// Overload: std::vector (const)
template<typename T>
auto __iter__(const std::vector<T>& x) {
    return native_iterator<typename std::vector<T>::const_iterator, T>{x.begin(), x.end()};
}

// Overload: std::array (mutable)
template<typename T, std::size_t N>
auto __iter__(std::array<T, N>& x) {
    return native_iterator<typename std::array<T, N>::iterator, T>{x.begin(), x.end()};
}

// Overload: std::array (const)
template<typename T, std::size_t N>
auto __iter__(const std::array<T, N>& x) {
    return native_iterator<typename std::array<T, N>::const_iterator, T>{x.begin(), x.end()};
}

// Overload: std::span (const)
template<typename T>
auto __iter__(std::span<const T> x) {
    return native_iterator<typename std::span<const T>::iterator, T>{x.begin(), x.end()};
}

// Overload: std::span (mutable)
template<typename T>
auto __iter__(std::span<T> x) {
    return native_iterator<typename std::span<T>::iterator, T>{x.begin(), x.end()};
}

// Overload: std::string
inline auto __iter__(const std::string& x) {
    return native_iterator<std::string::const_iterator, char>{x.begin(), x.end()};
}

// Overload: std::string_view
inline auto __iter__(std::string_view x) {
    return native_iterator<std::string_view::const_iterator, char>{x.begin(), x.end()};
}

// Overload: const char*, kept only for the str literal a structural protocol
// parameter still holds as an `auto` temp (`auto __tmp = "hello";`); every
// other C-string overload takes a literal array. TODO.md "drop
// `__iter__(const char*)`".
inline auto __iter__(const char* x) {
    return __iter__(std::string_view(x));
}

namespace detail {
// A class derived from std::vector / std::array (a `class L(list[T])`) binds the
// overloads above only through a derived-to-base conversion, so the generic
// overload's exact `const T&` match would otherwise win: const elements, and
// an rvalue would be iterated after it dies.
template<typename T>
concept vector_or_array_based =
    requires(T& t) { []<typename U>(std::vector<U>&) {}(t); }
    || requires(T& t) { []<typename U, std::size_t N>(std::array<U, N>&) {}(t); };
} // namespace detail

// Generic overload: any C++ range type not covered above (e.g., tpy::Range<T>)
// Constrained to types without __iter__() to avoid ambiguity with user types.
template<typename T>
    requires std::ranges::input_range<const T>
          && (!requires(const T& t) { t.__iter__(); })
          && (!detail::vector_or_array_based<T>)
auto __iter__(const T& x) {
    using ElemT = std::remove_cvref_t<decltype(*x.begin())>;
    return native_iterator<decltype(x.begin()), ElemT>{x.begin(), x.end()};
}

// Default template: user types that define __iter__() method
// decltype(auto) preserves reference returns (e.g. OwnIterSet& __iter__())
// to avoid copying move-only iterator types.
template<typename T>
    requires requires(T& t) { t.__iter__(); }
decltype(auto) __iter__(T& x) {
    return x.__iter__();
}

// Const overload for user types
template<typename T>
    requires requires(const T& t) { t.__iter__(); }
decltype(auto) __iter__(const T& x) {
    return x.__iter__();
}

// The `__iter__` customization point, beside `len_dunder`: a
// member `__iter__` wins by overload ranking (an exact match over the
// container overloads' derived-to-base conversion, and the generic range
// overload excludes it), and the unqualified call lets argument-dependent
// lookup see free overloads declared after this header.
namespace dunder_detail {
struct iter_fn {
    template<typename X>
        requires requires(X&& x) { __iter__(std::forward<X>(x)); }
    decltype(auto) operator()(X&& x) const {
        return __iter__(std::forward<X>(x));
    }
};
} // namespace dunder_detail

inline constexpr dunder_detail::iter_fn iter_dunder{};

// The iterator of a traversal of an owning element parameter (own_iter.hpp):
// `A` is the parameter's declared type, `src` the parameter. A container the
// caller handed over is moved into its own consuming iterator; anything else
// iterates as it lends. Constrained so a concept asking it of a type with no
// iteration answers false rather than failing to instantiate.
template<typename A, typename S>
    requires (hands_over_v<A, S> || requires(S& s) { ::tpy::iter_dunder(s); })
decltype(auto) handover_iter(S& src) {
    if constexpr (hands_over_v<A, S>) return ::tpy::own_iter(std::move(src));
    else return ::tpy::iter_dunder(src);
}

// The iterator type a resumable for-loop frame's iterator slot holds,
// through `iter_dunder`; the frame names it once and spells the step result
// and element off it.
// The iterator slot is a decayed VALUE: a stored iterator an `__iter__()`
// hands back by reference is copied into the frame
// (BUGS.md#frame-stored-iter-copied).
template<typename S>
using iter_type_t = std::decay_t<decltype(::tpy::iter_dunder(std::declval<S&>()))>;
template<typename C>
using begin_iter_t = decltype(std::declval<C&>().begin());
template<typename S>
using aiter_type_t = std::decay_t<decltype(std::declval<S&>().__aiter__())>;

namespace detail {
// The member type a combinator keeps an __iter__() result as: a non-const
// reference stays a reference (the iterator is advanced in place), anything
// else is a value -- a prvalue built in place, a const reference copied,
// since nothing can advance an iterator through one.
template<typename R>
using iter_member_t = std::conditional_t<
    std::is_lvalue_reference_v<R> && !std::is_const_v<std::remove_reference_t<R>>,
    R, std::decay_t<R>>;

// A type that steps with __next__() and has no __iter__() is its own iterator.
template<typename X>
concept bare_next_iterator =
    requires(X& x) { x.__next__(); } && !requires(X& x) { ::tpy::iter_dunder(x); };
} // namespace detail

template<typename X>
decltype(auto) iter_of(X& x) {
    if constexpr (detail::bare_next_iterator<X>) return (x);
    else return ::tpy::iter_dunder(x);
}

// An lvalue only: the protocol face holds an iterator that may point into
// `x`, so `x` must outlive the loop, which a temporary argument would not.
template<typename X>
decltype(auto) iter_range(X& x) {
    if constexpr (detail::range_for_iterable<X>) {
        return (x);
    } else {
        return detail::iter_protocol_range<decltype(::tpy::iter_of(x))>{
            ::tpy::iter_of(x)};
    }
}

// A resumable frame spells everything about a `for` loop off ONE type: the
// source expression's own, `decltype((E))`. An existing object keeps its
// reference (and so its const: `begin_iter_t<const C&>` is a const_iterator),
// while `for_source_t` is what the frame OWNS of a fresh one -- the value
// with its reference and const stripped, so a moved-in local and a prvalue
// call land in the same owning slot.
namespace detail {
    template<typename X>
    struct for_source {
        // The verdict that a source is fresh is the compiler's; an lvalue
        // reaching this strip would be copied into the frame silently.
        static_assert(!std::is_lvalue_reference_v<X>,
                      "a frame owns only a fresh for-loop source");
        using type = std::remove_cvref_t<X>;
    };
}
template<typename X>
using for_source_t = typename detail::for_source<X>::type;
// The pointee of a pointer-form loop var over a begin()/end() source: `*it`
// with its reference stripped, const included.
template<typename C>
using begin_elem_t = std::remove_reference_t<decltype(*std::declval<begin_iter_t<C>&>())>;

// One loop variable bound by several loops has one field, whose pointee is
// const as soon as any of those loops lends const elements -- the write the
// other loop makes through it is then the C++ error it should be, rather
// than a const_iterator address stored in a mutable pointer.
namespace detail {
    template<typename T, typename... Ts>
    struct const_join {
        static_assert((std::is_same_v<std::remove_const_t<T>,
                                      std::remove_const_t<Ts>> && ...),
                      "a loop variable's loops must agree on its element type");
        using type = std::conditional_t<
            (std::is_const_v<T> || ... || std::is_const_v<Ts>),
            const std::remove_const_t<T>, std::remove_const_t<T>>;
    };
}
template<typename... Ts>
using const_join_t = typename detail::const_join<Ts...>::type;

// A self-iterator -- one whose __iter__() returns *this (S&) -- is its own
// iterator: a holder keeps NO iterator state for it and calls the source's
// __next__() directly, so moving the holder cannot dangle a stored
// self-pointer. Exactly `S&`: a `Base&` may be *this of a class that inherits
// its __iter__, or a base-typed MEMBER the class delegates to, and the type
// cannot tell them apart -- so it is not self, and neither is a reference to
// a member iterator (its __iter__ is not idempotent) or a fresh instance
// returned by value.
// A type with no lvalue iteration (a record whose only `__iter__` consumes it)
// is no self-iterator.
template<typename S>
inline constexpr bool is_self_iterator_v = requires(S& s) {
    { ::tpy::iter_dunder(s) } -> std::same_as<S&>;
};

// Storage form for a resumable frame's for-loop VARIABLE. A non-value element
// the source merely lends must alias it (`T&` -> frame_slot stores `T*`), so
// mutation through the loop var reaches the source as CPython requires; a fresh
// value must be owned or the field dangles once the step that produced it ends.
// Which one applies is frequently not knowable where TPy declares the field --
// a protocol-typed or generic source can be instantiated either way -- so the
// two traits below decide it here, from the source's own iteration protocol.
//
// The rules differ per protocol because what proves "borrow" differs, and each
// is unambiguous only within its own protocol:
//   *it       -- an lvalue reference IS an element of the container. Trustworthy.
//   __next__  -- a `val_or_ref` result is the borrow marker. A bare `T&` proves
//                nothing: unwrap_ref yields `T&` for a fresh value too, since
//                that value lives in the caller's result slot.
namespace detail {
    template<typename E>
    struct elem_form {
        using bare = std::remove_reference_t<E>;
        // Only an lvalue reference to a non-value type is worth aliasing;
        // const-ness is preserved so a readonly element binds as `const T*`.
        // A pointer (`Ptr[X]`) is a value, as in `val_or_ref`.
        static constexpr bool alias =
            std::is_lvalue_reference_v<E>
            && !val_or_ref<std::remove_cv_t<bare>>::is_val;
        using type = std::conditional_t<alias, bare&, std::remove_cv_t<bare>>;
    };

    template<typename R>
    struct next_elem_form {
        // Not a val_or_ref: a fresh value, so own it.
        using type = std::remove_cvref_t<R>;
    };
    template<typename R>
        requires requires { typename std::remove_cvref_t<R>::is_val_or_ref_tag; }
    struct next_elem_form<R> {
        using type = typename elem_form<decltype(
            std::declval<const std::remove_cvref_t<R>&>().get())>::type;
    };
}

// begin()/end() sources (containers): the element form of `*it`.
template<typename It>
using for_elem_deref_t =
    typename detail::elem_form<decltype(*std::declval<It&>())>::type;

// __iter__()/__next__() sources (protocol params, user iterables, generators):
// the element form of the step result's payload.
template<typename It>
using next_elem_t =
    typename detail::next_elem_form<typename iter_next_t<It>::value_type>::type;

// `with CM() as t` targets: the element form of `__enter__()`'s result. A
// manager that lends (`return self`) yields `T&`, so the frame slot aliases it
// and a mutation through the target reaches the object __exit__ runs against; a
// manager that builds a fresh value yields `T`, so the slot owns. Same
// undecidable-in-the-compiler question as a for-loop element, so it takes the
// same answer: spell the field from the source and let C++ pick at
// instantiation.
template<typename CM>
using with_enter_t =
    typename detail::elem_form<decltype(std::declval<CM&>().__enter__())>::type;

} // namespace tpy


