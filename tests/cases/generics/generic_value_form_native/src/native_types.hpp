#pragma once

namespace n {
// One `operator<` per constness: the mutable one answers true, the const one
// false, so the output shows which one a compare picked.
struct Item {
    bool operator<(const Item&) { return true; }
    bool operator<(const Item&) const { return false; }
};
}  // namespace n
