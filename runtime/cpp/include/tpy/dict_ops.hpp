/**
 * TurboPython Runtime - Dict Operations
 *
 * Dict-specific helpers not covered by the generic dunder protocol:
 * get (returns optional), pop (with and without default), and DictPrinter.
 *
 * Key arguments use a separate KeyArg template parameter (deduced from the
 * argument) and are forwarded to `ordered_map::find` in the form they arrive
 * in: a read-form key probes the table directly, so a dict lookup does not
 * build a key (see lookup_key.hpp). Only `setdefault`'s miss path stores.
 */

#pragma once

#include <algorithm>
#include <array>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <optional>
#include <ranges>
#include <sstream>
#include <tuple>
#include <type_traits>
#include <utility>

#include "container_ops.hpp"
#include "core.hpp"
#include "next_iter.hpp"
#include "own_iter.hpp"
#include "ordered_map.hpp"

namespace tpy {

// native_iterator is defined in dunder.hpp

// -- Constructors -----------------------------------------------------------

// dict(native_iterable) -- construct from range of tuples. A pair the range
// owns (a container handed over by `own_iter`) is moved in; a lent one is
// copied only into the entry it creates or the value it replaces.
template<typename K, typename V, std::ranges::input_range R>
ordered_map<K, V> dict_from_pairs(R&& range) {
    ordered_map<K, V> result;
    auto end = std::ranges::end(range);
    for (auto it = std::ranges::begin(range); it != end; ++it) {
        auto&& elem = take_or_lend(it);
        result.insert_or_assign(std::get<0>(std::forward<decltype(elem)>(elem)),
                                std::get<1>(std::forward<decltype(elem)>(elem)));
    }
    return result;
}

// dict(iterator) -- drain an iterator of pairs (see `dict_construct`)
template<typename K, typename V, typename Iter>
ordered_map<K, V> dict_collect_pairs(Iter&& iter) {
    ordered_map<K, V> result;
    for (;;) {
        auto __r = iter.__next__();
        if (!__r.has_value()) break;
        auto&& __item = unwrap_ref_move(*__r);
        result.insert_or_assign(std::get<0>(std::move(__item)), std::get<1>(std::move(__item)));
    }
    return result;
}

// dict_construct -- unified dict construction from any iterable of pairs.
// Uses begin/end for std::ranges::input_range, else drains the iterator
// `__iter__()` returns.
template<typename K, typename V, typename Arg>
ordered_map<K, V> dict_construct(Arg&& arg) {
    auto&& src = ::tpy::handover_range<Arg>(arg);
    using S = decltype(src);
    if constexpr (::tpy::native_input_range<std::remove_cvref_t<S>>) {
        return dict_from_pairs<K, V>(std::forward<S>(src));
    } else {
        return dict_collect_pairs<K, V>(::tpy::iter_of(src));
    }
}

// dict_construct from an array of pairs handed over: the pairs are not moved
// into a consuming iterator first, as the general form does.
template<typename K, typename V, std::size_t N>
ordered_map<K, V> dict_construct(std::array<std::tuple<K, V>, N>&& items) {
    return ::tpy::dict_from_pairs<K, V>(::tpy::given_elements(items));
}

// -- Methods ----------------------------------------------------------------

// d.get(key) -> V | None in the stub's generic form: a copy of the value at
// a value V (empty if missing), a pointer into the map at a reference one
// (nullptr if missing).
template<typename K, typename V, typename KeyArg>
opt_val_or_ptr_t<V> dict_get(ordered_map<K, V>& m, const KeyArg& key) {
    auto it = m.find(key);
    if (it == m.items_end()) return none_of<opt_val_or_ptr_t<V>>();
    return to_val_or_ptr<opt_val_or_ptr_t<V>>((*it).second);
}

// const overload for readonly dict access
template<typename K, typename V, typename KeyArg>
opt_val_or_cptr_t<V> dict_get(const ordered_map<K, V>& m, const KeyArg& key) {
    auto it = m.find(key);
    if (it == m.items_end()) return none_of<opt_val_or_cptr_t<V>>();
    return to_val_or_ptr<opt_val_or_cptr_t<V>>((*it).second);
}

// d.pop(key) -> V (throws KeyError on missing)
template<typename K, typename V, typename KeyArg>
V dict_pop(ordered_map<K, V>& m, const KeyArg& key) {
    auto it = m.find(key);
    if (it == m.items_end()) {
        raise_key_error("KeyError");
    }
    V result = std::move((*it).second);
    m.erase(it);
    return result;
}

// The message the three default-taking natives share when the default cannot
// become the dict's value type. Each spells it as a static_assert in the body
// rather than as a `requires` clause: a failed constraint would REMOVE the only
// candidate, and the toolchain would report "no matching function" instead.
#define TPY_DICT_DEFAULT_ASSERT(V, DefArg)                                   \
    static_assert(std::constructible_from<V, DefArg&&>,                      \
                  "the default passed to dict get/pop/setdefault must be "   \
                  "constructible into the dict's value type")

// d.pop(key, default) -> V
// The default arrives in the BORROW form the stub declares (`default: V`):
// a `str` one is a view, a `bytes` one a span, a BigInt one still an `int`
// literal -- so it gets its own parameter, like the heterogeneous key, and
// the owned V this returns is built here rather than deduced from it.
template<typename K, typename V, typename KeyArg, typename DefArg>
V dict_pop_default(ordered_map<K, V>& m, const KeyArg& key, DefArg&& def) {
    TPY_DICT_DEFAULT_ASSERT(V, DefArg);
    auto it = m.find(key);
    if (it == m.items_end()) return V(std::forward<DefArg>(def));
    V result = std::move((*it).second);
    m.erase(it);
    return result;
}

namespace detail {
    // A reference-type value hands back the stored object or the default
    // ITSELF, as CPython does; the default must already be a V (or derive
    // from it), since building one here would return a reference to a local.
    template<typename V, typename DefArg>
    concept lends_dict_default =
        ReferenceType<V>
        && (std::same_as<std::remove_cvref_t<DefArg>, V>
            || std::derived_from<std::remove_cvref_t<DefArg>, V>);
}

namespace detail {
    // A `T | None` default arrives in its borrow form, a `T*` (or `const
    // T*`), which the owned `std::optional<T>` value takes the pointee of;
    // a `None` literal in a generic body arrives as `nullptr`.
    template<typename V, typename DefArg>
    concept optional_from_borrow =
        requires { typename V::value_type; }
        && std::same_as<V, std::optional<typename V::value_type>>
        && (std::is_null_pointer_v<std::remove_cvref_t<DefArg>>
            || (std::is_pointer_v<std::remove_cvref_t<DefArg>>
                && std::constructible_from<
                       typename V::value_type,
                       std::remove_pointer_t<std::remove_cvref_t<DefArg>>&>));
}

// d.get(key, default) -> V, for a value-type V (or a default that must be
// converted): by value.
template<typename K, typename V, typename KeyArg, typename DefArg>
    requires (!detail::lends_dict_default<V, DefArg>)
V dict_get_default(const ordered_map<K, V>& m, const KeyArg& key, DefArg&& def) {
    auto it = m.find(key);
    if constexpr (detail::optional_from_borrow<V, DefArg>) {
        if (it == m.items_end()) {
            if constexpr (std::is_null_pointer_v<std::remove_cvref_t<DefArg>>)
                return V();
            else
                return def ? V(*def) : V();
        }
    } else {
        TPY_DICT_DEFAULT_ASSERT(V, DefArg);
        if (it == m.items_end()) return V(std::forward<DefArg>(def));
    }
    return (*it).second;
}

// d.get(key, default) -> the stored object or the default, read-only when
// either the map or the default is.
template<typename K, typename V, typename KeyArg, typename DefArg>
    requires detail::lends_dict_default<V, DefArg>
const V& dict_get_default(const ordered_map<K, V>& m, const KeyArg& key,
                          const DefArg& def) {
    auto it = m.find(key);
    if (it == m.items_end()) return static_cast<const V&>(def);
    return (*it).second;
}

// The mutable form: a temporary default counts as mutable -- the reference
// is read within the full expression that made it.
template<typename K, typename V, typename KeyArg, typename DefArg>
    requires (detail::lends_dict_default<V, DefArg>
              && !std::is_const_v<std::remove_reference_t<DefArg>>)
V& dict_get_default(ordered_map<K, V>& m, const KeyArg& key, DefArg&& def) {
    auto it = m.find(key);
    if (it == m.items_end()) return static_cast<V&>(def);  // a returned rvalue reference is an xvalue
    return (*it).second;
}

// d.update(other). `other` may hold narrower entries than `m` (a source
// whose leaves were decided at int32, stored into an int64 dict): each
// entry converts as it goes in. Sema's widening rule is the authority on
// which sources are admitted; `widens_to` is a guard beneath it, not a
// second rule: only a lossless conversion instantiates, so a sema defect
// that settles a wider source fails here instead of truncating silently
// (`list_extend` has no such guard).
template<typename K, typename V, typename K2, typename V2>
    requires widens_to_v<K2, K> && widens_to_v<V2, V>
void dict_update(ordered_map<K, V>& m, const ordered_map<K2, V2>& other) {
    if constexpr (std::is_same_v<K, K2> && std::is_same_v<V, V2>) {
        if (&m == &other) return;  // CPython's `d.update(d)` compares nothing
    }
    // Into an empty dict the entries transfer uncompared, as CPython's
    // update of an empty dict from a dict does.
    const bool fresh = m.empty();
    for (auto it = other.items_begin(); it != other.items_end(); ++it) {
        auto&& [k, v] = *it;
        // A same-type key goes in by the hash `other` stored for it, as
        // CPython's dict update does; a widened key is hashed as the wider type.
        if constexpr (std::is_same_v<K, K2> && std::is_same_v<V, V2>) {
            if (fresh) m.append_entry(k, v, it.stored_hash());
            else m.insert_or_assign_entry(k, v, it.stored_hash());
        } else if constexpr (std::is_same_v<K, K2>) {
            if (fresh) m.append_entry(k, V(v), it.stored_hash());
            else m.insert_or_assign_entry(k, V(v), it.stored_hash());
        } else if constexpr (std::is_same_v<V, V2>) {
            m.insert_or_assign(K(k), v);
        } else {
            m.insert_or_assign(K(k), V(v));
        }
    }
}

// d.setdefault(key, default) -> V& into the map (CPython returns the stored
// object; the borrow makes `d.setdefault(k, []).append(x)` reach the dict).
// Unlike its siblings this one STORES the default, so it converts the
// default to V only on the miss path and moves it into the node; a
// reference-type or owned-`str` default arrives as the caller's copy
// (`Own[T]`), made before the call whether or not it is stored. V is
// deduced from the map, so a default in borrow form (a `str` view, a
// `bytes` span) reaches it like any other.
template<typename K, typename V, typename KeyArg, typename DefArg>
V& dict_setdefault(ordered_map<K, V>& m, const KeyArg& key, DefArg&& def) {
    TPY_DICT_DEFAULT_ASSERT(V, DefArg);
    auto it = m.find(key);
    if (it != m.items_end()) return (*it).second;
    // Only the MISS path stores, so only it builds the key and converts
    // the value.
    K k(key);
    m.insert_or_assign(k, V(std::forward<DefArg>(def)));
    return (*m.find(k)).second;
}

// A header-only runtime leaks no macro into the generated TU: a TPy
// function of this name called with two arguments would otherwise expand it.
#undef TPY_DICT_DEFAULT_ASSERT

// -- Views (zero-allocation wrappers for keys/values/items iteration) -------

namespace detail {
// The map a dict view points at: read-only when either element type is the
// readonly form (TPy renders `dict_keys[readonly[K], V]` as
// `dict_keys_view<const K, V>`), so a mutable dict's view lends mutable keys
// and values and a readonly receiver's view lends them read-only.
template<typename K, typename V>
using dict_view_map_t = std::conditional_t<
    std::is_const_v<K> || std::is_const_v<V>,
    const ordered_map<std::remove_const_t<K>, std::remove_const_t<V>>,
    ordered_map<std::remove_const_t<K>, std::remove_const_t<V>>>;
}  // namespace detail

template<typename K, typename V>
struct dict_keys_view {
    detail::dict_view_map_t<K, V>* map_ = nullptr;

    dict_keys_view() = default;
    dict_keys_view(detail::dict_view_map_t<K, V>* m) : map_(m) {}
    // Another spelling of the same view whose map converts (a mutable map's
    // view read as a readonly one, or a value type spelled `const`).
    template<typename K2, typename V2>
        requires (!std::same_as<dict_keys_view<K2, V2>, dict_keys_view>
                  && std::convertible_to<detail::dict_view_map_t<K2, V2>*,
                                         detail::dict_view_map_t<K, V>*>)
    dict_keys_view(const dict_keys_view<K2, V2>& o) : map_(o.map_) {}
    auto begin() const { return map_->begin(); }
    auto end() const { return map_->end(); }
    int32_t size() const { return map_->size(); }
    bool empty() const { return map_->empty(); }
    // Forward the key generically so the map's contains overload set
    // applies (incl. the wider-integer key arm: out-of-range -> False).
    template<typename KeyArg>
    bool contains(const KeyArg& key) const { return map_->contains(key); }

    auto __iter__() const {
        return native_iterator<decltype(begin()), K>{begin(), end()};
    }
};

// Views alias the map so element mutation reaches the dict (CPython
// `for v in d.values(): v.append(...)` semantics).

template<typename K, typename V>
struct dict_values_view {
    detail::dict_view_map_t<K, V>* map_ = nullptr;

    dict_values_view() = default;
    dict_values_view(detail::dict_view_map_t<K, V>* m) : map_(m) {}
    // Another spelling of the same view whose map converts (a mutable map's
    // view read as a readonly one, or a value type spelled `const`).
    template<typename K2, typename V2>
        requires (!std::same_as<dict_values_view<K2, V2>, dict_values_view>
                  && std::convertible_to<detail::dict_view_map_t<K2, V2>*,
                                         detail::dict_view_map_t<K, V>*>)
    dict_values_view(const dict_values_view<K2, V2>& o) : map_(o.map_) {}
    auto begin() const { return map_->values_begin(); }
    auto end() const { return map_->values_end(); }
    int32_t size() const { return map_->size(); }
    bool empty() const { return map_->empty(); }
    // Python's `in` over a sequence (seq_contains): by value across integer
    // types, never `==`'s usual arithmetic conversions.
    template<typename ValArg>
        requires requires(const V& v, const ValArg& a) {
            { v == a } -> std::convertible_to<bool>;
        }
    bool contains(const ValArg& value) const { return seq_contains(*this, value); }

    auto __iter__() const {
        return native_iterator<decltype(begin()), V>{begin(), end()};
    }
};

template<typename K, typename V>
struct dict_items_view {
    detail::dict_view_map_t<K, V>* map_ = nullptr;

    dict_items_view() = default;
    dict_items_view(detail::dict_view_map_t<K, V>* m) : map_(m) {}
    // Another spelling of the same view whose map converts (a mutable map's
    // view read as a readonly one, or a value type spelled `const`).
    template<typename K2, typename V2>
        requires (!std::same_as<dict_items_view<K2, V2>, dict_items_view>
                  && std::convertible_to<detail::dict_view_map_t<K2, V2>*,
                                         detail::dict_view_map_t<K, V>*>)
    dict_items_view(const dict_items_view<K2, V2>& o) : map_(o.map_) {}
    auto begin() const { return map_->tuple_items_begin(); }
    auto end() const { return map_->tuple_items_end(); }
    int32_t size() const { return map_->size(); }
    bool empty() const { return map_->empty(); }
    bool contains(const std::tuple<std::remove_const_t<K>, std::remove_const_t<V>>& item) const {
        return std::find(begin(), end(), item) != end();
    }

    auto __iter__() const {
        return native_iterator<decltype(begin()), std::tuple<K, V>>{begin(), end()};
    }
};

// All three views are value types (a view is copied, not aliased, at a generic
// slot) but each holds a pointer into a dict it does not own and may not have
// exclusive access to -- so neither Send nor Sync, whatever the element is.
// One row per family covers its readonly (`const`) forms too.
template<typename K, typename V> struct is_value_type<dict_keys_view<K, V>> : std::true_type {};
template<typename K, typename V> struct is_value_type<dict_values_view<K, V>> : std::true_type {};
template<typename K, typename V> struct is_value_type<dict_items_view<K, V>> : std::true_type {};
template<typename K, typename V> struct is_send<dict_keys_view<K, V>> : std::false_type {};
template<typename K, typename V> struct is_send<dict_values_view<K, V>> : std::false_type {};
template<typename K, typename V> struct is_send<dict_items_view<K, V>> : std::false_type {};
template<typename K, typename V> struct is_sync<dict_keys_view<K, V>> : std::false_type {};
template<typename K, typename V> struct is_sync<dict_values_view<K, V>> : std::false_type {};
template<typename K, typename V> struct is_sync<dict_items_view<K, V>> : std::false_type {};

template<typename K, typename V>
dict_keys_view<K, V> dict_keys(ordered_map<K, V>& m) { return {&m}; }
template<typename K, typename V>
dict_keys_view<const K, V> dict_keys(const ordered_map<K, V>& m) { return {&m}; }
template<typename K, typename V>
dict_values_view<K, V> dict_values(ordered_map<K, V>& m) { return {&m}; }
template<typename K, typename V>
dict_values_view<K, const V> dict_values(const ordered_map<K, V>& m) { return {&m}; }
template<typename K, typename V>
dict_items_view<K, V> dict_items(ordered_map<K, V>& m) { return {&m}; }
template<typename K, typename V>
dict_items_view<const K, const V> dict_items(const ordered_map<K, V>& m) { return {&m}; }

// -- ordered_map::__iter__() definition (deferred -- needs native_iterator) -

template<typename K, typename V>
auto ordered_map<K, V>::__iter__() {
    return native_iterator<iterator, K>{begin(), end()};
}

template<typename K, typename V>
auto ordered_map<K, V>::__iter__() const {
    return native_iterator<const_iterator, K>{begin(), end()};
}

// -- View __len__ -----------------------------------------------------------

template<typename K, typename V>
int32_t __len__(const dict_keys_view<K, V>& v) { return v.size(); }
template<typename K, typename V>
int32_t __len__(const dict_values_view<K, V>& v) { return v.size(); }
template<typename K, typename V>
int32_t __len__(const dict_items_view<K, V>& v) { return v.size(); }

// -- Printing ---------------------------------------------------------------

namespace detail {
// Forward declaration -- defined in printing.hpp
template <typename T> void print_element(std::ostream& os, const T& elem);
}  // namespace detail

template<typename K, typename V>
struct DictPrinter {
    const ordered_map<K, V>& value;
    explicit DictPrinter(const ordered_map<K, V>& v) : value(v) {}
};

template<typename K, typename V>
std::ostream& operator<<(std::ostream& os, const DictPrinter<K, V>& p) {
    os << '{';
    bool first = true;
    for (auto it = p.value.items_begin(); it != p.value.items_end(); ++it) {
        auto&& [k, v] = *it;
        if (!first) os << ", ";
        first = false;
        detail::print_element(os, k);
        os << ": ";
        detail::print_element(os, v);
    }
    os << '}';
    return os;
}

// Nested container support
namespace detail {
template<typename K, typename V>
void print_element(std::ostream& os, const ordered_map<K, V>& elem) {
    os << DictPrinter<K, V>(elem);
}
}  // namespace detail

// ValuePrinter specialization so dicts inside generic containers print correctly
template<typename K, typename V>
std::ostream& operator<<(std::ostream& os, const ValuePrinter<ordered_map<K, V>>& p) {
    return os << DictPrinter<K, V>(p.value);
}

template<typename K, typename V>
std::string dict_to_str(const ordered_map<K, V>& m) {
    std::ostringstream oss;
    oss << DictPrinter<K, V>(m);
    return oss.str();
}

// `dict.__repr__` (the stub's), as list's in printing.hpp.
template<typename K, typename V>
std::string __str__(const ordered_map<K, V>& m) { return dict_to_str(m); }

template<typename K, typename V>
std::string __repr__(const ordered_map<K, V>& m) { return dict_to_str(m); }

// -- View printing ----------------------------------------------------------

template<typename K, typename V>
std::ostream& operator<<(std::ostream& os, const dict_keys_view<K, V>& v) {
    os << "dict_keys([";
    bool first = true;
    for (auto it = v.begin(); it != v.end(); ++it) {
        if (!first) os << ", ";
        first = false;
        detail::print_element(os, *it);
    }
    return os << "])";
}

template<typename K, typename V>
std::ostream& operator<<(std::ostream& os, const dict_values_view<K, V>& v) {
    os << "dict_values([";
    bool first = true;
    for (auto it = v.begin(); it != v.end(); ++it) {
        if (!first) os << ", ";
        first = false;
        detail::print_element(os, *it);
    }
    return os << "])";
}

template<typename K, typename V>
std::ostream& operator<<(std::ostream& os, const dict_items_view<K, V>& v) {
    os << "dict_items([";
    bool first = true;
    for (auto it = v.begin(); it != v.end(); ++it) {
        if (!first) os << ", ";
        first = false;
        auto&& [k, val] = *it;
        os << '(';
        detail::print_element(os, k);
        os << ", ";
        detail::print_element(os, val);
        os << ')';
    }
    return os << "])";
}

// `container_ne` (container_ops.hpp) for a dict.
template<typename K, typename V>
bool container_ne(const ordered_map<K, V>& a, const ordered_map<K, V>& b) {
    return !(a == b);
}

}  // namespace tpy


// A dict view points at a map it does not own: its elements outlive the
// view, which is what the standard's borrowed-range customization point
// states, and what an owning combinator over a view reads to keep lending
// (never moving) the map's elements.
template<typename K, typename V>
inline constexpr bool std::ranges::enable_borrowed_range<tpy::dict_keys_view<K, V>> = true;
template<typename K, typename V>
inline constexpr bool std::ranges::enable_borrowed_range<tpy::dict_values_view<K, V>> = true;
template<typename K, typename V>
inline constexpr bool std::ranges::enable_borrowed_range<tpy::dict_items_view<K, V>> = true;
