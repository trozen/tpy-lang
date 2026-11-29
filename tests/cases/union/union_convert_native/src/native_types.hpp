#pragma once
#include <variant>
#include <vector>
// A native value type whose C++ type is itself a pointer.
using Handle = int*;

inline int handle_value(Handle h) { return h == nullptr ? -1 : *h; }

// A native value type overloading unary `operator&`: only std::addressof
// yields its address.
struct Amp {
    Amp() : v(0) {}
    explicit Amp(int x) : v(x) {}
    int v;
    Amp* operator&() { return nullptr; }
    const Amp* operator&() const { return nullptr; }
};

inline int amp_value(const Amp& a) { return a.v; }

// Copyable but not movable: a union holding it is copied, never moved out.
struct PinnedValue {
    PinnedValue() = default;
    PinnedValue(const PinnedValue&) = default;
    PinnedValue(PinnedValue&&) = delete;
};

// A reference type that cannot move.
struct Stuck {
    int v = 0;
    Stuck() = default;
    Stuck(const Stuck&) = default;
    Stuck(Stuck&&) = delete;
    Stuck& operator=(const Stuck&) = default;
};

// A second reference type that cannot move.
struct Latch {
    int v = 0;
    Latch() = default;
    Latch(const Latch&) = default;
    Latch(Latch&&) = delete;
    Latch& operator=(const Latch&) = default;
};

// A buffer-holding value type counting its copies.
inline int tally_copies = 0;
struct Tally {
    std::vector<int> items;
    explicit Tally(int n = 0) : items(1, n) {}
    Tally(const Tally& a) : items(a.items) { ++tally_copies; }
    Tally(Tally&&) noexcept = default;
    Tally& operator=(const Tally&) = default;
    Tally& operator=(Tally&&) noexcept = default;
};
inline int tally_value(const Tally& t) { return t.items[0]; }
inline int take_tally_copies() { int n = tally_copies; tally_copies = 0; return n; }

namespace sdk {
struct Item {
    int n;
    explicit Item(int value = 0) : n(value) {}
};

// Found by argument-dependent lookup for any std::variant holding an sdk
// type: only std::addressof takes such a union's address.
template<class... Alts>
void operator&(const std::variant<Alts...>&) = delete;

// Names the runtime's internal conversion helper: an unqualified call to it
// would find these by argument-dependent lookup and read another object.
template<class Step> const Item* uc_value(Item&) {
    static const Item other(99);
    return &other;
}
template<class Step> const Item* uc_value(const Item&) {
    static const Item other(99);
    return &other;
}
}  // namespace sdk

inline int item_value(const sdk::Item& i) { return i.n; }
