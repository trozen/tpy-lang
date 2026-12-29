/**
 * TurboPython Runtime - Bytes Operations
 *
 * Python-style bytes operations: printing (b'...'), encode/decode,
 * search, and manipulation helpers.
 */

#pragma once

#include <algorithm>
#include <concepts>
#include <cstdint>
#include <cstring>
#include <functional>
#include <iostream>
#include <ranges>
#include <span>
#include <sstream>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

#include "bigint.hpp"
#include "buffer_types.hpp"
#include "core.hpp"
#include "container_ops.hpp"
#include "ranges.hpp"

namespace tpy {

// `Bytes` and `ByteArray` are the two owning byte-buffer classes and
// `BytesView` the family's view (all three declared in buffer_types.hpp); the
// helpers below work in `BytesView` and return `Bytes`, the `bytes` storage
// form. A `bytearray`-returning method respells the result
// (`::tpy::ByteArray(...)`, a move) unless the helper is bytearray-only.

// -- Static bytes literal ---------------------------------------------------

inline BytesView bytes_literal(const char* data, size_t n) {
    return {reinterpret_cast<const uint8_t*>(data), n};
}

// -- Printing: b'hello\x00' ------------------------------------------------

namespace detail {

inline void write_byte_repr(std::ostream& os, uint8_t b, char quote,
                            bool escape_single) {
    if (b == '\\') {
        os << "\\\\";
    } else if (b == static_cast<uint8_t>(quote) || (escape_single && b == '\'')) {
        os << '\\' << static_cast<char>(b);
    } else if (b == '\t') {
        os << "\\t";
    } else if (b == '\n') {
        os << "\\n";
    } else if (b == '\r') {
        os << "\\r";
    } else if (b >= 0x20 && b < 0x7f) {
        os << static_cast<char>(b);
    } else {
        os << "\\x";
        os << "0123456789abcdef"[b >> 4];
        os << "0123456789abcdef"[b & 0x0f];
    }
}

}  // namespace detail

// The printers take the bare vector too: a `list[uint8]` never prints as
// bytes, but the buffer-family helpers below hand them a plain vector, so
// the span is spelled rather than converted (`BytesView` refuses a bare
// vector by design).
struct BytesPrinter {
    BytesView value;
    explicit BytesPrinter(BytesView v) : value(v) {}
    explicit BytesPrinter(const std::vector<uint8_t>& v)
        : value(std::span<const uint8_t>(v)) {}
};

struct ByteArrayPrinter {
    BytesView value;
    explicit ByteArrayPrinter(BytesView v) : value(v) {}
    explicit ByteArrayPrinter(const std::vector<uint8_t>& v)
        : value(std::span<const uint8_t>(v)) {}
};

namespace detail {
// CPython's quote choice: single quotes unless the data holds a single quote
// and no double quote. bytearray picks the same quote but always escapes a
// single quote (`bytearray(b"it\'s")`), since CPython builds its repr from a
// separate routine that never relaxes that escape.
inline void write_bytes_repr(std::ostream& os, BytesView data,
                             bool escape_single = false) {
    bool has_single = false;
    bool has_double = false;
    for (uint8_t b : data) {
        has_single = has_single || b == '\'';
        has_double = has_double || b == '"';
    }
    const char quote = (has_single && !has_double) ? '"' : '\'';
    os << 'b' << quote;
    for (uint8_t b : data) {
        write_byte_repr(os, b, quote, escape_single);
    }
    os << quote;
}
}  // namespace detail

inline std::ostream& operator<<(std::ostream& os, const BytesPrinter& bp) {
    detail::write_bytes_repr(os, bp.value);
    return os;
}

inline std::ostream& operator<<(std::ostream& os, const ByteArrayPrinter& bp) {
    os << "bytearray(";
    detail::write_bytes_repr(os, bp.value, /*escape_single=*/true);
    os << ')';
    return os;
}

// A bytes / bytes view / bytearray value writes its own text, as the concrete print does,
// so an open `T` or a protocol parameter holding one does not print it as a
// list. Exact types only: a `list[uint8]` vector and a subclass record keep
// their own text.
template <typename B>
    requires (std::same_as<B, Bytes> || std::same_as<B, BytesView>)
std::ostream& operator<<(std::ostream& os, const B& b) {
    return os << BytesPrinter(BytesView{b});
}

template <typename B>
    requires std::same_as<B, ByteArray>
std::ostream& operator<<(std::ostream& os, const B& b) {
    return os << ByteArrayPrinter(BytesView{b});
}

// A bytearray subclass's repr names the subclass: `Sub(b'xy')`.
inline std::ostream& print_as_base(std::ostream& os, std::string_view class_name,
                                   const ByteArray& base) {
    os << class_name << '(';
    detail::write_bytes_repr(os, BytesView(std::span<const uint8_t>(base)),
                             /*escape_single=*/true);
    return os << ')';
}

// __str__ / __repr__ overloads for raw Bytes / BytesView. Needed for
// generic dispatch (e.g. tpy::Any storing bytes), where the BytesPrinter
// wrapper isn't available at the call site.
inline std::string __str__(BytesView b) {
    std::ostringstream ss;
    ss << BytesPrinter{b};
    return ss.str();
}

inline std::string __str__(const Bytes& b) { return __str__(BytesView{b}); }
inline std::string __repr__(BytesView b) { return __str__(b); }
inline std::string __repr__(const Bytes& b) { return __str__(BytesView{b}); }

// A bytearray reprs as `bytearray(b'..')`. Its own type is what decides that,
// so no print-form tag has to be carried from the front end.
inline std::string __str__(const ByteArray& b) {
    std::ostringstream ss;
    ss << ByteArrayPrinter{BytesView{b}};
    return ss.str();
}
inline std::string __repr__(const ByteArray& b) { return __str__(b); }

// -- Construction -----------------------------------------------------------

inline Bytes bytes_from_size(int32_t n) {
    if (n < 0) raise_value_error("negative count");
    return Bytes(static_cast<size_t>(n), 0);
}

// Owned bytes from a raw byte buffer of `size` bytes (unsafe_bytes_from_buf).
// Caller ensures [p, p + size) is valid for read.
inline Bytes bytes_from_buf(const uint8_t* p, uint64_t size) {
    return Bytes(p, p + size);
}

// A byte from any integer, raising CPython's ValueError outside
// range(0, 256) -- never a narrowing of the integer type first. bool and the
// character types are not integers here (nor in std::in_range's domain).
template<std_integer T>
TPY_ALWAYS_INLINE uint8_t int_to_byte(T v) {
    if (!std::in_range<uint8_t>(v)) [[unlikely]] raise_value_error("bytes must be in range(0, 256)");
    return static_cast<uint8_t>(v);
}

// Exactly a BigInt: a bool or a character would convert to one implicitly.
template<std::same_as<BigInt> B>
TPY_ALWAYS_INLINE uint8_t int_to_byte(const B& v) {
    int32_t small;
    if (!v.template to_fixed_try<int32_t>(small)) [[unlikely]] raise_value_error("bytes must be in range(0, 256)");
    return int_to_byte(small);
}

// Owned counterpart of bytes_literal: a bytes literal materialized into an
// owning vector (for owned slots -- fields, list elements, returns).
inline Bytes bytes_literal_owned(const char* data, size_t n) {
    return Bytes(bytes_literal(data, n));
}

// bytearray.append of an integer wider than uint8: CPython's ValueError
// outside range(0, 256), never a narrowing of the integer type first.
template<typename Buf, typename T>
inline void bytearray_append(Buf& self, const T& v) {
    self.push_back(int_to_byte(v));
}

// TODO(hot-path): per-element int_to_byte range check; revisit alongside a
// @not_hot_path / unchecked variant. Prefer the uint8 overload when possible.
// The buffer is deduced: the same helper fills a fresh `bytes` (through
// bytes_from_int_iterable) and appends to a live `bytearray`.
template<typename Buf, typename Arg>
void bytes_extend_int_iterable(Buf& self, Arg&& arg) {
    if constexpr (::tpy::native_input_range<std::remove_cvref_t<Arg>>) {
        if constexpr (std::ranges::sized_range<std::remove_cvref_t<Arg>>) {
            self.reserve(self.size() + std::ranges::size(arg));
        }
        for (auto&& v : arg) self.push_back(int_to_byte(v));
    } else {
        auto&& __iter = ::tpy::iter_of(arg);
        for (;;) {
            auto __r = __iter.__next__();
            if (!__r.has_value()) break;
            self.push_back(int_to_byte(unwrap_ref(*__r)));
        }
    }
}

template<typename Arg>
Bytes bytes_from_int_iterable(Arg&& arg) {
    Bytes result;
    bytes_extend_int_iterable(result, std::forward<Arg>(arg));
    return result;
}

inline Bytes bytes_from_str(std::string_view s) {
    return Bytes(s.begin(), s.end());
}

// -- Conversion -------------------------------------------------------------

inline std::string bytes_decode(BytesView b) {
    return std::string(reinterpret_cast<const char*>(b.data()), b.size());
}

inline std::string bytes_hex(BytesView b) {
    std::string result;
    result.reserve(b.size() * 2);
    for (uint8_t byte : b) {
        result += "0123456789abcdef"[byte >> 4];
        result += "0123456789abcdef"[byte & 0x0f];
    }
    return result;
}

// -- Element access ---------------------------------------------------------

TPY_ALWAYS_INLINE uint8_t bytes_getitem(BytesView b, int32_t index) {
    auto i = normalize_index(b, index, "bytes index out of range");
    return b[i];
}

// -- Search -----------------------------------------------------------------

inline int32_t bytes_find(BytesView haystack, BytesView needle) {
    if (needle.empty()) return 0;
    auto it = std::search(haystack.begin(), haystack.end(),
                          needle.begin(), needle.end());
    if (it == haystack.end()) return -1;
    return static_cast<int32_t>(it - haystack.begin());
}

inline int32_t bytes_rfind(BytesView haystack, BytesView needle) {
    if (needle.empty()) return static_cast<int32_t>(haystack.size());
    if (needle.size() > haystack.size()) return -1;
    for (auto i = static_cast<int32_t>(haystack.size() - needle.size()); i >= 0; --i) {
        if (std::equal(needle.begin(), needle.end(), haystack.begin() + i)) {
            return i;
        }
    }
    return -1;
}

inline int32_t bytes_count(BytesView haystack, BytesView needle) {
    if (needle.empty()) return static_cast<int32_t>(haystack.size()) + 1;
    if (needle.size() > haystack.size()) return 0;
    int32_t count = 0;
    size_t pos = 0;
    while (pos + needle.size() <= haystack.size()) {
        auto it = std::search(haystack.begin() + static_cast<std::ptrdiff_t>(pos), haystack.end(),
                              needle.begin(), needle.end());
        if (it == haystack.end()) break;
        ++count;
        pos = static_cast<size_t>(it - haystack.begin()) + needle.size();
    }
    return count;
}

inline bool bytes_startswith(BytesView b, BytesView prefix) {
    if (prefix.size() > b.size()) return false;
    return std::equal(prefix.begin(), prefix.end(), b.begin());
}

inline bool bytes_endswith(BytesView b, BytesView suffix) {
    if (suffix.size() > b.size()) return false;
    return std::equal(suffix.begin(), suffix.end(), b.end() - static_cast<std::ptrdiff_t>(suffix.size()));
}

inline bool bytes_contains(BytesView haystack, uint8_t needle) {
    return std::find(haystack.begin(), haystack.end(), needle) != haystack.end();
}

// Any other integer needle raises outside the byte domain like CPython's
// `2**40 in b"..."` (ValueError, not False -- unlike dict/set membership,
// where an out-of-range key is simply absent).
template<typename T>
    requires (std_integer<T> && !std::same_as<T, uint8_t>) || std::same_as<T, BigInt>
inline bool bytes_contains(BytesView haystack, const T& needle) {
    return bytes_contains(haystack, int_to_byte(needle));
}

// -- Manipulation -----------------------------------------------------------

inline Bytes bytes_replace(BytesView s, BytesView old_sub, BytesView new_sub) {
    if (old_sub.empty()) {
        // Insert new_sub before each byte and at the end
        Bytes result;
        result.reserve(s.size() + (s.size() + 1) * new_sub.size());
        for (uint8_t b : s) {
            result.insert(result.end(), new_sub.begin(), new_sub.end());
            result.push_back(b);
        }
        result.insert(result.end(), new_sub.begin(), new_sub.end());
        return result;
    }
    if (old_sub.size() > s.size()) return Bytes(s.begin(), s.end());
    Bytes result;
    size_t pos = 0;
    while (pos + old_sub.size() <= s.size()) {
        auto it = std::search(s.begin() + static_cast<std::ptrdiff_t>(pos), s.end(), old_sub.begin(), old_sub.end());
        result.insert(result.end(), s.begin() + static_cast<std::ptrdiff_t>(pos), it);
        if (it == s.end()) return result;
        result.insert(result.end(), new_sub.begin(), new_sub.end());
        pos = static_cast<size_t>(it - s.begin()) + old_sub.size();
    }
    result.insert(result.end(), s.begin() + static_cast<std::ptrdiff_t>(pos), s.end());
    return result;
}

inline std::vector<Bytes> bytes_split(BytesView s, BytesView sep) {
    if (sep.empty()) raise_value_error("empty separator");
    std::vector<Bytes> result;
    size_t pos = 0;
    while (pos + sep.size() <= s.size()) {
        auto it = std::search(s.begin() + static_cast<std::ptrdiff_t>(pos), s.end(), sep.begin(), sep.end());
        result.emplace_back(s.begin() + static_cast<std::ptrdiff_t>(pos), it);
        if (it == s.end()) return result;
        pos = static_cast<size_t>(it - s.begin()) + sep.size();
    }
    result.emplace_back(s.begin() + static_cast<std::ptrdiff_t>(pos), s.end());
    return result;
}

template <typename Container>
Bytes bytes_join(BytesView sep, const Container& items) {
    Bytes result;
    bool first = true;
    for (const auto& item : items) {
        if (!first) result.insert(result.end(), sep.begin(), sep.end());
        BytesView view(item);
        result.insert(result.end(), view.begin(), view.end());
        first = false;
    }
    return result;
}

inline bool is_ascii_whitespace(uint8_t b) {
    return b == 0x20 || b == 0x09 || b == 0x0a || b == 0x0d || b == 0x0b || b == 0x0c;
}

// View-returning variants (for BytesView methods)
inline BytesView bytes_strip_view(BytesView b) {
    auto start = b.begin();
    auto end = b.end();
    while (start != end && is_ascii_whitespace(*start)) ++start;
    while (end != start && is_ascii_whitespace(*(end - 1))) --end;
    return BytesView(start, end);
}

inline BytesView bytes_lstrip_view(BytesView b) {
    auto start = b.begin();
    while (start != b.end() && is_ascii_whitespace(*start)) ++start;
    return BytesView(start, b.end());
}

inline BytesView bytes_rstrip_view(BytesView b) {
    auto end = b.end();
    while (end != b.begin() && is_ascii_whitespace(*(end - 1))) --end;
    return BytesView(b.begin(), end);
}

inline BytesView bytes_rstrip_chars_view(BytesView b, BytesView chars) {
    auto end = b.end();
    while (end != b.begin() &&
           std::find(chars.begin(), chars.end(), *(end - 1)) != chars.end())
        --end;
    return BytesView(b.begin(), end);
}

// Copy-returning variants. Only `bytearray`'s strip family copies: `bytes`
// (immutable) returns a view of the receiver instead.
inline ByteArray bytes_strip(BytesView b) {
    auto v = bytes_strip_view(b);
    return ByteArray(v.begin(), v.end());
}

inline ByteArray bytes_lstrip(BytesView b) {
    auto v = bytes_lstrip_view(b);
    return ByteArray(v.begin(), v.end());
}

inline ByteArray bytes_rstrip(BytesView b) {
    auto v = bytes_rstrip_view(b);
    return ByteArray(v.begin(), v.end());
}

inline ByteArray bytes_rstrip_chars(BytesView b, BytesView chars) {
    auto v = bytes_rstrip_chars_view(b, chars);
    return ByteArray(v.begin(), v.end());
}

inline Bytes bytes_upper(BytesView b) {
    Bytes result(b.begin(), b.end());
    for (auto& c : result) {
        if (c >= 'a' && c <= 'z') c -= 32;
    }
    return result;
}

inline bool bytes_contains_sub(BytesView haystack, BytesView needle) {
    // An empty haystack's end is also where an empty needle is found.
    if (needle.empty()) return true;
    return std::search(haystack.begin(), haystack.end(),
                       needle.begin(), needle.end()) != haystack.end();
}

// A typed read from a byte buffer at any offset: through memcpy, since a
// cast pointer read is undefined behavior at an address T's alignment
// does not allow (a bytes literal's data sits at any address).
template <typename T>
inline T read_unaligned(const uint8_t* p) {
    static_assert(std::is_trivially_copyable_v<T>);
    T value;
    std::memcpy(&value, p, sizeof(T));
    return value;
}

inline Bytes bytes_read_sub(BytesView data, int32_t offset, int32_t count) {
    return Bytes(data.begin() + offset, data.begin() + offset + count);
}

// -- Concatenation / repetition ---------------------------------------------

inline Bytes bytes_concat(BytesView a, BytesView b) {
    Bytes result;
    result.reserve(a.size() + b.size());
    result.insert(result.end(), a.begin(), a.end());
    result.insert(result.end(), b.begin(), b.end());
    return result;
}

// The left bytes are made longer in place: a call passes them as a value of its
// own only where nobody needs them any more. Of this very type, as a value of a
// derived one is more than its bytes.
template<std::same_as<Bytes> S>
inline Bytes bytes_concat(S&& a, BytesView b) {
    if (b.empty()) {
        // It may be a place in `a`, which a vector cannot insert, even for nothing.
        return std::move(a);
    }
    if (a.has_part(b)) {
        // A vector cannot insert a part of itself.
        return bytes_concat(BytesView(a), b);
    }
    a.insert(a.end(), b.begin(), b.end());
    return std::move(a);
}

inline Bytes bytes_repeat(BytesView b, int32_t n) {
    if (n <= 0) return {};
    Bytes result;
    if (b.size() == 1) {
        // `bytes([c]) * n`, the fill idiom: one fill, not n inserts.
        result.assign(static_cast<size_t>(n), b[0]);
        return result;
    }
    result.reserve(b.size() * static_cast<size_t>(n));
    for (int32_t i = 0; i < n; ++i) {
        result.insert(result.end(), b.begin(), b.end());
    }
    return result;
}

// -- Slicing ----------------------------------------------------------------

inline BytesView bytes_slice(BytesView b, int32_t start, int32_t stop) {
    auto sz = static_cast<int32_t>(b.size());
    if (start < 0) start = std::max(0, sz + start);
    if (stop < 0) stop = std::max(0, sz + stop);
    start = std::min(start, sz);
    stop = std::min(stop, sz);
    if (start >= stop) return {};
    return b.subspan(static_cast<std::size_t>(start),
                     static_cast<std::size_t>(stop - start));
}

inline Bytes bytes_stepped_slice(BytesView b, int32_t start, int32_t stop, int32_t step) {
    auto len = static_cast<std::ptrdiff_t>(b.size());
    auto [i, j, st] = detail::resolve_stepped_bounds(start, stop, step, len);
    Bytes result;
    if (st > 0) {
        for (auto k = i; k < j; k += st)
            result.push_back(b[static_cast<std::size_t>(k)]);
    } else {
        for (auto k = i; k > j; k += st)
            result.push_back(b[static_cast<std::size_t>(k)]);
    }
    return result;
}

/// BasicSlice/Slice overloads.
inline BytesView bytes_slice(BytesView b, BasicSlice sl) {
    return bytes_slice(b, sl.start.value_or(0), sl.stop.value_or(SLICE_END));
}

inline Bytes bytes_stepped_slice(BytesView b, Slice sl) {
    return bytes_stepped_slice(b, sl.start.value_or(SLICE_NONE),
                               sl.stop.value_or(SLICE_NONE),
                               sl.step.value_or(1));
}

// -- bytearray-returning siblings -------------------------------------------
//
// A `bytearray` method declares a `bytearray` result, and `ByteArray` does not
// convert from the `Bytes` its bytes-family sibling returns (the two types are
// deliberately unrelated -- see buffer_types.hpp). Each of these adopts the
// fresh buffer the sibling built: the explicit base-rvalue constructor moves it,
// so the respelling costs nothing.

inline ByteArray bytearray_from_size(int32_t n) {
    return ByteArray(bytes_from_size(n));
}

template<typename Arg>
ByteArray bytearray_from_int_iterable(Arg&& arg) {
    return ByteArray(bytes_from_int_iterable(std::forward<Arg>(arg)));
}

inline ByteArray bytearray_concat(BytesView a, BytesView b) {
    return ByteArray(bytes_concat(a, b));
}

inline ByteArray bytearray_repeat(BytesView b, int32_t n) {
    return ByteArray(bytes_repeat(b, n));
}

inline ByteArray bytearray_upper(BytesView b) {
    return ByteArray(bytes_upper(b));
}

// -- Mutation helpers (for bytearray) ---------------------------------------

TPY_ALWAYS_INLINE void bytearray_setitem(ByteArray& b, int32_t index, uint8_t value) {
    auto i = normalize_index(b, index, "bytearray index out of range");
    b[i] = value;
}

TPY_ALWAYS_INLINE void bytearray_setitem(ByteArray& b, int32_t index, int32_t value) {
    bytearray_setitem(b, index, int_to_byte(value));
}

/// `b[a:b:c] = values` with CPython's bytearray rules: step 1 resizes like a
/// basic slice, an empty `values` deletes the selected bytes (a list raises
/// there instead), any other size must match the selection.
template<typename Range>
    requires ::tpy::native_input_range<const Range>
void bytearray_set_stepped_slice(ByteArray& b, Slice sl, const Range& values) {
    int32_t start = sl.start.value_or(SLICE_NONE);
    int32_t stop = sl.stop.value_or(SLICE_NONE);
    int32_t step = sl.step.value_or(1);
    if (step == 1) {
        list_set_stepped_slice(b, start, stop, step, values);
        return;
    }
    detail::set_extended_slice(b, start, stop, step, values, true, "bytes");
}

/// `b += other`. `other` may view `b`'s own buffer (`b += b`): inserting a
/// vector's own range is undefined and growing it invalidates the view, so
/// that case copies from the source's offset after the resize. Returns `b`,
/// the object `__iadd__` hands back.
inline ByteArray& bytearray_iadd(ByteArray& b, BytesView other) {
    const size_t old = b.size();
    const size_t n = other.size();
    const std::less<const uint8_t*> before;
    const uint8_t* base = b.data();
    if (n == 0 || before(other.data(), base) || !before(other.data(), base + old)) {
        b.insert(b.end(), other.begin(), other.end());
        return b;
    }
    const size_t offset = static_cast<size_t>(other.data() - base);
    b.resize(old + n);
    std::copy_n(b.data() + offset, n, b.data() + old);
    return b;
}

/// `b *= n` in place: CPython empties `b` for n <= 0, else repeats its bytes
/// (MemoryError when the repeated size is not representable). Returns `b`.
inline ByteArray& bytearray_irepeat(ByteArray& b, int32_t n) {
    if (n <= 0) {
        b.clear();
        return b;
    }
    const size_t len = b.size();
    const size_t count = static_cast<size_t>(n);
    if (len != 0 && count > b.max_size() / len) raise_memory_error("");
    if (len == 1) {
        // assign() may not take a reference into b itself.
        const uint8_t byte = b[0];
        b.assign(count, byte);
        return b;
    }
    b.resize(len * count);
    for (size_t i = 1; i < count; ++i) {
        std::copy_n(b.data(), len, b.data() + len * i);
    }
    return b;
}

inline uint8_t bytearray_pop(ByteArray& b) {
    if (b.empty()) raise_index_error("pop from empty bytearray");
    uint8_t val = b.back();
    b.pop_back();
    return val;
}

inline uint8_t bytearray_pop_at(ByteArray& b, int32_t index) {
    auto i = normalize_index(b, index, "pop index out of range");
    uint8_t val = b[i];
    b.erase(b.begin() + static_cast<std::ptrdiff_t>(i));
    return val;
}

inline void bytearray_insert(ByteArray& b, int32_t index, uint8_t value) {
    auto sz = static_cast<int32_t>(b.size());
    int32_t i = index;
    if (i < 0) i = std::max(0, sz + i);
    if (i > sz) i = sz;
    b.insert(b.begin() + i, value);
}

template<typename T>
    requires (std_integer<T> && !std::same_as<T, uint8_t>) || std::same_as<T, BigInt>
inline void bytearray_insert(ByteArray& b, int32_t index, const T& value) {
    bytearray_insert(b, index, int_to_byte(value));
}

inline void bytearray_remove(ByteArray& b, uint8_t value) {
    auto it = std::find(b.begin(), b.end(), value);
    if (it == b.end()) raise_value_error("value not found in bytearray");
    b.erase(it);
}

template<typename T>
    requires (std_integer<T> && !std::same_as<T, uint8_t>) || std::same_as<T, BigInt>
inline void bytearray_remove(ByteArray& b, const T& value) {
    bytearray_remove(b, int_to_byte(value));
}

}  // namespace tpy
