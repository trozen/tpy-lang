/**
 * TurboPython Runtime - Ordered Map
 *
 * Hash map that preserves insertion order (matching Python 3.7+ dict semantics).
 * An intrusive doubly-linked list of nodes owns the entries in insertion
 * order; a `node_index` (node_index.hpp) finds a node by key.
 *
 * Default iteration yields keys only (matching Python's `for k in d`).
 * Use items_begin()/items_end() for key-value pair iteration.
 */

#pragma once

#include <concepts>
#include <cstdint>
#include <expected>
#include <functional>
#include <initializer_list>
#include <tuple>
#include <type_traits>
#include <utility>

#include "core.hpp"
#include "lookup_key.hpp"
#include "node_index.hpp"
#include "own_iter.hpp"

namespace tpy {

template<typename K, typename V>
class ordered_map {
    struct Node {
        K key;
        V value;
        // The key's hash when it was inserted (CPython's `me_hash`).
        std::size_t hash = 0;
        Node* prev = nullptr;
        Node* next = nullptr;

        template<typename KK, typename VV>
        Node(KK&& k, VV&& v)
            : key(std::forward<KK>(k)), value(std::forward<VV>(v)) {}

        const K& index_key() const { return key; }
    };

public:
    // -- Key iterator (default -- matches Python's `for k in d`) ------------

    template<bool IsConst>
    class key_iterator_impl {
        friend class ordered_map;
        using NodePtr = std::conditional_t<IsConst, const Node*, Node*>;
        NodePtr node_;

        explicit key_iterator_impl(NodePtr n) : node_(n) {}

    public:
        // Required by std::forward_iterator (std::default_initializable)
        key_iterator_impl() : node_(nullptr) {}

        using iterator_category = std::forward_iterator_tag;
        using difference_type = std::ptrdiff_t;
        using value_type = K;
        // A mutable map lends its keys mutably, as CPython does: the index
        // keys on the node and its insertion hash, never on a key copy, so
        // a write through the key cannot leave the index stale.
        using reference = std::conditional_t<IsConst, const K&, K&>;

        reference operator*() const { return node_->key; }

        key_iterator_impl& operator++() { node_ = node_->next; return *this; }
        key_iterator_impl operator++(int) { auto tmp = *this; node_ = node_->next; return tmp; }

        bool operator==(const key_iterator_impl& o) const { return node_ == o.node_; }
        bool operator!=(const key_iterator_impl& o) const { return node_ != o.node_; }
    };

    // -- Items iterator (for .items() / internal use) -----------------------

    template<bool IsConst>
    class items_iterator_impl {
        friend class ordered_map;
        using NodePtr = std::conditional_t<IsConst, const Node*, Node*>;
        NodePtr node_;

        explicit items_iterator_impl(NodePtr n) : node_(n) {}

    public:
        using iterator_category = std::forward_iterator_tag;
        using difference_type = std::ptrdiff_t;
        // Proxy pair: references into Node data, returned by value.
        // Safe for range-for with auto&& structured bindings.
        using value_type = std::pair<std::conditional_t<IsConst, const K&, K&>,
            std::conditional_t<IsConst, const V&, V&>>;

        value_type operator*() const { return {node_->key, node_->value}; }

        // The key's hash when it was inserted: an update from another dict
        // looks the key up by it, as CPython does.
        std::size_t stored_hash() const { return node_->hash; }

        items_iterator_impl& operator++() { node_ = node_->next; return *this; }
        items_iterator_impl operator++(int) { auto tmp = *this; node_ = node_->next; return tmp; }

        bool operator==(const items_iterator_impl& o) const { return node_ == o.node_; }
        bool operator!=(const items_iterator_impl& o) const { return node_ != o.node_; }
    };

    // -- Value iterator (for .values()) -------------------------------------

    template<bool IsConst>
    class value_iterator_impl {
        friend class ordered_map;
        using NodePtr = std::conditional_t<IsConst, const Node*, Node*>;
        NodePtr node_;

        explicit value_iterator_impl(NodePtr n) : node_(n) {}

    public:
        // Required by std::forward_iterator (std::default_initializable)
        value_iterator_impl() : node_(nullptr) {}

        using iterator_category = std::forward_iterator_tag;
        using difference_type = std::ptrdiff_t;
        using value_type = V;
        using reference = std::conditional_t<IsConst, const V&, V&>;

        reference operator*() const { return node_->value; }

        value_iterator_impl& operator++() { node_ = node_->next; return *this; }
        value_iterator_impl operator++(int) { auto tmp = *this; node_ = node_->next; return tmp; }

        bool operator==(const value_iterator_impl& o) const { return node_ == o.node_; }
        bool operator!=(const value_iterator_impl& o) const { return node_ != o.node_; }
    };

    // -- Tuple-items iterator (yields tuples of refs for tuple unpacking) ---

    template<bool IsConst>
    class tuple_items_iterator_impl {
        friend class ordered_map;
        using NodePtr = std::conditional_t<IsConst, const Node*, Node*>;
        NodePtr node_;

        explicit tuple_items_iterator_impl(NodePtr n) : node_(n) {}

    public:
        // Required by std::forward_iterator (std::default_initializable)
        tuple_items_iterator_impl() : node_(nullptr) {}

        using iterator_category = std::forward_iterator_tag;
        using difference_type = std::ptrdiff_t;
        // Proxy reference tuple (C++23 zip_view shape): elements reference
        // the node so consumers alias the stored value (CPython `for k, v
        // in d.items()` mutation semantics) instead of receiving a copy.
        using value_type = std::tuple<K, V>;
        using reference = std::tuple<std::conditional_t<IsConst, const K&, K&>,
            std::conditional_t<IsConst, const V&, V&>>;

        reference operator*() const { return {node_->key, node_->value}; }

        tuple_items_iterator_impl& operator++() { node_ = node_->next; return *this; }
        tuple_items_iterator_impl operator++(int) { auto tmp = *this; node_ = node_->next; return tmp; }

        bool operator==(const tuple_items_iterator_impl& o) const { return node_ == o.node_; }
        bool operator!=(const tuple_items_iterator_impl& o) const { return node_ != o.node_; }
    };

    using iterator = key_iterator_impl<false>;
    using const_iterator = key_iterator_impl<true>;
    using items_iterator = items_iterator_impl<false>;
    using const_items_iterator = items_iterator_impl<true>;
    using value_iterator = value_iterator_impl<false>;
    using const_value_iterator = value_iterator_impl<true>;
    using tuple_items_iterator = tuple_items_iterator_impl<false>;
    using const_tuple_items_iterator = tuple_items_iterator_impl<true>;

    // -- Construction -------------------------------------------------------

    ordered_map() = default;

    ordered_map(std::initializer_list<std::tuple<K, V>> init) {
        try {
            for (auto& t : init) {
                insert_or_assign(std::get<0>(t), std::get<1>(t));
            }
        } catch (...) {
            clear();
            throw;
        }
    }

    ordered_map(const ordered_map& other) {
        copy_from(other);
    }

    ordered_map(ordered_map&& other) noexcept
        : index_(std::move(other.index_))
        , head_(other.head_)
        , tail_(other.tail_)
    {
        other.index_.clear();
        other.head_ = nullptr;
        other.tail_ = nullptr;
    }

    ordered_map& operator=(const ordered_map& other) {
        if (this != &other) {
            ordered_map copy(other);
            *this = std::move(copy);
        }
        return *this;
    }

    ordered_map& operator=(ordered_map&& other) noexcept {
        if (this != &other) {
            clear();
            index_ = std::move(other.index_);
            head_ = other.head_;
            tail_ = other.tail_;
            other.index_.clear();
            other.head_ = nullptr;
            other.tail_ = nullptr;
        }
        return *this;
    }

    ~ordered_map() {
        clear();
    }

    // -- Element access -----------------------------------------------------

    // Inserts V{} on missing key (std::map semantics, NOT Python semantics).
    // Not used by generated code; provided for standalone C++ use.
    V& operator[](const K& key) {
        auto found = locate(key);
        if (found.node != nullptr) return found.node->value;
        return add_node(new Node(key, V{}), found)->value;
    }

    // -- Capacity -----------------------------------------------------------

    int32_t size() const { return static_cast<int32_t>(index_.size()); }
    bool empty() const { return index_.empty(); }

    // -- Modifiers ----------------------------------------------------------

    template<typename KK, typename VV>
    void insert_or_assign(KK&& key, VV&& value) {
        auto found = locate(key);
        if (found.node != nullptr) {
            found.node->value = std::forward<VV>(value);
            return;
        }
        add_node(new Node(std::forward<KK>(key), std::forward<VV>(value)), found);
    }

    // A key another dict holds, with the hash that dict stored for it
    // (`stored_hash`): an update from a dict never rehashes a key.
    template<typename VV>
    void insert_or_assign_entry(const K& key, VV&& value, std::size_t hash) {
        Node* node = index_.find(hash, key);
        if (node != nullptr) {
            node->value = std::forward<VV>(value);
            return;
        }
        add_node(new Node(key, std::forward<VV>(value)), Located{nullptr, hash, true});
    }

    // A key of another dict appended without a lookup: CPython builds a
    // dict from a dict entry by entry without comparing, so keys made equal
    // while stored all stay.
    template<typename VV>
    void append_entry(const K& key, VV&& value, std::size_t hash) {
        add_node(new Node(key, std::forward<VV>(value)), Located{nullptr, hash, true});
    }

    bool erase(const K& key) {
        return erase_node(table_find(key));
    }

    // `del d[k]` / `d.pop(k)` with the key in its read form: the entry is
    // found by comparison, never by constructing the key it removes.
    template<typename KeyArg>
        requires (lookup_key_for<K, KeyArg> || requires(const KeyArg& k) { K(k); })
    bool erase(const KeyArg& key) {
        return erase_node(table_find(key));
    }

    // By the node, never by its key: the key may have changed since it was
    // inserted.
    void erase(items_iterator pos) {
        erase_node(pos.node_);
    }

    void clear() {
        auto* n = head_;
        while (n != nullptr) {
            auto* next = n->next;
            delete n;
            n = next;
        }
        index_.clear();
        head_ = nullptr;
        tail_ = nullptr;
    }

    // -- Lookup -------------------------------------------------------------

    bool contains(const K& key) const {
        return table_find(key) != nullptr;
    }

    // Heterogeneous key (a std::string_view or a bare literal against a
    // std::string-keyed dict). The const K& overload above wins for an exact
    // K, so this fires only for another type -- string_view -> string is
    // explicit, so the non-template overload cannot take a view key.
    template<typename KeyArg>
        requires (lookup_key_for<K, KeyArg> || requires(const KeyArg& k) { K(k); })
    bool contains(const KeyArg& key) const {
        return table_find(key) != nullptr;
    }

    // A wider-than-K integer key (a BigInt key in `k in d` against a
    // fixed-int-keyed map): membership is a value question, so a key
    // outside K's range is simply absent (False), never a range panic --
    // matching CPython's `2**70 in d`.
    template<typename KeyArg>
        requires (std::is_integral_v<K>
                  && !requires(const KeyArg& k) { K(k); }
                  && requires(const KeyArg& k, K& out) {
                         { k.template to_fixed_try<K>(out) } -> std::convertible_to<bool>;
                     })
    bool contains(const KeyArg& key) const {
        K narrowed;
        return key.template to_fixed_try<K>(narrowed) && contains(narrowed);
    }

    items_iterator find(const K& key) {
        return items_iterator(table_find(key));
    }

    const_items_iterator find(const K& key) const {
        return const_items_iterator(table_find(key));
    }

    // The key form of find(). Every dict read (`d[k]`, `.get`, `.pop`,
    // `.setdefault`'s probe) routes here, so this is where "a lookup on a
    // dict does not build a key" is decided.
    template<typename KeyArg>
        requires (lookup_key_for<K, KeyArg> || requires(const KeyArg& k) { K(k); })
    items_iterator find(const KeyArg& key) {
        return items_iterator(table_find(key));
    }

    template<typename KeyArg>
        requires (lookup_key_for<K, KeyArg> || requires(const KeyArg& k) { K(k); })
    const_items_iterator find(const KeyArg& key) const {
        return const_items_iterator(table_find(key));
    }

    // -- Iteration (insertion order) ----------------------------------------

    // Default: iterate keys (matches Python's `for k in d`)
    iterator begin() { return iterator(head_); }
    iterator end() { return iterator(nullptr); }
    const_iterator begin() const { return const_iterator(head_); }
    const_iterator end() const { return const_iterator(nullptr); }

    // Items: iterate key-value pairs (for .items() and internal use)
    items_iterator items_begin() { return items_iterator(head_); }
    items_iterator items_end() { return items_iterator(nullptr); }
    const_items_iterator items_begin() const { return const_items_iterator(head_); }
    const_items_iterator items_end() const { return const_items_iterator(nullptr); }

    // Values: iterate values only (for .values())
    value_iterator values_begin() { return value_iterator(head_); }
    value_iterator values_end() { return value_iterator(nullptr); }
    const_value_iterator values_begin() const { return const_value_iterator(head_); }
    const_value_iterator values_end() const { return const_value_iterator(nullptr); }

    // Tuple-items: iterate as ref tuples (for Python-style `for k, v in d.items()`)
    tuple_items_iterator tuple_items_begin() { return tuple_items_iterator(head_); }
    tuple_items_iterator tuple_items_end() { return tuple_items_iterator(nullptr); }
    const_tuple_items_iterator tuple_items_begin() const { return const_tuple_items_iterator(head_); }
    const_tuple_items_iterator tuple_items_end() const { return const_tuple_items_iterator(nullptr); }

    // -- Python __iter__() support (returns native_iterator for Iterable[K]) -

    // Defined in dict_ops.hpp (needs native_iterator template)
    inline auto __iter__();
    inline auto __iter__() const;

    // -- Comparison (order-independent, matching Python) --------------------

    bool operator==(const ordered_map& other) const {
        if (index_.size() != other.index_.size()) return false;
        for (auto* n = head_; n != nullptr; n = n->next) {
            // Probed with the stored hash, as CPython's dict comparison does.
            Node* match = other.index_.find(n->hash, n->key);
            if (match == nullptr) return false;
            if (!(n->value == match->value)) return false;
        }
        return true;
    }

    bool operator!=(const ordered_map& other) const {
        return !(*this == other);
    }

private:
    // A lookup's answer, with the hash it probed: an insert on a miss stores
    // that hash instead of hashing the new key again.
    struct Located {
        Node* node;
        std::size_t hash;
        bool hashed;
    };

    // The one probe point for every lookup: a key in the read form is
    // hashed and compared as it is; a key that is only CONVERTIBLE has to
    // become the K it compares against. Nothing above this line builds a
    // key to find one.
    template<typename KeyArg>
    Located locate(const KeyArg& key) const {
        if constexpr (std::same_as<std::remove_cvref_t<KeyArg>, K>
                      || lookup_key_for<K, KeyArg>) {
            std::size_t h = key_hash_value(key);
            return {index_.find(h, key), h, true};
        } else if constexpr (std_integer<K> && std_integer<KeyArg>) {
            // An integer key outside K's range is absent; converting it
            // would wrap onto a stored key (int8_t(300) == 44).
            if (!std::in_range<K>(key)) return {nullptr, 0, false};
            K k = static_cast<K>(key);
            std::size_t h = key_hash_value(k);
            return {index_.find(h, k), h, true};
        } else {
            K k(key);
            std::size_t h = key_hash_value(k);
            return {index_.find(h, k), h, true};
        }
    }

    template<typename KeyArg>
    Node* table_find(const KeyArg& key) const {
        return locate(key).node;
    }

    // Indexes and links a new node whose key `miss` found absent.
    Node* add_node(Node* node, const Located& miss) {
        try {
            node->hash = miss.hashed ? miss.hash : key_hash_value(node->key);
            index_.insert(node);
        } catch (...) {
            delete node;
            throw;
        }
        link_back(node);
        return node;
    }

    // Every source node in order, each with its stored hash: the copy hashes
    // nothing and compares nothing, as CPython's dict copy.
    void copy_from(const ordered_map& other) {
        index_.reserve(other.index_.size());
        try {
            for (auto* n = other.head_; n != nullptr; n = n->next) {
                append_entry(n->key, n->value, n->hash);
            }
        } catch (...) {
            clear();
            throw;
        }
    }

    bool erase_node(Node* node) {
        if (node == nullptr) return false;
        index_.erase(node);
        unlink(node);
        delete node;
        return true;
    }

    void link_back(Node* node) {
        node->prev = tail_;
        node->next = nullptr;
        if (tail_) {
            tail_->next = node;
        } else {
            head_ = node;
        }
        tail_ = node;
    }

    void unlink(Node* node) {
        if (node->prev) {
            node->prev->next = node->next;
        } else {
            head_ = node->next;
        }
        if (node->next) {
            node->next->prev = node->prev;
        } else {
            tail_ = node->prev;
        }
    }

    template<typename, typename> friend struct OwnIterDict;

    detail::node_index<Node, K> index_;
    Node* head_ = nullptr;
    Node* tail_ = nullptr;
};

namespace detail {

template<typename K, typename V>
inline void make_ordered_map_impl(ordered_map<K, V>&) {}

template<typename K, typename V, typename KK, typename VV, typename... Rest>
void make_ordered_map_impl(ordered_map<K, V>& m, KK&& k, VV&& v, Rest&&... rest) {
    m.insert_or_assign(std::forward<KK>(k), std::forward<VV>(v));
    make_ordered_map_impl<K, V>(m, std::forward<Rest>(rest)...);
}

} // namespace detail

// Construct an ordered_map from move-only K or V types. Mirrors make_vector:
// the initializer_list ctor stores elements as const, forcing a copy of V --
// this helper forwards each pair into insert_or_assign so move-only values
// (e.g. Rc[T], Box[T]) and keys work in dict literals.
template<typename K, typename V, typename... Args>
ordered_map<K, V> make_ordered_map(Args&&... args) {
    static_assert(sizeof...(Args) % 2 == 0,
                  "make_ordered_map requires an even number of arguments (key/value pairs)");
    ordered_map<K, V> m;
    detail::make_ordered_map_impl<K, V>(m, std::forward<Args>(args)...);
    return m;
}

// ---------------------------------------------------------------------------
// OwnIterDict -- drain iterator for ordered_map keys
//
// Owns a moved ordered_map and yields keys by move.
// ---------------------------------------------------------------------------

template<typename K, typename V>
struct OwnIterDict {
    ordered_map<K, V> data;
    typename ordered_map<K, V>::Node* pos;
    // The elements not yet taken by __next__().
    std::size_t left;
    explicit OwnIterDict(ordered_map<K, V>&& m)
        : data(std::move(m)), pos(data.head_), left(static_cast<std::size_t>(data.size())) {}

    OwnIterDict(const OwnIterDict&) = delete;
    OwnIterDict& operator=(const OwnIterDict&) = delete;
    OwnIterDict(OwnIterDict&&) = default;
    OwnIterDict& operator=(OwnIterDict&&) = default;

    struct move_iter {
        using Node = typename ordered_map<K, V>::Node;
        Node* node_;

        using iterator_category = std::input_iterator_tag;
        using value_type = K;
        using difference_type = std::ptrdiff_t;
        using reference = K&&;

        move_iter() : node_(nullptr) {}
        explicit move_iter(Node* n) : node_(n) {}

        K&& operator*() const { return std::move(node_->key); }
        move_iter& operator++() { node_ = node_->next; return *this; }
        move_iter operator++(int) { auto tmp = *this; ++*this; return tmp; }
        bool operator==(const move_iter& o) const { return node_ == o.node_; }
        bool operator!=(const move_iter& o) const { return node_ != o.node_; }
    };

    // begin() starts at the stored position and a range traversal never
    // advances it; only __next__ does. So a traversal after a range one
    // reads the elements that one moved out
    // (BUGS.md#own-iter-drain-reuse-moved-from).
    move_iter begin() { return move_iter(pos); }
    move_iter end()   { return move_iter(nullptr); }

    std::size_t size() const { return left; }

    std::expected<K, StopIteration> __next__() {
        if (pos == nullptr) return tpy::make_unexpected(StopIteration{});
        // Moved straight into the result: a named local would move twice.
        auto* node = pos;
        pos = pos->next;
        --left;
        return std::move(node->key);
    }

    OwnIterDict& __iter__() { return *this; }

    friend std::ostream& operator<<(std::ostream& os, const OwnIterDict&) {
        return os << "<own_iter_dict>";
    }
};

template<typename K, typename V> struct own_iter_of<ordered_map<K, V>> {
    using type = OwnIterDict<K, V>;
};

template<typename K, typename V>
struct sized_consumer<OwnIterDict<K, V>> : std::true_type {};

}  // namespace tpy
