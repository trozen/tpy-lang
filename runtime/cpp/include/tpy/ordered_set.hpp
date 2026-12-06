/**
 * TurboPython Runtime - Ordered Set
 *
 * Hash set that preserves insertion order (matching Python's set implementation).
 * An intrusive doubly-linked list of nodes owns the elements in insertion
 * order; a `node_index` (node_index.hpp) finds a node by value.
 */

#pragma once

#include <concepts>
#include <cstdint>
#include <expected>
#include <functional>
#include <initializer_list>
#include <type_traits>
#include <utility>

#include "core.hpp"
#include "lookup_key.hpp"
#include "node_index.hpp"
#include "own_iter.hpp"

namespace tpy {

template<typename T>
class ordered_set {
    struct Node {
        T value;
        // The element's hash when it was inserted (CPython's entry hash).
        std::size_t hash = 0;
        Node* prev = nullptr;
        Node* next = nullptr;

        template<typename U>
        explicit Node(U&& v) : value(std::forward<U>(v)) {}

        const T& index_key() const { return value; }
    };

public:
    // -- Iterator (insertion order) ------------------------------------------

    template<bool IsConst>
    class iterator_impl {
        friend class ordered_set;
        using NodePtr = std::conditional_t<IsConst, const Node*, Node*>;
        NodePtr node_;

        explicit iterator_impl(NodePtr n) : node_(n) {}

    public:
        iterator_impl() : node_(nullptr) {}

        using iterator_category = std::forward_iterator_tag;
        using difference_type = std::ptrdiff_t;
        using value_type = T;
        // A mutable set lends its elements mutably, as CPython does (see
        // ordered_map's key iterator).
        using reference = std::conditional_t<IsConst, const T&, T&>;

        reference operator*() const { return node_->value; }

        // The element's hash when it was inserted: an operation consulting
        // another set looks the element up by it, as CPython does.
        std::size_t stored_hash() const { return node_->hash; }

        iterator_impl& operator++() { node_ = node_->next; return *this; }
        iterator_impl operator++(int) { auto tmp = *this; node_ = node_->next; return tmp; }

        bool operator==(const iterator_impl& o) const { return node_ == o.node_; }
        bool operator!=(const iterator_impl& o) const { return node_ != o.node_; }
    };

    using iterator = iterator_impl<false>;
    using const_iterator = iterator_impl<true>;

    // -- Construction --------------------------------------------------------

    ordered_set() = default;

    ordered_set(std::initializer_list<T> init) {
        try {
            for (auto& v : init) {
                insert(v);
            }
        } catch (...) {
            clear();
            throw;
        }
    }

    ordered_set(const ordered_set& other) {
        copy_from(other);
    }

    ordered_set(ordered_set&& other) noexcept
        : index_(std::move(other.index_))
        , head_(other.head_)
        , tail_(other.tail_)
    {
        other.index_.clear();
        other.head_ = nullptr;
        other.tail_ = nullptr;
    }

    ordered_set& operator=(const ordered_set& other) {
        if (this != &other) {
            ordered_set copy(other);
            *this = std::move(copy);
        }
        return *this;
    }

    ordered_set& operator=(ordered_set&& other) noexcept {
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

    ~ordered_set() {
        clear();
    }

    // -- Capacity ------------------------------------------------------------

    int32_t size() const { return static_cast<int32_t>(index_.size()); }
    bool empty() const { return index_.empty(); }

    // -- Modifiers -----------------------------------------------------------

    bool insert(const T& value) {
        std::size_t h = key_hash_value(value);
        if (index_.find(h, value) != nullptr) return false;
        add_node(new Node(value), h);
        return true;
    }

    bool insert(T&& value) {
        std::size_t h = key_hash_value(value);
        if (index_.find(h, value) != nullptr) return false;
        add_node(new Node(std::move(value)), h);
        return true;
    }

    bool erase(const T& value) {
        return erase_node(index_.find(key_hash_value(value), value));
    }

    // By the node, never by its value: the element may have changed since
    // it was inserted.
    template<bool IsConst>
    void erase(iterator_impl<IsConst> pos) {
        erase_node(const_cast<Node*>(pos.node_));
    }

    // An element another set holds, with the hash that set stored for it
    // (`stored_hash`): set algebra between sets never rehashes an element.
    template<typename U>
        requires std::same_as<std::remove_cvref_t<U>, T>
    bool insert_entry(U&& value, std::size_t hash) {
        if (index_.find(hash, value) != nullptr) return false;
        add_node(new Node(std::forward<U>(value)), hash);
        return true;
    }

    // An element of another set appended without a lookup: CPython merges a
    // set into an empty one (`set(s)`, `set().update(s)`) entry by entry
    // without comparing, so elements made equal while stored all stay.
    template<typename U>
        requires std::same_as<std::remove_cvref_t<U>, T>
    void append_entry(U&& value, std::size_t hash) {
        add_node(new Node(std::forward<U>(value)), hash);
    }

    bool erase_entry(const T& value, std::size_t hash) {
        return erase_node(index_.find(hash, value));
    }

    bool contains_entry(const T& value, std::size_t hash) const {
        return index_.find(hash, value) != nullptr;
    }

    // `s.discard(k)` / `s.remove(k)` with the key in its read form: the
    // element is found by comparison, never by construction.
    template<typename U>
        requires lookup_key_for<T, U>
    bool erase(const U& value) {
        return erase_node(index_.find(key_hash_value(value), value));
    }

    template<typename U>
        requires (std_integer<T> && std_integer<U> && !std::same_as<T, U>)
    bool erase(const U& value) {
        return std::in_range<T>(value) && erase(static_cast<T>(value));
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

    // -- Lookup --------------------------------------------------------------

    bool contains(const T& value) const {
        return index_.find(key_hash_value(value), value) != nullptr;
    }

    // Heterogeneous key (e.g. a std::string_view against a std::string
    // set). The const T& overload above wins for an exact T, so this fires
    // only for another type (string_view -> string is explicit, so the
    // non-template overload can't take a view key). A key whose hash
    // domain is the stored type's is answered directly; anything else is
    // only CONVERTIBLE, and building the T is the only way to compare it.
    template<typename ValArg>
        requires (lookup_key_for<T, ValArg>
                  || requires(const ValArg& v) { T(v); })
    bool contains(const ValArg& value) const {
        if constexpr (lookup_key_for<T, ValArg>) {
            return index_.find(key_hash_value(value), value) != nullptr;
        } else if constexpr (std_integer<T> && std_integer<ValArg>) {
            // Out of T's range is absent; converting would wrap onto a
            // stored element (int8_t(300) == 44).
            return std::in_range<T>(value) && contains(static_cast<T>(value));
        } else {
            return contains(T(value));
        }
    }

    // A wider-than-T integer key (a BigInt against a fixed-int set):
    // membership is a value question, so a key outside T's range is
    // simply absent (False), never a range panic -- matching CPython.
    template<typename ValArg>
        requires (std::is_integral_v<T>
                  && !requires(const ValArg& v) { T(v); }
                  && requires(const ValArg& v, T& out) {
                         { v.template to_fixed_try<T>(out) } -> std::convertible_to<bool>;
                     })
    bool contains(const ValArg& value) const {
        T narrowed;
        return value.template to_fixed_try<T>(narrowed) && contains(narrowed);
    }

    // -- Iteration (insertion order) -----------------------------------------

    iterator begin() { return iterator(head_); }
    iterator end() { return iterator(nullptr); }
    const_iterator begin() const { return const_iterator(head_); }
    const_iterator end() const { return const_iterator(nullptr); }

    // -- Python __iter__() support -------------------------------------------

    // Defined in set_ops.hpp (needs native_iterator template)
    inline auto __iter__();
    inline auto __iter__() const;

    // -- Comparison (order-independent, matching Python) ---------------------

    bool operator==(const ordered_set& other) const {
        return index_.size() == other.index_.size() && *this <= other;
    }

    bool operator!=(const ordered_set& other) const {
        return !(*this == other);
    }

    // Python set comparison: <= means subset, < means strict subset, etc.
    bool operator<=(const ordered_set& other) const {
        if (index_.size() > other.index_.size()) return false;
        for (auto* n = head_; n != nullptr; n = n->next) {
            // Probed with the stored hash, as CPython's set comparison does.
            if (other.index_.find(n->hash, n->value) == nullptr) return false;
        }
        return true;
    }

    bool operator<(const ordered_set& other) const {
        return index_.size() < other.index_.size() && *this <= other;
    }

    bool operator>=(const ordered_set& other) const {
        return other <= *this;
    }

    bool operator>(const ordered_set& other) const {
        return other < *this;
    }

    // -- Front access (for pop) ----------------------------------------------

    const T& front() const { return head_->value; }

    // By the node, never by its value: the element may have changed since
    // it was inserted.
    void pop_front() {
        erase_node(head_);
    }

private:
    // Indexes and links a new node whose value was found absent under `hash`.
    void add_node(Node* node, std::size_t hash) {
        node->hash = hash;
        try {
            index_.insert(node);
        } catch (...) {
            delete node;
            throw;
        }
        link_back(node);
    }

    // Every source node in order, each with its stored hash: the copy hashes
    // nothing and compares nothing, as CPython's set copy.
    void copy_from(const ordered_set& other) {
        index_.reserve(other.index_.size());
        try {
            for (auto* n = other.head_; n != nullptr; n = n->next) {
                append_entry(n->value, n->hash);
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

    template<typename> friend struct OwnIterSet;

    // `key_hash_value` puts every spelling of one value in one hash domain,
    // which is what lets a read-form key find a stored element.
    detail::node_index<Node, T> index_;
    Node* head_ = nullptr;
    Node* tail_ = nullptr;
};

// Construct an ordered_set from move-only T types. Mirrors make_vector /
// make_ordered_map: the initializer_list ctor stores elements as const,
// forcing a copy of T -- this helper forwards each element into insert
// so move-only values work in set literals once sema permits them.
template<typename T, typename... Args>
ordered_set<T> make_ordered_set(Args&&... args) {
    ordered_set<T> s;
    (s.insert(std::forward<Args>(args)), ...);
    return s;
}

// ---------------------------------------------------------------------------
// OwnIterSet -- drain iterator for ordered_set
//
// Owns a moved ordered_set and yields elements by move. O(1) construction
// (hash table move is pointer swap). Implements both C++ range (begin/end
// with move iterators) and the TurboPython Iterator protocol (__next__).
// ---------------------------------------------------------------------------

template<typename T>
struct OwnIterSet {
    ordered_set<T> data;
    typename ordered_set<T>::Node* pos;
    // The elements not yet taken by __next__().
    std::size_t left;
    explicit OwnIterSet(ordered_set<T>&& s)
        : data(std::move(s)), pos(data.head_), left(static_cast<std::size_t>(data.size())) {}

    OwnIterSet(const OwnIterSet&) = delete;
    OwnIterSet& operator=(const OwnIterSet&) = delete;
    OwnIterSet(OwnIterSet&&) = default;
    OwnIterSet& operator=(OwnIterSet&&) = default;

    // Move iterator: walks linked-list nodes, yields T&& (moved values).
    // Single-pass: each dereference moves the value out of the node.
    struct move_iter {
        using Node = typename ordered_set<T>::Node;
        Node* node_;

        using iterator_category = std::input_iterator_tag;
        using value_type = T;
        using difference_type = std::ptrdiff_t;
        using reference = T&&;

        move_iter() : node_(nullptr) {}
        explicit move_iter(Node* n) : node_(n) {}

        T&& operator*() const { return std::move(node_->value); }
        move_iter& operator++() { node_ = node_->next; return *this; }
        move_iter operator++(int) { auto tmp = *this; ++*this; return tmp; }
        bool operator==(const move_iter& o) const { return node_ == o.node_; }
        bool operator!=(const move_iter& o) const { return node_ != o.node_; }
    };

    // NativeIterable: range-based iteration with move semantics.
    // begin() starts at the stored position and a range traversal never
    // advances it; only __next__ does. So a traversal after a range one
    // reads the elements that one moved out
    // (BUGS.md#own-iter-drain-reuse-moved-from).
    move_iter begin() { return move_iter(pos); }
    move_iter end()   { return move_iter(nullptr); }

    std::size_t size() const { return left; }

    // TPy Iterator protocol
    std::expected<T, StopIteration> __next__() {
        if (pos == nullptr) return tpy::make_unexpected(StopIteration{});
        // Moved straight into the result: a named local would move twice.
        auto* node = pos;
        pos = pos->next;
        --left;
        return std::move(node->value);
    }

    OwnIterSet& __iter__() { return *this; }

    friend std::ostream& operator<<(std::ostream& os, const OwnIterSet&) {
        return os << "<own_iter_set>";
    }
};

template<typename T> struct own_iter_of<ordered_set<T>> { using type = OwnIterSet<T>; };

template<typename T> struct sized_consumer<OwnIterSet<T>> : std::true_type {};

}  // namespace tpy
