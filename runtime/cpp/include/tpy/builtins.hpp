/**
 * TurboPython Runtime - Builtin Function Helpers
 *
 * Runtime support for round(), divmod(), ord(), and related builtins.
 * Depends on: core.hpp, fixed_int.hpp, bigint.hpp
 */

#pragma once

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <format>
#include <iostream>
#include <memory>
#include <optional>
#include <ranges>
#include <string>
#include <string_view>
#include <concepts>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

#include "dunder.hpp"
#include "truthy.hpp"
#include "next_iter.hpp"
#include "own_iter.hpp"

namespace tpy {

// -- stdin helper --

// Read a line from stdin (newline stripped). Raises EOFError on EOF,
// like CPython's `input()`. Powers the `input()` builtin. With the signal
// layer armed the read goes through it, so a signal arriving while it waits
// is delivered there: a Ctrl-C raises KeyboardInterrupt and, as in CPython,
// discards the part of the line typed before it; a `signal.signal` handler
// that returns lets the read go on with that part kept.
inline std::string input_line() {
    std::string line;
#ifndef TPY_NO_SIGNALS
    if (const auto* ops = interrupt_detail::ops.load(std::memory_order_acquire)) {
        // std::getline would flush the tied std::cout first; keep doing so,
        // or a prompt printed without input()'s own prompt stays buffered.
        if (std::ostream* tied = std::cin.tie()) {
            tied->flush();
        }
        if (ops->read_line(line) == 0) {
            raise_eof_error("EOF when reading a line");
        }
        return line;
    }
#endif
    if (!std::getline(std::cin, line)) {
        raise_eof_error("EOF when reading a line");
    }
    return line;
}

// input(prompt): CPython writes the prompt to stdout with no trailing
// newline and flushes it, so the prompt is visible before the read blocks.
// A signal already pending is delivered first: CPython raises a Ctrl-C before
// input() runs, so no prompt appears.
inline std::string input_line(std::string_view prompt) {
    check_signals();
    std::cout << prompt << std::flush;
    return input_line();
}

// -- ord/char helpers --

// ord(s: str) -- throws TypeError if len(s) != 1, matching CPython.
inline int32_t ord_str(std::string_view s) {
    if (s.size() != 1) {
        raise_type_error("ord() expected a character, but string of length {} found",
                         s.size());
    }
    return static_cast<int32_t>(static_cast<unsigned char>(s[0]));
}

// chr(i) / char(i): a `char` is one byte of UTF-8 `str` storage, so only
// ASCII is a faithful character; anything else raises instead of truncating.
// constexpr so a constant `char(65)` stays a compile-time constant.
TPY_ALWAYS_INLINE constexpr char chr(int32_t i) {
    if (static_cast<uint32_t>(i) >= 128u) [[unlikely]] {
        raise_value_error("chr() arg not in range(128)");
    }
    return static_cast<char>(i);
}

// char(s: str) -- extract single character, throws TypeError if len(s) != 1.
inline char char_from_str(std::string_view s) {
    if (s.size() != 1) {
        raise_type_error("char() expected a character, but string of length {} found",
                         s.size());
    }
    return s[0];
}

// -- round helpers --

// round[T](float) -> T  (banker's rounding = round half to even, matches Python)
template<typename T>
T round_to(double x) {
    double r = std::nearbyint(x);
    if constexpr (std::is_same_v<T, BigInt>) {
        return BigInt::from_float(r);
    } else {
        return static_cast<T>(r);
    }
}

// round(float, ndigits) -> float
inline double round_float(double x, int32_t ndigits) {
    if (ndigits >= 308) return x;
    if (ndigits <= -308) return 0.0;
    double factor = std::pow(10.0, static_cast<double>(ndigits));
    return std::nearbyint(x * factor) / factor;
}

// round(fixed_int, ndigits) -> fixed_int
template<typename T>
T round_fixed(T x, int32_t ndigits) {
    if (ndigits >= 0) return x;
    int32_t digits = -ndigits;
    T factor = 1;
    for (int32_t i = 0; i < digits; ++i) {
        T next;
        if (__builtin_mul_overflow(factor, static_cast<T>(10), &next)) {
            return 0;
        }
        factor = next;
    }
    T half = factor / 2;
    T rem = x % factor;
    if (rem < 0) rem += factor;
    T base = x - rem;
    // Banker's rounding: round half to even
    if (rem > half) {
        T res;
        if (__builtin_add_overflow(base, factor, &res)) {
            raise_fixedint_overflow("{} overflow in round", fixed_int_name<T>());
        }
        return res;
    } else if (rem == half) {
        T unit = base / factor;
        if (unit % 2 != 0) {
            T res;
            if (__builtin_add_overflow(base, factor, &res)) {
                raise_fixedint_overflow("{} overflow in round", fixed_int_name<T>());
            }
            return res;
        }
        return base;
    }
    return base;
}

// round(BigInt, ndigits) -> BigInt
inline BigInt round_bigint(const BigInt& x, int32_t ndigits) {
    if (ndigits >= 0) return x;
    int32_t digits = -ndigits;
    BigInt factor(1);
    for (int32_t i = 0; i < digits; ++i) {
        factor = factor * BigInt(10);
    }
    BigInt half = factor / BigInt(2);
    // BigInt::operator% uses floor_mod: rem is always in [0, factor)
    BigInt rem = x % factor;
    BigInt base = x - rem;
    if (rem > half) {
        return base + factor;
    } else if (rem == half) {
        BigInt unit = base / factor;
        if (unit % BigInt(2) != BigInt(0)) {
            return base + factor;
        }
        return base;
    }
    return base;
}

// -- divmod helpers --

// divmod(float, float) -> tuple[float, float]  (Python semantics)
inline std::tuple<double, double> divmod_float(double a, double b) {
    if (b == 0.0) raise_zero_division_error("float divmod()");
    // CPython's float divmod: floor(a / b) can round up to the next integer
    // (1.0 / 0.1), so the quotient comes from the exact remainder. The
    // truncated remainder, not ::tpy::fmod: the quotient is computed before
    // the sign shift, which is infinite for an infinite divisor.
    double r = std::fmod(a, b);
    double d = (a - r) / b;
    if (r != 0.0) {
        if ((b < 0.0) != (r < 0.0)) {
            r += b;
            d -= 1.0;
        }
    } else {
        r = std::copysign(0.0, b);
    }
    double q;
    if (d != 0.0) {
        q = std::floor(d);
        if (d - q > 0.5) q += 1.0;
    } else {
        q = std::copysign(0.0, a / b);
    }
    return {q, r};
}

// divmod(fixed_int, fixed_int) -> tuple[T, T]  (Python floor division + mod)
template<fixed_check_type T>
std::tuple<T, T> divmod_fixed(T a, T b) {
    if (b == 0) raise_zero_division_error("integer division or modulo by zero");
    if constexpr (std::is_signed_v<T>) {
        if (a == std::numeric_limits<T>::min() && b == static_cast<T>(-1)) {
            raise_fixedint_overflow("{} overflow in division", fixed_int_name<T>());
        }
        T q = a / b;
        T r = a % b;
        if (r != 0 && ((r < 0) != (b < 0))) { q -= 1; r += b; }
        return {q, r};
    } else {
        return {a / b, a % b};
    }
}

// divmod(BigInt, BigInt) -> tuple[BigInt, BigInt]
inline std::tuple<BigInt, BigInt> divmod_bigint(const BigInt& a, const BigInt& b) {
    return a.floor_divmod(b);
}

// An 8/16-bit divmod computes in the default int, which may be BigInt.
template<typename T> requires std::is_same_v<T, BigInt>
std::tuple<BigInt, BigInt> divmod_fixed(const T& a, const T& b) {
    return divmod_bigint(a, b);
}

// 3-arg min/max: returns const& to avoid copies for expensive types (BigInt)
template<typename T>
const T& min3(const T& a, const T& b, const T& c) {
    const auto& m = a < b ? a : b;
    return m < c ? m : c;
}

template<typename T>
const T& max3(const T& a, const T& b, const T& c) {
    const auto& m = a > b ? a : b;
    return m > c ? m : c;
}

// -- all / any --

// Each element's truth is `::tpy::truthy`'s, the test `bool(x)` renders.
template<typename Iter>
bool builtin_all(Iter&& iterable) {
    for (auto&& elem : ::tpy::iter_range(iterable)) {
        if (!::tpy::truthy(elem)) return false;
    }
    return true;
}

template<typename Iter>
bool builtin_any(Iter&& iterable) {
    for (auto&& elem : ::tpy::iter_range(iterable)) {
        if (::tpy::truthy(elem)) return true;
    }
    return false;
}

// -- sum --

template<typename T, typename Iter>
T builtin_sum(Iter&& iterable) {
    T result{};
    for (auto&& elem : ::tpy::iter_range(iterable)) {
        result = add_check<T>(result, static_cast<T>(elem));
    }
    return result;
}

template<typename T, typename Iter>
T builtin_sum_start(Iter&& iterable, T start) {
    for (auto&& elem : ::tpy::iter_range(iterable)) {
        start = add_check<T>(start, static_cast<T>(elem));
    }
    return start;
}

// BigInt sum (no overflow checks needed)
template<typename Iter>
BigInt builtin_sum_bigint(Iter&& iterable) {
    BigInt result(0);
    for (auto&& elem : ::tpy::iter_range(iterable)) result = result + elem;
    return result;
}

template<typename Iter>
BigInt builtin_sum_start_bigint(Iter&& iterable, const BigInt& start) {
    BigInt result = start;
    for (auto&& elem : ::tpy::iter_range(iterable)) result = result + elem;
    return result;
}

// float sum (no overflow checks)
template<typename Iter>
double builtin_sum_float(Iter&& iterable) {
    double result = 0.0;
    for (auto&& elem : ::tpy::iter_range(iterable)) result += static_cast<double>(elem);
    return result;
}

template<typename Iter>
double builtin_sum_start_float(Iter&& iterable, double start) {
    for (auto&& elem : ::tpy::iter_range(iterable)) start += static_cast<double>(elem);
    return start;
}

// -- sorted --

// `reverse` keeps equal elements in their original order, as CPython's
// reverse=True does: a stable sort under the flipped comparison.
template<typename T, typename Iter>
std::vector<T> builtin_sorted(Iter&& iterable0, bool reverse = false) {
    std::vector<T> result;
    auto&& iterable = ::tpy::handover_range<Iter>(iterable0);
    for (auto&& elem : ::tpy::iter_range(iterable)) {
        result.emplace_back(std::forward<decltype(elem)>(elem));
    }
    if (reverse) {
        std::stable_sort(result.begin(), result.end(),
            [](const T& a, const T& b) { return b < a; });
    } else {
        std::stable_sort(result.begin(), result.end());
    }
    return result;
}

template<typename T, typename Iter, typename KeyFn>
std::vector<T> builtin_sorted_key(Iter&& iterable0, KeyFn&& key, bool reverse = false) {
    std::vector<T> items;
    auto&& iterable = ::tpy::handover_range<Iter>(iterable0);
    for (auto&& elem : ::tpy::iter_range(iterable)) {
        items.emplace_back(std::forward<decltype(elem)>(elem));
    }
    // Schwartzian transform: compute key once per element (O(n)), then sort
    // by pre-computed keys (O(n log n) comparisons on cheap key values).
    // A key handing back a reference (an identity key, a field) lends what
    // `items` holds, which outlives the sort: keep a pointer, not a copy.
    using KR = decltype(key(items[0]));
    constexpr bool lent_key = std::is_lvalue_reference_v<KR>;
    using K = std::conditional_t<lent_key, std::remove_reference_t<KR>*,
                                 std::decay_t<KR>>;
    std::vector<std::pair<K, size_t>> decorated;
    decorated.reserve(items.size());
    for (size_t i = 0; i < items.size(); ++i) {
        if constexpr (lent_key) {
            decorated.emplace_back(&key(items[i]), i);
        } else {
            decorated.emplace_back(key(items[i]), i);
        }
    }
    std::stable_sort(decorated.begin(), decorated.end(),
        [reverse](const auto& a, const auto& b) {
            if constexpr (lent_key) {
                return reverse ? *b.first < *a.first : *a.first < *b.first;
            } else {
                return reverse ? b.first < a.first : a.first < b.first;
            }
        });
    std::vector<T> result;
    result.reserve(items.size());
    for (auto& [k, idx] : decorated) {
        result.emplace_back(std::move(items[idx]));
    }
    return result;
}

// -- min/max over an iterable --

// A source whose elements stay put for the whole call: a forward range that
// hands out real references to T (a list, an array, a set, a dict's keys,
// named or temporary). An input range is not one: an iterator may hand out a
// reference to a slot it overwrites on the next step.
template<typename Iter, typename T>
concept stable_elements =
    std::ranges::forward_range<std::remove_reference_t<Iter>>
    && !::tpy::iterates_by_dunder<Iter>
    && std::is_lvalue_reference_v<
        std::ranges::range_reference_t<std::remove_reference_t<Iter>>>
    && std::same_as<
        std::remove_cvref_t<
            std::ranges::range_reference_t<std::remove_reference_t<Iter>>>, T>;

// The first of equal elements wins, as in CPython.
template<typename T, typename Iter, typename Better>
T builtin_extreme(Iter&& iterable, std::string_view name, Better&& better) {
    if constexpr (stable_elements<Iter, T>) {
        const T* best = nullptr;
        for (const T& elem : iterable) {
            if (best == nullptr || better(elem, *best)) best = &elem;
        }
        if (best == nullptr) raise_value_error("{}() iterable argument is empty", name);
        return *best;
    } else {
        std::optional<T> best;
        for (auto&& elem : ::tpy::iter_range(iterable)) {
            const T& cur = elem;
            if (!best) best.emplace(cur);
            else if (better(cur, *best)) *best = cur;
        }
        if (!best) raise_value_error("{}() iterable argument is empty", name);
        return std::move(*best);
    }
}

template<typename T, typename Iter>
T builtin_min(Iter&& iterable) {
    return builtin_extreme<T>(std::forward<Iter>(iterable), "min",
        [](const T& a, const T& b) { return a < b; });
}

template<typename T, typename Iter>
T builtin_max(Iter&& iterable) {
    return builtin_extreme<T>(std::forward<Iter>(iterable), "max",
        [](const T& a, const T& b) { return b < a; });
}

// The key is computed once per element, and may be a view into the element
// it was computed from -- so it is always taken from an element that outlives
// the step: the container's own, or a copy held here (two slots, each
// candidate built in the one the winner does not occupy). The winner itself
// is always kept by copy: the key is user code, and one that writes the
// source must not change an element already chosen.
template<typename T, typename Iter, typename KeyFn, typename Better>
T builtin_extreme_key(Iter&& iterable, KeyFn&& key, std::string_view name,
                      Better&& better) {
    if constexpr (stable_elements<Iter, T>
                  && std::ranges::random_access_range<std::remove_reference_t<Iter>>
                  && std::ranges::sized_range<std::remove_reference_t<Iter>>) {
        using K = std::decay_t<decltype(key(std::ranges::begin(iterable)[0]))>;
        std::optional<K> best_key;
        // By index, re-reading the size and the element after the key ran:
        // a key that appends to the source is walked as Python walks a list,
        // the new elements included, with no iterator to invalidate.
        std::optional<T> best;
        using D = std::ranges::range_difference_t<std::remove_reference_t<Iter>>;
        for (D i = 0; i < static_cast<D>(std::ranges::size(iterable)); ++i) {
            K k = key(std::ranges::begin(iterable)[i]);
            if (!best || better(k, *best_key)) {
                // No named reference to the element: GCC 13's
                // -Wdangling-reference takes the iterator temporary for its referent.
                if (best) *best = std::ranges::begin(iterable)[i];
                else best.emplace(std::ranges::begin(iterable)[i]);
                best_key.emplace(std::move(k));
            }
        }
        if (!best) raise_value_error("{}() iterable argument is empty", name);
        return std::move(*best);
    } else if constexpr (stable_elements<Iter, T>) {
        using K = std::decay_t<decltype(key(*std::ranges::begin(iterable)))>;
        std::optional<K> best_key;
        std::optional<T> best;
        for (auto&& elem : iterable) {
            K k = key(elem);
            if (!best || better(k, *best_key)) {
                if (best) *best = elem;
                else best.emplace(elem);
                best_key.emplace(std::move(k));
            }
        }
        if (!best) raise_value_error("{}() iterable argument is empty", name);
        return std::move(*best);
    } else {
        // The key runs on the copy held here, which is the operand it sees.
        using K = std::decay_t<decltype(key(std::declval<T&>()))>;
        std::optional<K> best_key;
        std::optional<T> slots[2];
        int best = -1;
        for (auto&& elem : ::tpy::iter_range(iterable)) {
            const T& cur = elem;
            const int cand = best == 0 ? 1 : 0;
            slots[cand].emplace(cur);
            K k = key(*slots[cand]);
            if (best < 0 || better(k, *best_key)) {
                best = cand;
                best_key.emplace(std::move(k));
            }
        }
        if (best < 0) raise_value_error("{}() iterable argument is empty", name);
        return std::move(*slots[best]);
    }
}

template<typename T, typename Iter, typename KeyFn>
T builtin_min_key(Iter&& iterable, KeyFn&& key) {
    return builtin_extreme_key<T>(std::forward<Iter>(iterable), std::forward<KeyFn>(key),
        "min", [](const auto& a, const auto& b) { return a < b; });
}

template<typename T, typename Iter, typename KeyFn>
T builtin_max_key(Iter&& iterable, KeyFn&& key) {
    return builtin_extreme_key<T>(std::forward<Iter>(iterable), std::forward<KeyFn>(key),
        "max", [](const auto& a, const auto& b) { return b < a; });
}

// Whether an iterator's step payload is a reference to an element the source
// owns (a class instance), rather than a value.
template<typename S>
inline constexpr bool steps_reference = !detail::step_owns_value<S>();

// -- min/max returning the element itself --
//
// CPython's min/max return the winning OBJECT. A container whose elements
// stay put for the call -- a forward range of real references: a list, an
// array, a span, a set, a dict's keys or values, named or temporary -- lends
// them, so these hand back a reference to the element in the form the
// container lends it (`T&` from a mutable one, `const T&` from a const one or
// a set). A source walked through `__next__` (a generator, a self-iterator, a
// class whose `__iter__` builds an iterator) may overwrite or drop a step's
// element on the next step, so its winner comes back BY VALUE, a copy kept
// while walking: the value helpers' walk.

namespace detail {
    template<typename Iter>
    using elem_range_t = std::remove_reference_t<
        decltype(::tpy::iter_range(std::declval<std::remove_reference_t<Iter>&>()))>;

    template<typename Iter>
    using elem_ref_t = decltype(*std::declval<elem_range_t<Iter>&>().begin());

    template<typename Iter>
    concept lending_elem_source =
        std::ranges::forward_range<elem_range_t<Iter>>
        && std::is_lvalue_reference_v<elem_ref_t<Iter>>;

    // The element type: `T` when the caller names it, else the source's own.
    template<typename T, typename Iter>
    using elem_t = std::conditional_t<std::is_void_v<T>,
                                      std::remove_cvref_t<elem_ref_t<Iter>>, T>;

    // User code (`__lt__`, a key) may resize the container the walk is in,
    // or grow it past its capacity and shrink it back: either moves or frees
    // the elements the walk points at. The source's size, and for a
    // contiguous source its storage address, are compared after every call
    // into user code, and either change raises before the walk goes on
    // (BUGS.md#key-function-mutates-source).
    template<typename R>
    struct source_state {
        std::size_t size = 0;
        const void* data = nullptr;

        explicit source_state(R& range) {
            if constexpr (std::ranges::sized_range<R>)
                size = static_cast<std::size_t>(std::ranges::size(range));
            if constexpr (std::ranges::contiguous_range<R>)
                data = std::ranges::data(range);
        }

        void check(R& range, std::string_view name) const {
            if (source_state(range).differs(*this))
                raise_runtime_error("{}() argument was reallocated or changed size during iteration", name);
        }

    private:
        bool differs(const source_state& o) const {
            return size != o.size || data != o.data;
        }
    };

    template<typename Iter>
    constexpr void assert_copyable_elem() {
        static_assert(std::is_copy_constructible_v<
                          std::remove_cvref_t<elem_ref_t<Iter>>>,
                      "min/max over a source that does not lend its elements "
                      "copies the result: the element type must be copyable");
    }
}

// The first of equal elements wins.
template<typename T, typename Iter, typename Better>
decltype(auto) builtin_extreme_elem(Iter&& iterable, std::string_view name,
                                    Better&& better) {
    if constexpr (!detail::lending_elem_source<Iter>) {
        detail::assert_copyable_elem<Iter>();
        return builtin_extreme<T>(std::forward<Iter>(iterable), name,
                                  std::forward<Better>(better));
    } else {
        using Ref = detail::elem_ref_t<Iter>;
        auto&& range = ::tpy::iter_range(iterable);
        using R = std::remove_reference_t<decltype(range)>;
        const detail::source_state<R> state(range);
        std::remove_reference_t<Ref>* best = nullptr;
        for (Ref elem : range) {
            if (best != nullptr) {
                const bool wins = better(elem, *best);
                state.check(range, name);
                if (wins) best = std::addressof(elem);
            } else {
                best = std::addressof(elem);
            }
        }
        if (best == nullptr) raise_value_error("{}() iterable argument is empty", name);
        return static_cast<Ref>(*best);
    }
}

template<typename T = void, typename Iter>
decltype(auto) builtin_min_elem(Iter&& iterable) {
    using E = detail::elem_t<T, Iter>;
    return builtin_extreme_elem<E>(std::forward<Iter>(iterable), "min",
        [](const E& a, const E& b) { return a < b; });
}

template<typename T = void, typename Iter>
decltype(auto) builtin_max_elem(Iter&& iterable) {
    using E = detail::elem_t<T, Iter>;
    return builtin_extreme_elem<E>(std::forward<Iter>(iterable), "max",
        [](const E& a, const E& b) { return b < a; });
}

// The key is called once per element, in order, and the best key is kept by
// value; over a lending container the element outlives the step, so a key
// that views into it stays valid without the two-slot copy
// `builtin_extreme_key` makes for the other sources. The comparison of two
// keys is user code too (a key type's `__lt__`), so the source is re-checked
// after it as after the key.
template<typename T, typename Iter, typename KeyFn, typename Better>
decltype(auto) builtin_extreme_elem_key(Iter&& iterable, KeyFn&& key,
                                        std::string_view name, Better&& better) {
    if constexpr (!detail::lending_elem_source<Iter>) {
        detail::assert_copyable_elem<Iter>();
        return builtin_extreme_key<T>(std::forward<Iter>(iterable),
                                      std::forward<KeyFn>(key), name,
                                      std::forward<Better>(better));
    } else {
        using Ref = detail::elem_ref_t<Iter>;
        using K = std::decay_t<decltype(key(std::declval<Ref>()))>;
        std::optional<K> best_key;
        auto&& range = ::tpy::iter_range(iterable);
        using R = std::remove_reference_t<decltype(range)>;
        const detail::source_state<R> state(range);
        std::remove_reference_t<Ref>* best = nullptr;
        for (Ref elem : range) {
            K k = key(elem);
            state.check(range, name);
            bool wins = best == nullptr;
            if (!wins) {
                wins = better(k, *best_key);
                state.check(range, name);
            }
            if (wins) {
                best = std::addressof(elem);
                best_key.emplace(std::move(k));
            }
        }
        if (best == nullptr) raise_value_error("{}() iterable argument is empty", name);
        return static_cast<Ref>(*best);
    }
}

template<typename T = void, typename Iter, typename KeyFn>
decltype(auto) builtin_min_elem_key(Iter&& iterable, KeyFn&& key) {
    return builtin_extreme_elem_key<detail::elem_t<T, Iter>>(
        std::forward<Iter>(iterable),
        std::forward<KeyFn>(key), "min",
        [](const auto& a, const auto& b) { return a < b; });
}

template<typename T = void, typename Iter, typename KeyFn>
decltype(auto) builtin_max_elem_key(Iter&& iterable, KeyFn&& key) {
    return builtin_extreme_elem_key<detail::elem_t<T, Iter>>(
        std::forward<Iter>(iterable),
        std::forward<KeyFn>(key), "max",
        [](const auto& a, const auto& b) { return b < a; });
}

// next(it, default): the element, or the default once the iterator is
// exhausted, in the form the iterator steps it -- a value by value, a
// reference payload as a reference to the element or to the default itself
// (Python returns the object, never a copy). A temporary default lives as
// long as the caller's full expression.
template<typename Iter, typename D>
decltype(auto) next_or(Iter& it, D&& dflt) {
    auto step = it.__next__();
    using S = std::remove_cvref_t<decltype(*step)>;
    if constexpr (steps_reference<S>) {
        using R = std::common_reference_t<decltype(step->get()),
                                          std::remove_reference_t<D>&>;
        if (step) return static_cast<R>(step->get());
        return static_cast<R>(dflt);
    } else {
        using R = std::remove_cvref_t<decltype(unwrap_ref_move(*step))>;
        if (step) return R(unwrap_ref_move(*step));
        return R(std::forward<D>(dflt));
    }
}

// -- min/max with key --
// The result IS one of the operands, as in Python. Each helper has a const
// overload and a mutable one: operands none of which is const -- lvalues,
// or temporaries, which live to the end of the caller's full expression --
// select `T&`, so the caller may write through the result within its
// statement (a temporary operand's result is never held past it: sema
// copies it into any holder). A const operand selects `const T&`. Ties keep
// the first operand.

namespace detail {
    template<typename... Ops>
    concept mutable_operands =
        (... && !std::is_const_v<std::remove_reference_t<Ops>>)
        && (... && std::same_as<std::remove_cvref_t<Ops>,
                                std::remove_cvref_t<
                                    std::tuple_element_t<0, std::tuple<Ops...>>>>);

}

namespace detail {
    // The operand with the best key, as `Ref`. Every key is computed first,
    // in operand order, each on the operand as the caller passed it; a tie
    // keeps the earlier operand.
    template<typename Ref, typename KeyFn, typename Better, typename... Ops>
    Ref extreme_operand_key(KeyFn& key, Better better, Ops&... ops) {
        using K = std::decay_t<decltype(key(
            std::declval<std::tuple_element_t<0, std::tuple<Ops&...>>>()))>;
        K keys[] = {key(ops)...};
        std::remove_reference_t<Ref>* operands[] = {std::addressof(ops)...};
        std::size_t best = 0;
        for (std::size_t i = 1; i < sizeof...(Ops); ++i)
            if (better(keys[i], keys[best])) best = i;
        return static_cast<Ref>(*operands[best]);
    }

    inline constexpr auto key_less = [](auto& a, auto& b) { return a < b; };
    inline constexpr auto key_greater = [](auto& a, auto& b) { return b < a; };
}

template<typename T, typename KeyFn>
const T& min_key(const T& a, const T& b, KeyFn&& key) {
    return detail::extreme_operand_key<const T&>(key, detail::key_less, a, b);
}

template<typename A, typename B, typename KeyFn>
    requires detail::mutable_operands<A, B>
std::remove_cvref_t<A>& min_key(A&& a, B&& b, KeyFn&& key) {
    return detail::extreme_operand_key<std::remove_cvref_t<A>&>(
        key, detail::key_less, a, b);
}

template<typename T, typename KeyFn>
const T& min3_key(const T& a, const T& b, const T& c, KeyFn&& key) {
    return detail::extreme_operand_key<const T&>(key, detail::key_less, a, b, c);
}

template<typename A, typename B, typename C, typename KeyFn>
    requires detail::mutable_operands<A, B, C>
std::remove_cvref_t<A>& min3_key(A&& a, B&& b, C&& c, KeyFn&& key) {
    return detail::extreme_operand_key<std::remove_cvref_t<A>&>(
        key, detail::key_less, a, b, c);
}

template<typename T, typename KeyFn>
const T& max_key(const T& a, const T& b, KeyFn&& key) {
    return detail::extreme_operand_key<const T&>(key, detail::key_greater, a, b);
}

template<typename A, typename B, typename KeyFn>
    requires detail::mutable_operands<A, B>
std::remove_cvref_t<A>& max_key(A&& a, B&& b, KeyFn&& key) {
    return detail::extreme_operand_key<std::remove_cvref_t<A>&>(
        key, detail::key_greater, a, b);
}

template<typename T, typename KeyFn>
const T& max3_key(const T& a, const T& b, const T& c, KeyFn&& key) {
    return detail::extreme_operand_key<const T&>(key, detail::key_greater, a, b, c);
}

template<typename A, typename B, typename C, typename KeyFn>
    requires detail::mutable_operands<A, B, C>
std::remove_cvref_t<A>& max3_key(A&& a, B&& b, C&& c, KeyFn&& key) {
    return detail::extreme_operand_key<std::remove_cvref_t<A>&>(
        key, detail::key_greater, a, b, c);
}

// -- bin / hex / oct --

inline std::string builtin_bin(int64_t x) {
    if (x == 0) return "0b0";
    std::string digits;
    bool negative = x < 0;
    uint64_t val = negative ? -static_cast<uint64_t>(x) : static_cast<uint64_t>(x);
    while (val > 0) {
        digits.push_back('0' + static_cast<char>(val & 1));
        val >>= 1;
    }
    std::string result;
    if (negative) result += '-';
    result += "0b";
    for (auto it = digits.rbegin(); it != digits.rend(); ++it) result += *it;
    return result;
}

inline std::string builtin_hex(int64_t x) {
    if (x == 0) return "0x0";
    bool negative = x < 0;
    uint64_t val = negative ? -static_cast<uint64_t>(x) : static_cast<uint64_t>(x);
    char buf[16];
    auto [ptr, ec] = std::to_chars(buf, buf + sizeof(buf), val, 16);
    std::string result;
    if (negative) result += '-';
    result += "0x";
    result.append(buf, ptr);
    return result;
}

inline std::string builtin_oct(int64_t x) {
    if (x == 0) return "0o0";
    bool negative = x < 0;
    uint64_t val = negative ? -static_cast<uint64_t>(x) : static_cast<uint64_t>(x);
    char buf[22];
    auto [ptr, ec] = std::to_chars(buf, buf + sizeof(buf), val, 8);
    std::string result;
    if (negative) result += '-';
    result += "0o";
    result.append(buf, ptr);
    return result;
}

// -- bin / hex / oct for BigInt --

inline std::string builtin_bin_bigint(const BigInt& x) {
    return x.to_bin_string();
}

inline std::string builtin_hex_bigint(const BigInt& x) {
    return x.to_hex_string();
}

inline std::string builtin_oct_bigint(const BigInt& x) {
    return x.to_oct_string();
}

} // namespace tpy
