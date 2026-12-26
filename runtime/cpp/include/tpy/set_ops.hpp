/**
 * TurboPython Runtime - Set Operations
 *
 * Set-specific helpers: remove (panicking), pop, set algebra operations,
 * constructors from iterables, and SetPrinter.
 */

#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <ranges>
#include <sstream>
#include <type_traits>

#include "core.hpp"
#include "next_iter.hpp"
#include "own_iter.hpp"
#include "ordered_set.hpp"
#include "printing.hpp"

namespace tpy {

template<typename K, typename V> class ordered_map;

namespace detail {
// A dict itself, not a subclass: CPython takes `set(d)`'s stored hashes only
// for an exact dict and iterates anything else. Only an exact dict keeps
// them here: an `own_iter` drain of one iterates its keys and rehashes.
template<typename M, typename T> inline constexpr bool dict_keyed_by_v = false;
template<typename T, typename V>
inline constexpr bool dict_keyed_by_v<ordered_map<T, V>, T> = true;
}  // namespace detail

// -- Constructors -----------------------------------------------------------

// set(native_iterable) -- construct from range. An element the range owns (a
// container handed over by `own_iter`) is moved in, a lent one copied when
// it is not already present. The elements of another set go in by the hash
// that set stored for each, uncompared, as CPython's `set(s)` does.
template<typename T, std::ranges::input_range R>
ordered_set<T> set_from_range(R&& range) {
    ordered_set<T> result;
    auto end = std::ranges::end(range);
    for (auto it = std::ranges::begin(range); it != end; ++it) {
        if constexpr (requires { it.stored_hash(); }
                      && std::is_same_v<std::remove_cvref_t<decltype(*it)>, T>) {
            result.append_entry(take_or_lend(it), it.stored_hash());
        } else {
            result.insert(take_or_lend(it));
        }
    }
    return result;
}

// set(d) -- the dict's keys go in by the hashes the dict stored, compared as
// they go in, as CPython's `set(d)` does (`set(d.keys())` iterates a view and
// rehashes each key, as CPython does). A dict handed over gives up its keys.
template<typename T, typename M>
ordered_set<T> set_from_dict(M&& m) {
    ordered_set<T> result;
    for (auto it = m.items_begin(); it != m.items_end(); ++it) {
        if constexpr (std::is_rvalue_reference_v<M&&>) {
            result.insert_entry(std::move((*it).first), it.stored_hash());
        } else {
            result.insert_entry((*it).first, it.stored_hash());
        }
    }
    return result;
}

// set(iterator) -- drain an iterator (see `set_construct`)
template<typename T, typename Iter>
ordered_set<T> set_collect(Iter&& iter) {
    ordered_set<T> result;
    for (;;) {
        auto __r = iter.__next__();
        if (!__r.has_value()) break;
        result.insert(unwrap_ref_move(*__r));
    }
    return result;
}

// set_construct -- unified set construction from any iterable.
// Uses begin/end for std::ranges::input_range, else drains the iterator
// `__iter__()` returns.
template<typename T, typename Arg>
ordered_set<T> set_construct(Arg&& arg) {
    using A = std::remove_cvref_t<Arg>;
    // A set or a set subclass, as CPython's `set(s)` copies the table of any
    // set without hashing or calling an overriding `__iter__` (its any-set
    // rule; a dict, below, keeps its stored hashes only when its static C++
    // type is exact): a set
    // handed over gives its set part to the result, a lent one is copied.
    if constexpr (std::derived_from<A, ordered_set<T>>) {
        if constexpr (hands_over_v<Arg, A>) {
            return ordered_set<T>(static_cast<ordered_set<T>&&>(arg));
        } else {
            return ordered_set<T>(static_cast<const ordered_set<T>&>(arg));
        }
    } else if constexpr (detail::dict_keyed_by_v<A, T>) {
        if constexpr (hands_over_v<Arg, A>) {
            A owned(std::move(arg));
            return set_from_dict<T>(std::move(owned));
        } else {
            return set_from_dict<T>(arg);
        }
    } else {
        auto&& src = ::tpy::handover_range<Arg>(arg);
        using S = decltype(src);
        if constexpr (::tpy::native_input_range<std::remove_cvref_t<S>>) {
            return set_from_range<T>(std::forward<S>(src));
        } else {
            return set_collect<T>(::tpy::iter_of(src));
        }
    }
}

// set_construct from an array handed over: one move per element kept, where
// the general form moves the array into its consuming iterator first.
template<typename T, std::size_t N>
ordered_set<T> set_construct(std::array<T, N>&& items) {
    return ::tpy::set_from_range<T>(::tpy::given_elements(items));
}

// -- Copy -------------------------------------------------------------------

template<typename T>
ordered_set<T> set_copy(const ordered_set<T>& s) {
    return ordered_set<T>(s);
}

// -- Methods ----------------------------------------------------------------

// s.remove(value) -- throws KeyError if not present. The lookup key is its own
// template parameter (see list_remove): a lookup argument arrives in the read
// form, and `ordered_set::erase` compares it against the stored elements.
template<typename T, typename U>
void set_remove(ordered_set<T>& s, const U& value) {
    if (!s.erase(value)) {
        raise_key_error("KeyError");
    }
}

// s.pop() -- remove and return first element (insertion order); throws KeyError if empty
template<typename T>
T set_pop(ordered_set<T>& s) {
    if (s.empty()) {
        raise_key_error("pop from an empty set");
    }
    T result = s.front();
    s.pop_front();
    return result;
}

// -- Set algebra ------------------------------------------------------------

// Every operation below looks an element of one set up in another, and
// inserts it, by the hash its own set stored for it (`stored_hash`), as
// CPython does: an element mutated while stored is found by that hash,
// never rehashed.

template<typename T>
ordered_set<T> set_union(const ordered_set<T>& a, const ordered_set<T>& b) {
    ordered_set<T> result(a);
    for (auto it = b.begin(); it != b.end(); ++it) {
        result.insert_entry(*it, it.stored_hash());
    }
    return result;
}

// Iterates the smaller operand (the right one on a tie) and keeps its
// elements, as CPython does: with an `__eq__` over fewer fields than the
// element holds, which operand's object survives is observable.
template<typename T>
ordered_set<T> set_intersection(const ordered_set<T>& a, const ordered_set<T>& b) {
    const bool left = a.size() < b.size();
    const ordered_set<T>& kept = left ? a : b;
    const ordered_set<T>& probed = left ? b : a;
    ordered_set<T> result;
    for (auto it = kept.begin(); it != kept.end(); ++it) {
        if (probed.contains_entry(*it, it.stored_hash())) {
            result.insert_entry(*it, it.stored_hash());
        }
    }
    return result;
}

template<typename T>
ordered_set<T> set_difference(const ordered_set<T>& a, const ordered_set<T>& b) {
    ordered_set<T> result;
    for (auto it = a.begin(); it != a.end(); ++it) {
        if (!b.contains_entry(*it, it.stored_hash())) {
            result.insert_entry(*it, it.stored_hash());
        }
    }
    return result;
}

template<typename T>
ordered_set<T> set_symmetric_difference(const ordered_set<T>& a, const ordered_set<T>& b) {
    ordered_set<T> result;
    for (auto it = a.begin(); it != a.end(); ++it) {
        if (!b.contains_entry(*it, it.stored_hash())) {
            result.insert_entry(*it, it.stored_hash());
        }
    }
    for (auto it = b.begin(); it != b.end(); ++it) {
        if (!a.contains_entry(*it, it.stored_hash())) {
            result.insert_entry(*it, it.stored_hash());
        }
    }
    return result;
}

template<typename T>
bool set_issubset(const ordered_set<T>& a, const ordered_set<T>& b) {
    return a <= b;
}

template<typename T>
bool set_issuperset(const ordered_set<T>& a, const ordered_set<T>& b) {
    return set_issubset(b, a);
}

template<typename T>
bool set_strict_subset(const ordered_set<T>& a, const ordered_set<T>& b) {
    return a.size() < b.size() && set_issubset(a, b);
}

template<typename T>
bool set_strict_superset(const ordered_set<T>& a, const ordered_set<T>& b) {
    return a.size() > b.size() && set_issubset(b, a);
}

template<typename T>
bool set_isdisjoint(const ordered_set<T>& a, const ordered_set<T>& b) {
    const auto& smaller = (a.size() <= b.size()) ? a : b;
    const auto& larger = (a.size() <= b.size()) ? b : a;
    for (auto it = smaller.begin(); it != smaller.end(); ++it) {
        if (larger.contains_entry(*it, it.stored_hash())) return false;
    }
    return true;
}

// -- In-place updates -------------------------------------------------------

// `other` may hold narrower elements than `s` (see `dict_update`): each
// converts losslessly as it goes in, and is hashed as the wider type.
template<typename T, typename T2>
    requires widens_to_v<T2, T>
void set_update(ordered_set<T>& s, const ordered_set<T2>& other) {
    if constexpr (std::is_same_v<T, T2>) {
        if (&s == &other) return;  // CPython's `s.update(s)` compares nothing
    }
    // Into an empty set the elements transfer uncompared, as CPython's merge
    // into an empty set does.
    const bool fresh = s.empty();
    for (auto it = other.begin(); it != other.end(); ++it) {
        if constexpr (std::is_same_v<T, T2>) {
            if (fresh) s.append_entry(*it, it.stored_hash());
            else s.insert_entry(*it, it.stored_hash());
        } else {
            s.insert(T(*it));
        }
    }
}

// Same-width only, as is `set_difference_update`: they remove, never insert,
// so no width conversion is needed.
template<typename T>
void set_intersection_update(ordered_set<T>& s, const ordered_set<T>& other) {
    for (auto it = s.begin(); it != s.end();) {
        auto cur = it++;
        if (!other.contains_entry(*cur, cur.stored_hash())) s.erase(cur);
    }
}

template<typename T>
void set_difference_update(ordered_set<T>& s, const ordered_set<T>& other) {
    if (&s == &other) { s.clear(); return; }
    for (auto it = other.begin(); it != other.end(); ++it) {
        s.erase_entry(*it, it.stored_hash());
    }
}

template<typename T, typename T2>
    requires widens_to_v<T2, T>
void set_symmetric_difference_update(ordered_set<T>& s,
                                     const ordered_set<T2>& other) {
    if constexpr (std::is_same_v<T, T2>) {
        if (&s == &other) { s.clear(); return; }
        for (auto it = other.begin(); it != other.end(); ++it) {
            if (!s.erase_entry(*it, it.stored_hash())) {
                s.insert_entry(*it, it.stored_hash());
            }
        }
    } else {
        for (auto& v : other) {
            T e(v);
            if (!s.erase(e)) {
                s.insert(std::move(e));
            }
        }
    }
}

// -- ordered_set::__iter__() definition (deferred -- needs native_iterator) -

template<typename T>
auto ordered_set<T>::__iter__() {
    return native_iterator<iterator, T>{begin(), end()};
}

template<typename T>
auto ordered_set<T>::__iter__() const {
    return native_iterator<const_iterator, T>{begin(), end()};
}

// -- Dunder overloads -------------------------------------------------------

template<typename T>
int32_t __len__(const ordered_set<T>& s) {
    return s.size();
}

// -- Printing ---------------------------------------------------------------

namespace detail {
// Forward declaration -- defined in printing.hpp
template <typename T> void print_element(std::ostream& os, const T& elem);
}  // namespace detail

template<typename T>
struct SetPrinter {
    const ordered_set<T>& value;
    explicit SetPrinter(const ordered_set<T>& v) : value(v) {}
};

template<typename T>
std::ostream& operator<<(std::ostream& os, const SetPrinter<T>& p) {
    if (p.value.empty()) {
        return os << "set()";
    }
    os << '{';
    bool first = true;
    for (auto& v : p.value) {
        if (!first) os << ", ";
        first = false;
        detail::print_element(os, v);
    }
    os << '}';
    return os;
}

template<typename T>
std::string set_to_str(const ordered_set<T>& s) {
    std::ostringstream oss;
    oss << SetPrinter<T>(s);
    return oss.str();
}

// `set.__repr__` (the stub's), as list's in printing.hpp.
template<typename T>
std::string __str__(const ordered_set<T>& s) { return set_to_str(s); }

template<typename T>
std::string __repr__(const ordered_set<T>& s) { return set_to_str(s); }

// Nested container support
namespace detail {
template<typename T>
void print_element(std::ostream& os, const ordered_set<T>& elem) {
    os << SetPrinter<T>(elem);
}
}  // namespace detail

// `container_ne` (container_ops.hpp) for a set.
template<typename T>
bool container_ne(const ordered_set<T>& a, const ordered_set<T>& b) {
    return !(a == b);
}

// A set subclass's repr names the subclass: `Sub({1, 2})`, `Sub()`.
template<typename T>
std::ostream& print_as_base(std::ostream& os, std::string_view class_name,
                            const ordered_set<T>& base) {
    if (base.empty()) return os << class_name << "()";
    return os << class_name << '(' << SetPrinter<T>(base) << ')';
}

// ValuePrinter specialization so sets inside generic containers print correctly
template<typename T>
std::ostream& operator<<(std::ostream& os, const ValuePrinter<ordered_set<T>>& p) {
    return os << SetPrinter<T>(p.value);
}

}  // namespace tpy
