/**
 * TurboPython Runtime - Node Index
 *
 * The hash index shared by `ordered_map` and `ordered_set`: CPython's dict
 * "indices" shape. The insertion-order node owns the key; the index is one
 * flat open-addressing array of `{insertion hash, Node*}` entries, so a probe
 * reads the entry array, compares the stored hash, and only then reads the
 * node's LIVE key (`key_eq`, so a read-form key never builds one). Growing
 * reuses the stored hashes, and removing a known node goes by identity. A key
 * mutated while stored therefore behaves as in CPython: lookups by either its
 * old or its new value may miss, but erasing its node never touches freed
 * storage.
 *
 * A node type provides `std::size_t hash` and `index_key()`, the stored key.
 * A scalar key is also copied into its entry (see `inline_key`).
 */

#pragma once

#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <type_traits>
#include <utility>

#include "lookup_key.hpp"

namespace tpy::detail {

// `Key` is spelled by the container rather than read off `Node`: a node's
// value may be incomplete where the index is declared (a recursive value).
template<typename Node, typename Key>
class node_index {

    // A scalar key (a number, bool, char, enum) is a TPy value type: nothing
    // writes it in place, so a copy in the entry always equals the node's key
    // and a hit compares it without reading the node; its hash is recomputed
    // from it (the same value the node stores). Any other key is compared
    // live, in its node, after the stored hash.
    static constexpr bool inline_key = std::is_arithmetic_v<Key> || std::is_enum_v<Key>;

    struct NodeEntry {
        std::size_t stored_hash;
        Node* node;  // null: an empty slot
        std::size_t hash() const noexcept { return stored_hash; }
        template<typename U>
        bool matches(std::size_t h, const U& key) const {
            return stored_hash == h && key_eq(node->index_key(), key);
        }
        static NodeEntry of(Node* n) { return {n->hash, n}; }
    };
    struct InlineEntry {
        Node* node;  // null: an empty slot
        Key k;
        std::size_t hash() const noexcept { return key_hash_value(k); }
        template<typename U>
        bool matches(std::size_t, const U& key) const { return key_eq(k, key); }
        static InlineEntry of(Node* n) { return {n, n->index_key()}; }
    };
    using Entry = std::conditional_t<inline_key, InlineEntry, NodeEntry>;

    std::unique_ptr<Entry[]> slots_;
    std::size_t size_ = 0;
    std::size_t mask_ = 0;  // capacity - 1; capacity is 0 or a power of two
    unsigned shift_ = 64;

    // Multiplicative hashing on the top bits: an integer's `std::hash` is the
    // identity, so the slot must come from a multiple of it. The constant is
    // not the golden-ratio one, which resonates with keys strided by a
    // golden-ratio multiple (half the slots go unused). A run of keys stays a
    // regular run of slots, which keeps an insert of ascending keys local;
    // a full mix would scatter it. Only the slot uses this; the stored hash
    // is the key's own.
    std::size_t home(std::size_t hash) const noexcept {
        return static_cast<std::size_t>(
            (static_cast<std::uint64_t>(hash) * 0x517cc1b727220a95ull) >> shift_);
    }

    std::size_t capacity() const noexcept { return slots_ ? mask_ + 1 : 0; }

    // Places an entry known to be absent; the table has a free slot.
    void place(const Entry& e) noexcept {
        std::size_t i = home(e.hash());
        while (slots_[i].node != nullptr) i = (i + 1) & mask_;
        slots_[i] = e;
    }

    // Allocates first, so a failed allocation leaves the index unchanged.
    void rehash(std::size_t new_cap) {
        std::size_t old_cap = capacity();
        std::unique_ptr<Entry[]> old = std::move(slots_);
        try {
            slots_ = std::make_unique<Entry[]>(new_cap);
        } catch (...) {
            slots_ = std::move(old);
            throw;
        }
        mask_ = new_cap - 1;
        shift_ = 64 - static_cast<unsigned>(std::countr_zero(new_cap));
        for (std::size_t i = 0; i < old_cap; ++i) {
            if (old[i].node != nullptr) place(old[i]);
        }
    }

    // At most three quarters full.
    static std::size_t capacity_for(std::size_t n) noexcept {
        std::size_t cap = 8;
        while (cap * 3 < n * 4) cap *= 2;
        return cap;
    }

public:
    node_index() = default;
    node_index(node_index&& o) noexcept
        : slots_(std::move(o.slots_)), size_(o.size_), mask_(o.mask_), shift_(o.shift_) {
        o.size_ = 0;
        o.mask_ = 0;
        o.shift_ = 64;
    }
    node_index& operator=(node_index&& o) noexcept {
        if (this != &o) {
            slots_ = std::move(o.slots_);
            size_ = std::exchange(o.size_, 0);
            mask_ = std::exchange(o.mask_, 0);
            shift_ = std::exchange(o.shift_, 64u);
        }
        return *this;
    }
    node_index(const node_index&) = delete;
    node_index& operator=(const node_index&) = delete;

    std::size_t size() const noexcept { return size_; }
    bool empty() const noexcept { return size_ == 0; }

    void clear() noexcept {
        slots_.reset();
        size_ = 0;
        mask_ = 0;
        shift_ = 64;
    }

    // Reserving for nothing allocates nothing: an empty copy stays empty.
    void reserve(std::size_t n) {
        if (n == 0) return;
        std::size_t cap = capacity_for(n);
        if (cap > capacity()) rehash(cap);
    }

    // The node whose live key equals `key`, which hashes to `hash`, or null.
    template<typename U>
    Node* find(std::size_t hash, const U& key) const {
        if (!slots_) return nullptr;
        for (std::size_t i = home(hash);; i = (i + 1) & mask_) {
            const Entry& e = slots_[i];
            if (e.node == nullptr) [[unlikely]] return nullptr;
            if (e.matches(hash, key)) [[likely]] return e.node;
        }
    }

    // `node->hash` is already set and no node with an equal key is indexed.
    void insert(Node* node) {
        if ((size_ + 1) * 4 > capacity() * 3) rehash(capacity_for(size_ + 1));
        place(Entry::of(node));
        ++size_;
    }

    // `node` is indexed. Backward-shift deletion keeps every probe run
    // unbroken, so no tombstones accumulate.
    void erase(Node* node) noexcept {
        // An empty index has no slots and `shift_ == 64`, which `home` may
        // not shift by: only an indexed node is erased.
        assert(slots_ != nullptr);
        std::size_t hole = home(node->hash);
        while (slots_[hole].node != node) hole = (hole + 1) & mask_;
        for (std::size_t j = (hole + 1) & mask_; slots_[j].node != nullptr; j = (j + 1) & mask_) {
            std::size_t h = home(slots_[j].hash());
            if (((j - h) & mask_) >= ((j - hole) & mask_)) {
                slots_[hole] = slots_[j];
                hole = j;
            }
        }
        slots_[hole] = Entry{};
        --size_;
    }
};

}  // namespace tpy::detail
