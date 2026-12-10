#pragma once
#include <cstddef>
#include <cstdint>
#include <vector>

namespace nb {
struct Item {
    int32_t n_;
    explicit Item(int32_t n) : n_(n) {}
};

// A nullable element lookup: the pointer a borrowed `Item | None` is.
struct Bag {
    std::vector<Item> items{Item(1), Item(2)};
    Item* find(int32_t i) {
        return (i >= 0 && static_cast<std::size_t>(i) < items.size())
            ? &items[static_cast<std::size_t>(i)] : nullptr;
    }
    const Item* find(int32_t i) const {
        return (i >= 0 && static_cast<std::size_t>(i) < items.size())
            ? &items[static_cast<std::size_t>(i)] : nullptr;
    }
    int32_t n_at(int32_t i) const { return items[static_cast<std::size_t>(i)].n_; }
};
}
