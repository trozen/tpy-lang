/**
 * Construction from an array handed over self-check.
 *
 * `construct<C>` / `set_construct<T>` / `dict_construct<K, V>` over a
 * `std::array` the caller gives up take its elements in place. A wrong
 * overload is invisible in a program's output (the general form gives the
 * same container for more moves), so it is pinned here:
 *
 *   1. No copy; one move per list and set element, two per dict key and value,
 *      for a fresh array and a named one given up. A named array that is lent
 *      is copied and left as it was.
 *   2. Every element kind builds: move-only, without assignment, copy-only,
 *      and the storage forms of the builtin types, containers included.
 *   3. A destination the overload does not fit (an array, a list subclass
 *      without the iterator-pair constructor, another element type) still
 *      builds through the general form.
 *   4. Duplicates, evaluation order and a throwing element or hash behave as
 *      in CPython, and a throw leaks nothing.
 *
 * Exits non-zero on failure; the harness treats output as the assertion.
 */
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

#include "tpy/tpy.hpp"

namespace {

int failures = 0;

void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

struct Tracked {
    static inline int copies = 0;
    static inline int moves = 0;
    static inline int live = 0;
    int v;
    int tag;
    explicit Tracked(int x, int t = 0) : v(x), tag(t) { ++live; }
    Tracked(const Tracked& o) : v(o.v), tag(o.tag) { ++copies; ++live; }
    Tracked(Tracked&& o) noexcept : v(o.v), tag(o.tag) { ++moves; ++live; }
    Tracked& operator=(const Tracked& o) {
        v = o.v;
        tag = o.tag;
        ++copies;
        return *this;
    }
    Tracked& operator=(Tracked&& o) noexcept {
        v = o.v;
        tag = o.tag;
        ++moves;
        return *this;
    }
    ~Tracked() { --live; }
    bool operator==(const Tracked& o) const { return v == o.v; }
};

// Trivially copyable by the standard's definition although it has no copy.
struct MoveOnlyBytes {
    int v;
    explicit MoveOnlyBytes(int x) : v(x) {}
    MoveOnlyBytes(MoveOnlyBytes&&) = default;
    MoveOnlyBytes& operator=(MoveOnlyBytes&&) = default;
    bool operator==(const MoveOnlyBytes&) const = default;
};
static_assert(std::is_trivially_copyable_v<MoveOnlyBytes>
              && !std::is_copy_constructible_v<MoveOnlyBytes>);

struct MoveOnlyText {
    std::string s;
    explicit MoveOnlyText(std::string x) : s(std::move(x)) {}
    MoveOnlyText(MoveOnlyText&&) = default;
    MoveOnlyText& operator=(MoveOnlyText&&) = default;
    bool operator==(const MoveOnlyText&) const = default;
};
static_assert(!std::is_trivially_copyable_v<MoveOnlyText>);

struct ConstInt {
    const int v;
    bool operator==(const ConstInt&) const = default;
};
struct ConstText {
    const std::string s;
    bool operator==(const ConstText&) const = default;
};
static_assert(!std::is_copy_assignable_v<ConstInt> && !std::is_move_assignable_v<ConstInt>);
static_assert(!std::is_copy_assignable_v<ConstText> && !std::is_move_assignable_v<ConstText>);

struct CopyOnly {
    std::string s;
    explicit CopyOnly(std::string x) : s(std::move(x)) {}
    CopyOnly(const CopyOnly&) = default;
    CopyOnly(CopyOnly&&) = delete;
    bool operator==(const CopyOnly& o) const { return s == o.s; }
};

// A copy from a const object runs a conversion of its own. Compilers disagree
// on whether the type is trivially copyable; it is given up either way.
struct Converting {
    int v;
    explicit Converting(int x) : v(x) {}
    Converting(Converting&) = default;
    Converting(Converting&&) = default;
    template<typename U> Converting(const U& o) : v(o.v + 100) {}
};
static_assert(std::is_copy_constructible_v<Converting>);

// The same with a move that runs a conversion of its own.
struct Forwarding {
    int v;
    explicit Forwarding(int x) : v(x) {}
    Forwarding(const Forwarding&) = default;
    template<typename U> Forwarding(U&& o) : v(o.v + 10) {}
};
static_assert(std::is_trivially_copyable_v<Forwarding>
              && std::is_trivially_copy_constructible_v<Forwarding>);

// Which elements are lent as plain bytes and which are given up: the
// containers come out the same either way.
template<typename T>
using given_t = decltype(tpy::given_elements(std::declval<std::array<T, 2>&>()));
static_assert(std::is_same_v<given_t<int32_t>, std::span<const int32_t>>);
static_assert(std::is_same_v<given_t<CopyOnly>, std::span<const CopyOnly>>);
static_assert(!std::is_same_v<given_t<MoveOnlyBytes>, std::span<const MoveOnlyBytes>>);
static_assert(!std::is_same_v<given_t<Converting>, std::span<const Converting>>);
static_assert(!std::is_same_v<given_t<Forwarding>, std::span<const Forwarding>>);

struct ThrowingHash {
    Tracked t;
    explicit ThrowingHash(int x) : t(x) {}
    bool operator==(const ThrowingHash&) const = default;
};

}  // namespace

// A function a user's module declares, found by argument-dependent lookup
// where the runtime does not qualify its own call.
namespace user {
struct X {
    int n;
    bool operator==(const X&) const = default;
};
template<typename T, std::size_t N>
int given_elements(std::array<T, N>&) { return 42; }
}  // namespace user

template<> struct std::hash<Tracked> {
    std::size_t operator()(const Tracked& t) const noexcept { return std::hash<int>{}(t.v); }
};
template<> struct std::hash<MoveOnlyBytes> {
    std::size_t operator()(const MoveOnlyBytes& t) const noexcept { return std::hash<int>{}(t.v); }
};
template<> struct std::hash<MoveOnlyText> {
    std::size_t operator()(const MoveOnlyText& t) const noexcept { return std::hash<std::string>{}(t.s); }
};
template<> struct std::hash<ConstInt> {
    std::size_t operator()(const ConstInt& t) const noexcept { return std::hash<int>{}(t.v); }
};
template<> struct std::hash<ConstText> {
    std::size_t operator()(const ConstText& t) const noexcept { return std::hash<std::string>{}(t.s); }
};
template<> struct std::hash<CopyOnly> {
    std::size_t operator()(const CopyOnly& t) const noexcept { return std::hash<std::string>{}(t.s); }
};
template<> struct std::hash<ThrowingHash> {
    std::size_t operator()(const ThrowingHash& t) const {
        if (t.t.v == 2) throw std::runtime_error("unhashable");
        return std::hash<int>{}(t.t.v);
    }
};
template<> struct std::hash<user::X> {
    std::size_t operator()(const user::X& t) const noexcept { return std::hash<int>{}(t.n); }
};

namespace {

using Vec = std::vector<Tracked>;
using Arr = std::array<Tracked, 2>;
using Pair = std::tuple<Tracked, Tracked>;
using Pairs = std::array<Pair, 2>;

void reset() { Tracked::copies = Tracked::moves = 0; }

void counted(int copies, int moves, const char* what) {
    if (Tracked::copies != copies || Tracked::moves != moves) {
        std::printf("FAIL: %s: %d copies, %d moves (expected %d, %d)\n",
                    what, Tracked::copies, Tracked::moves, copies, moves);
        ++failures;
    }
}

// --- 1. copies and moves ---

void counts_list() {
    reset();
    auto fresh = tpy::construct<Vec>(Arr{Tracked(1), Tracked(2)});
    counted(0, 2, "list of a fresh array");
    check(fresh.size() == 2 && fresh[0].v == 1 && fresh[1].v == 2, "list of a fresh array: elements");

    Arr named{Tracked(3), Tracked(4)};
    reset();
    auto lent = tpy::construct<Vec>(named);
    counted(2, 0, "list of a lent array");
    lent[0].v = 9;
    check(named[0].v == 3, "a lent array stays the caller's");
    reset();
    auto given = tpy::construct<Vec>(std::move(named));
    counted(0, 2, "list of a named array given up");
    check(given.size() == 2 && given[0].v == 3, "list of a named array given up: elements");
}

void counts_set() {
    reset();
    auto fresh = tpy::set_construct<Tracked>(Arr{Tracked(1), Tracked(2)});
    counted(0, 2, "set of a fresh array");
    check(fresh.size() == 2 && fresh.contains(Tracked(2)), "set of a fresh array: elements");

    Arr named{Tracked(3), Tracked(4)};
    reset();
    auto lent = tpy::set_construct<Tracked>(named);
    counted(2, 0, "set of a lent array");
    check(lent.size() == 2 && named[0].v == 3, "a lent array stays the caller's (set)");
    reset();
    auto given = tpy::set_construct<Tracked>(std::move(named));
    counted(0, 2, "set of a named array given up");
    check(given.size() == 2, "set of a named array given up: elements");
}

void counts_dict() {
    // One move brings each key and value into its pair, one into the dict.
    reset();
    auto fresh = tpy::dict_construct<Tracked, Tracked>(
        Pairs{Pair{Tracked(1), Tracked(5)}, Pair{Tracked(2), Tracked(6)}});
    counted(0, 8, "dict of a fresh array");
    check(fresh.size() == 2 && (*fresh.find(Tracked(2))).second.v == 6, "dict of a fresh array: entries");

    Pairs named{Pair{Tracked(3), Tracked(7)}, Pair{Tracked(4), Tracked(8)}};
    reset();
    auto lent = tpy::dict_construct<Tracked, Tracked>(named);
    counted(4, 0, "dict of a lent array");
    check(lent.size() == 2 && std::get<1>(named[0]).v == 7, "a lent array stays the caller's (dict)");
    reset();
    auto given = tpy::dict_construct<Tracked, Tracked>(std::move(named));
    counted(0, 4, "dict of a named array given up");
    check(given.size() == 2, "dict of a named array given up: entries");
}

void counts_nested() {
    reset();
    auto lists = tpy::construct<std::vector<Vec>>(
        std::array<Vec, 1>{tpy::construct<Vec>(Arr{Tracked(1), Tracked(2)})});
    counted(0, 2, "list of lists");
    check(lists.size() == 1 && lists[0].size() == 2, "list of lists: elements");

    reset();
    auto rows = tpy::construct<std::vector<Arr>>(
        std::array<Arr, 1>{Arr{Tracked(1), Tracked(2)}});
    counted(0, 2, "list of arrays");
    check(rows.size() == 1 && rows[0][1].v == 2, "list of arrays: elements");

    reset();
    auto by_key = tpy::dict_construct<int32_t, Arr>(
        std::array<std::tuple<int32_t, Arr>, 1>{
            std::tuple<int32_t, Arr>{1, Arr{Tracked(5), Tracked(6)}}});
    counted(0, 4, "dict of arrays");
    check((*by_key.find(1)).second[1].v == 6, "dict of arrays: entries");
}

// --- 2. element kinds ---

void element_kinds() {
    auto mb = tpy::construct<std::vector<MoveOnlyBytes>>(
        std::array<MoveOnlyBytes, 2>{MoveOnlyBytes(1), MoveOnlyBytes(2)});
    auto mt = tpy::construct<std::vector<MoveOnlyText>>(
        std::array<MoveOnlyText, 2>{MoveOnlyText("a"), MoveOnlyText("b")});
    auto smb = tpy::set_construct<MoveOnlyBytes>(std::array<MoveOnlyBytes, 1>{MoveOnlyBytes(1)});
    auto smt = tpy::set_construct<MoveOnlyText>(std::array<MoveOnlyText, 1>{MoveOnlyText("a")});
    auto dmo = tpy::dict_construct<MoveOnlyText, MoveOnlyBytes>(
        std::array<std::tuple<MoveOnlyText, MoveOnlyBytes>, 1>{
            std::tuple<MoveOnlyText, MoveOnlyBytes>{MoveOnlyText("a"), MoveOnlyBytes(1)}});
    check(mb[1].v == 2 && mt[1].s == "b" && smb.size() == 1 && smt.size() == 1 && dmo.size() == 1,
          "move-only elements");

    auto ci = tpy::construct<std::vector<ConstInt>>(std::array<ConstInt, 2>{ConstInt{1}, ConstInt{2}});
    auto ct = tpy::construct<std::vector<ConstText>>(std::array<ConstText, 1>{ConstText{"q"}});
    auto sci = tpy::set_construct<ConstInt>(std::array<ConstInt, 1>{ConstInt{1}});
    auto sct = tpy::set_construct<ConstText>(std::array<ConstText, 1>{ConstText{"q"}});
    auto dct = tpy::dict_construct<ConstText, int32_t>(
        std::array<std::tuple<ConstText, int32_t>, 1>{
            std::tuple<ConstText, int32_t>{ConstText{"q"}, 1}});
    check(ci[1].v == 2 && ct[0].s == "q" && sci.size() == 1 && sct.size() == 1 && dct.size() == 1,
          "elements without assignment");

    auto co = tpy::construct<std::vector<CopyOnly>>(
        std::array<CopyOnly, 2>{CopyOnly("a"), CopyOnly("b")});
    auto sco = tpy::set_construct<CopyOnly>(std::array<CopyOnly, 1>{CopyOnly("a")});
    check(co.size() == 2 && co[1].s == "b" && sco.size() == 1, "copy-only elements");
    auto conv = tpy::construct<std::vector<Converting>>(std::array<Converting, 1>{Converting(7)});
    check(conv[0].v == 7, "an element converted by its copy is moved");
    auto fwd = tpy::construct<std::vector<Forwarding>>(std::array<Forwarding, 1>{Forwarding(1)});
    check(fwd[0].v == 11, "an element converted by its move is moved once");

    auto no_list = tpy::construct<std::vector<int32_t>>(std::array<int32_t, 0>{});
    auto no_objects = tpy::construct<std::vector<MoveOnlyText>>(std::array<MoveOnlyText, 0>{});
    auto no_set = tpy::set_construct<int32_t>(std::array<int32_t, 0>{});
    auto no_dict = tpy::dict_construct<int32_t, MoveOnlyText>(
        std::array<std::tuple<int32_t, MoveOnlyText>, 0>{});
    check(no_list.empty() && no_objects.empty() && no_set.size() == 0 && no_dict.size() == 0,
          "an array without elements");

    auto flags = tpy::construct<std::vector<bool>>(std::array<bool, 3>{true, false, true});
    auto flag_set = tpy::set_construct<bool>(std::array<bool, 3>{true, false, true});
    check(flags == std::vector<bool>{true, false, true} && flag_set.size() == 2, "bool");
    auto chars = tpy::construct<std::vector<char>>(std::array<char, 2>{'a', 'b'});
    check(chars.size() == 2 && chars[1] == 'b', "char");
    auto one = tpy::construct<std::vector<std::string>>(std::array<std::string, 1>{"a"});
    // Two texts: `{"a", "b"}` alone would name a string's iterator pair.
    auto two = tpy::construct<std::vector<std::string>>(std::array<std::string, 2>{"a", "b"});
    check(one.size() == 1 && two.size() == 2 && two[1] == "b", "texts");
    auto texts = tpy::dict_construct<std::string, std::string>(
        std::array<std::tuple<std::string, std::string>, 1>{
            std::tuple<std::string, std::string>{"k", "v"}});
    check((*texts.find("k")).second == "v", "text keys and values");
    auto bigs = tpy::construct<std::vector<tpy::BigInt>>(
        std::array<tpy::BigInt, 2>{tpy::BigInt(1), tpy::BigInt(2)});
    check(bigs.size() == 2 && bigs[1] == tpy::BigInt(2), "BigInt");

    int target = 7;
    auto ptrs = tpy::construct<std::vector<int*>>(std::array<int*, 2>{&target, nullptr});
    check(ptrs.size() == 2 && ptrs[0] == &target && ptrs[1] == nullptr, "pointers with a null one");

    auto bytes = tpy::construct<tpy::Bytes>(std::array<uint8_t, 2>{1, 2});
    auto barr = tpy::construct<tpy::ByteArray>(std::array<uint8_t, 2>{3, 4});
    check(bytes.size() == 2 && bytes[1] == 2 && barr.size() == 2 && barr[0] == 3, "bytes and bytearray");

    using Row = std::tuple<int32_t, std::string>;
    auto rows = tpy::construct<std::vector<Row>>(std::array<Row, 2>{Row{1, "a"}, Row{2, "b"}});
    check(rows.size() == 2 && std::get<1>(rows[1]) == "b", "tuples");
    auto opts = tpy::construct<std::vector<std::optional<int32_t>>>(
        std::array<std::optional<int32_t>, 2>{1, std::nullopt});
    check(opts.size() == 2 && opts[0] == 1 && !opts[1].has_value(), "optionals");
    using U = tpy::Union<int32_t, std::string>;
    auto unions = tpy::construct<std::vector<U>>(std::array<U, 2>{U(int32_t{1}), U(std::string("a"))});
    check(unions.size() == 2 && unions[0].index() == 0 && unions[1].index() == 1, "unions");

    using Inner = tpy::ordered_map<std::string, int32_t>;
    auto dicts = tpy::construct<std::vector<Inner>>(std::array<Inner, 1>{
        tpy::dict_construct<std::string, int32_t>(
            std::array<std::tuple<std::string, int32_t>, 1>{
                std::tuple<std::string, int32_t>{"k", 1}})});
    check(dicts.size() == 1 && dicts[0].size() == 1, "list of dicts");
    auto of_lists = tpy::dict_construct<std::string, std::vector<int32_t>>(
        std::array<std::tuple<std::string, std::vector<int32_t>>, 1>{
            std::tuple<std::string, std::vector<int32_t>>{
                "k", tpy::construct<std::vector<int32_t>>(std::array<int32_t, 2>{1, 2})}});
    check((*of_lists.find("k")).second.size() == 2, "dict of lists");

    auto ul = tpy::construct<std::vector<user::X>>(std::array<user::X, 1>{user::X{7}});
    auto us = tpy::set_construct<user::X>(std::array<user::X, 1>{user::X{7}});
    auto ud = tpy::dict_construct<user::X, user::X>(
        std::array<std::tuple<user::X, user::X>, 1>{
            std::tuple<user::X, user::X>{user::X{7}, user::X{8}}});
    check(ul[0].n == 7 && us.contains(user::X{7}) && (*ud.find(user::X{7})).second.n == 8,
          "a user function named given_elements is not called");
}

// --- 3. destinations that keep the general form ---

struct PlainSub : std::vector<int32_t> {};
struct CtorSub : Vec { using Vec::vector; };

void other_destinations() {
    auto arr = tpy::construct<std::array<int32_t, 2>>(std::array<int32_t, 2>{3, 4});
    auto plain = tpy::construct<PlainSub>(std::array<int32_t, 2>{1, 2});
    reset();
    auto ctor = tpy::construct<CtorSub>(Arr{Tracked(5), Tracked(6)});
    counted(0, 2, "a subclass with the iterator-pair constructor");
    const Arr fixed{Tracked(1), Tracked(2)};
    reset();
    auto from_const = tpy::construct<Vec>(std::move(fixed));
    counted(2, 0, "a const array cannot be given up");
    auto wide = tpy::construct<std::vector<int64_t>>(std::array<int32_t, 2>{7, 8});
    auto wide_set = tpy::set_construct<int64_t>(std::array<int32_t, 2>{7, 8});
    using Narrow = std::tuple<int32_t, int32_t>;
    auto wide_key = tpy::dict_construct<int64_t, int32_t>(std::array<Narrow, 1>{Narrow{1, 2}});
    auto wide_value = tpy::dict_construct<int32_t, int64_t>(std::array<Narrow, 1>{Narrow{1, 2}});
    check(arr[1] == 4 && plain.size() == 2 && ctor.size() == 2 && ctor[1].v == 6
          && from_const.size() == 2 && wide.size() == 2 && wide[1] == 8 && wide_set.size() == 2
          && (*wide_key.find(1)).second == 2 && (*wide_value.find(1)).second == 2,
          "an array, a subclass and another element type still build");
}

// --- 4. duplicates, order, throws ---

std::vector<int> made;

Tracked make(int v) {
    made.push_back(v);
    if (v < 0) throw std::runtime_error("element");
    return Tracked(v);
}

void duplicates() {
    reset();
    auto s = tpy::set_construct<Tracked>(
        std::array<Tracked, 3>{Tracked(1, 10), Tracked(2, 20), Tracked(1, 30)});
    counted(0, 2, "set with a duplicate");
    check(s.size() == 2 && (*s.begin()).tag == 10, "a set keeps the first of two equal elements");
    Pairs pairs{Pair{Tracked(1, 10), Tracked(5)}, Pair{Tracked(1, 30), Tracked(6)}};
    reset();
    auto d = tpy::dict_construct<Tracked, Tracked>(std::move(pairs));
    counted(0, 3, "dict with a duplicate key");
    auto entry = *d.items_begin();
    check(d.size() == 1 && entry.first.tag == 10 && entry.second.v == 6,
          "a dict keeps the first key and the last value");
}

void order_and_throws() {
    made.clear();
    auto xs = tpy::construct<Vec>(std::array<Tracked, 3>{make(1), make(2), make(3)});
    check(xs.size() == 3 && made == std::vector<int>{1, 2, 3}, "elements are made left to right");

    const int live = Tracked::live;
    made.clear();
    bool threw = false;
    try {
        auto ys = tpy::construct<Vec>(std::array<Tracked, 3>{make(1), make(-2), make(3)});
        check(false, "a throwing element stops the construction");
    } catch (const std::runtime_error&) {
        threw = true;
    }
    check(threw && made == std::vector<int>{1, -2} && Tracked::live == live,
          "a throwing element: the later ones are not made, the earlier ones are destroyed");

    threw = false;
    try {
        auto s = tpy::set_construct<ThrowingHash>(
            std::array<ThrowingHash, 3>{ThrowingHash(1), ThrowingHash(2), ThrowingHash(3)});
        check(false, "a throwing hash stops the set");
    } catch (const std::runtime_error&) {
        threw = true;
    }
    check(threw && Tracked::live == live, "a throwing hash in a set leaks nothing");

    threw = false;
    try {
        using Entry = std::tuple<ThrowingHash, Tracked>;
        auto d = tpy::dict_construct<ThrowingHash, Tracked>(std::array<Entry, 2>{
            Entry{ThrowingHash(1), Tracked(5)}, Entry{ThrowingHash(2), Tracked(6)}});
        check(false, "a throwing hash stops the dict");
    } catch (const std::runtime_error&) {
        threw = true;
    }
    check(threw && Tracked::live == live, "a throwing hash in a dict leaks nothing");
}

}  // namespace

int main() {
    counts_list();
    counts_set();
    counts_dict();
    counts_nested();
    element_kinds();
    other_destinations();
    duplicates();
    order_and_throws();
    check(Tracked::live == 0, "every element is destroyed once");
    if (failures != 0) {
        std::printf("%d construction check(s) failed\n", failures);
        return 1;
    }
    std::printf("construct elements OK\n");
    return 0;
}
