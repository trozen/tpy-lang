/**
 * Dict / set node index self-check.
 *
 * `ordered_map` and `ordered_set` index their nodes by `{insertion hash,
 * Node*}` and lend a mutable container's keys mutably, so a program may
 * change a key while it is stored -- CPython allows it, and its answers after
 * a hash-relevant change are deterministic: a lookup by the old or the new
 * value misses (the stored hash no longer matches the live key, or the live
 * key no longer equals the old value), and removing the entry by position
 * (`popitem`-style erase, `set.pop`) still works. None of that is visible in a
 * snapshot when it goes wrong as a dangling index entry, so it is pinned here:
 *
 *   1. Access: a mutable map / set lends `K&` through every iterator,
 *      `__iter__()` and view; a const one `const K&`.
 *   2. A key whose hash-relevant field changed: lookups miss, erasing its node
 *      leaves no index entry behind, and later lookups and pops do not touch
 *      freed storage (an ASan build of this file is clean).
 *   3. Hash and `__eq__` calls as CPython makes them: one hash per insert and
 *      per lookup, none when the table grows or the container is copied, and
 *      `__eq__` called on the stored key with the probe as its argument.
 *   4. The stored key is never copied: inserting a moved key copies nothing.
 *   5. The flat index against a reference set under random inserts and
 *      erasures, with colliding hashes: every probe run survives a removal.
 *      Scalar keys (int, enum, double) take the entry form that copies the key
 *      beside the hash; the same sequence holds there.
 *   6. Set algebra and a dict update between containers look an element up,
 *      and insert it, by the hash its own container stored (CPython's entry
 *      hash), so they hash nothing and a key changed while stored behaves as
 *      in CPython.
 *   7. Copying an empty dict or set allocates nothing.
 *   8. Rebuilding a container from another, per operation as CPython 3.12
 *      does it, over two keys made equal while stored under one hash:
 *      `set(s)`, `s.copy()`, an update into an empty set or dict and a dict
 *      copy transfer each entry with its stored hash and compare nothing (both
 *      keys stay); `set(d)` takes the stored hashes and compares (one stays);
 *      `set(d.keys())` iterates a view and rehashes; `s.update(s)` and
 *      `d.update(d)` return before comparing anything.
 *
 * Exits non-zero on failure; the harness treats output as the assertion.
 */
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <new>
#include <random>
#include <set>
#include <string>
#include <type_traits>
#include <utility>

#include "tpy/tpy.hpp"

static unsigned long allocations = 0;

void* operator new(std::size_t n) {
    ++allocations;
    if (void* p = std::malloc(n == 0 ? 1 : n)) return p;
    throw std::bad_alloc();
}
void* operator new[](std::size_t n) { return ::operator new(n); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

namespace {

int failures = 0;

void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

int hash_calls = 0;
int eq_calls = 0;
int copies = 0;
const void* last_eq_this = nullptr;

struct Key {
    int64_t n;
    int64_t tag = 0;

    explicit Key(int64_t v) : n(v) {}
    Key(const Key& o) : n(o.n), tag(o.tag) { ++copies; }
    Key(Key&&) noexcept = default;
    Key& operator=(const Key&) = default;
    Key& operator=(Key&&) noexcept = default;

    bool operator==(const Key& o) const {
        ++eq_calls;
        last_eq_this = this;
        return n == o.n;
    }
};

}  // namespace

template<> struct std::hash<Key> {
    size_t operator()(const Key& k) const {
        ++hash_calls;
        return std::hash<int64_t>{}(k.n);
    }
};

namespace {

// --- 1. access ---------------------------------------------------------------

void access() {
    using Map = tpy::ordered_map<Key, int32_t>;
    using Set = tpy::ordered_set<Key>;
    static_assert(std::is_same_v<decltype(*std::declval<Map&>().begin()), Key&>);
    static_assert(std::is_same_v<decltype(*std::declval<const Map&>().begin()), const Key&>);
    static_assert(std::is_same_v<decltype(*std::declval<Set&>().begin()), Key&>);
    static_assert(std::is_same_v<decltype(*std::declval<const Set&>().begin()), const Key&>);
    static_assert(std::is_same_v<decltype((*std::declval<Map&>().items_begin()).first), Key&>);
    static_assert(std::is_same_v<decltype((*std::declval<const Map&>().items_begin()).first),
                                 const Key&>);
    static_assert(std::is_same_v<
        std::tuple_element_t<0, decltype(*std::declval<Map&>().tuple_items_begin())>, Key&>);
    static_assert(std::is_same_v<
        std::tuple_element_t<0, decltype(*std::declval<const Map&>().tuple_items_begin())>,
        const Key&>);
    static_assert(std::is_same_v<decltype(*tpy::dict_keys(std::declval<Map&>()).begin()), Key&>);
    static_assert(std::is_same_v<decltype(*tpy::dict_keys(std::declval<const Map&>()).begin()),
                                 const Key&>);
    static_assert(std::is_same_v<
        std::tuple_element_t<0, decltype(*tpy::dict_items(std::declval<Map&>()).begin())>, Key&>);
    static_assert(std::is_same_v<
        std::tuple_element_t<0, decltype(*tpy::dict_items(std::declval<const Map&>()).begin())>,
        const Key&>);
    static_assert(std::is_same_v<
        std::tuple_element_t<1, decltype(*tpy::dict_items(std::declval<const Map&>()).begin())>,
        const int32_t&>);
    static_assert(std::is_same_v<
        decltype(std::declval<Map&>().__iter__())::deref_type, Key>);
    static_assert(std::is_same_v<
        decltype(std::declval<const Map&>().__iter__())::deref_type, const Key>);
    static_assert(std::is_same_v<
        decltype(std::declval<Set&>().__iter__())::deref_type, Key>);
    static_assert(std::is_same_v<
        decltype(std::declval<const Set&>().__iter__())::deref_type, const Key>);

    Map m;
    m.insert_or_assign(Key(1), 10);
    auto it = tpy::__iter__(m);
    auto step = it.__next__();
    check(step.has_value(), "dict __iter__: one step");
    if (step.has_value()) {
        step->get().tag = 5;
        check((*m.begin()).tag == 5, "dict __iter__: the step is the stored key");
    }
}

// --- 2. a key changed while stored ------------------------------------------

void mutated_key() {
    tpy::ordered_map<Key, std::string> d;
    d.insert_or_assign(Key(1), std::string("a"));
    d.insert_or_assign(Key(2), std::string("b"));
    for (auto& k : d) {
        if (k.n == 1) k.n = 99;  // a hash-relevant field, through the lent key
    }
    check(!d.contains(Key(1)), "dict: the old value no longer equals the live key");
    check(!d.contains(Key(99)), "dict: the new value hashes elsewhere");
    check(d.find(Key(1)) == d.items_end(), "dict: d.pop(old) finds nothing");
    check(d.size() == 2, "dict: the entry stays until removed by position");
    d.erase(d.items_begin());  // popitem-style: by the node
    check(d.size() == 1, "dict: removed by position");
    check(!d.contains(Key(1)) && !d.contains(Key(99)), "dict: no stale entry is left");
    check(d.contains(Key(2)), "dict: the other key is found");
    d.insert_or_assign(Key(1), std::string("again"));
    check(d.size() == 2 && (*d.find(Key(1))).second == "again", "dict: the old value inserts anew");
    tpy::ordered_map<Key, std::string> copy(d);
    check(copy.size() == 2 && copy.contains(Key(1)) && copy.contains(Key(2)),
          "dict: a copy carries every entry");

    tpy::ordered_set<Key> s;
    s.insert(Key(1));
    s.insert(Key(2));
    for (auto& k : s) {
        if (k.n == 1) k.n = 99;
    }
    check(!s.contains(Key(1)) && !s.contains(Key(99)), "set: lookups miss the changed element");
    check(!s.erase(Key(1)), "set: discard(old) removes nothing");
    s.pop_front();  // s.pop(): by the node
    check(s.size() == 1 && !s.erase(Key(99)) && !s.erase(Key(1)),
          "set: pop removed the changed element and left no entry");
    check(s.contains(Key(2)), "set: the other element is found");
    s.pop_front();
    check(s.empty() && !s.contains(Key(2)), "set: empty after the second pop");
}

// --- 3. hash and __eq__ calls ------------------------------------------------

void calls() {
    hash_calls = 0;
    tpy::ordered_map<Key, int32_t> d;
    for (int64_t i = 0; i < 100; ++i) d.insert_or_assign(Key(i), 0);
    check(hash_calls == 100, "dict: one hash per insert, none on growth");
    hash_calls = 0;
    tpy::ordered_map<Key, int32_t> copy(d);
    tpy::ordered_map<Key, int32_t> assigned;
    assigned = d;
    check(hash_calls == 0, "dict: a copy hashes nothing");
    check(copy == d, "dict: the copy compares equal");
    check(hash_calls == 0, "dict: comparison probes with the stored hash");
    Key probe(7);
    eq_calls = 0;
    check(d.contains(probe) && hash_calls == 1 && eq_calls == 1, "dict: one hash, one __eq__");
    check(last_eq_this != &probe, "dict: __eq__ runs on the stored key");
    d.insert_or_assign(Key(7), 1);
    check(hash_calls == 2, "dict: replacing a value hashes the key once");

    hash_calls = 0;
    tpy::ordered_set<Key> s;
    for (int64_t i = 0; i < 100; ++i) s.insert(Key(i));
    check(hash_calls == 100, "set: one hash per insert, none on growth");
    hash_calls = 0;
    tpy::ordered_set<Key> scopy(s);
    check(hash_calls == 0 && scopy == s, "set: a copy and a comparison hash nothing");
    eq_calls = 0;
    check(s.contains(probe) && hash_calls == 1 && eq_calls == 1, "set: one hash, one __eq__");
    check(last_eq_this != &probe, "set: __eq__ runs on the stored element");
}

// --- 4. no stored copy -------------------------------------------------------

void no_stored_copy() {
    copies = 0;
    tpy::ordered_set<Key> s;
    s.insert(Key(1));
    tpy::ordered_map<Key, int32_t> d;
    d.insert_or_assign(Key(1), 0);
    check(copies == 0, "a moved key is stored once, never copied");
    Key lent(2);
    s.insert(lent);
    d.insert_or_assign(lent, 0);
    check(copies == 2, "a lent key is copied once into each container");
}

// --- 5. random inserts and erasures --------------------------------------

struct Coll {
    int64_t n;
    bool operator==(const Coll& o) const { return n == o.n; }
};

}  // namespace

template<> struct std::hash<Coll> {
    // Eight distinct hashes for every key: long shared probe runs.
    size_t operator()(const Coll& c) const noexcept { return static_cast<size_t>(c.n % 8); }
};

namespace {

void random_ops() {
    std::mt19937 rng(7);
    tpy::ordered_set<Coll> s;
    tpy::ordered_map<int64_t, int64_t> m;
    std::set<int64_t> ref;
    bool ok = true;
    for (int step = 0; step < 20000; ++step) {
        int64_t k = static_cast<int64_t>(rng() % 300);
        if (rng() % 3 == 0) {
            bool had = ref.erase(k) > 0;
            ok = ok && s.erase(Coll{k}) == had && m.erase(k) == had;
        } else {
            bool fresh = ref.insert(k).second;
            ok = ok && s.insert(Coll{k}) == fresh;
            m.insert_or_assign(k, k);
        }
        if (step % 97 == 0 && !s.empty()) {
            int64_t front = s.front().n;
            s.pop_front();
            ref.erase(front);
            m.erase(front);
        }
    }
    ok = ok && static_cast<size_t>(s.size()) == ref.size() && static_cast<size_t>(m.size()) == ref.size();
    for (int64_t k = 0; k < 300; ++k) {
        bool in = ref.count(k) > 0;
        ok = ok && s.contains(Coll{k}) == in && m.contains(k) == in;
    }
    check(ok, "random inserts and erasures agree with a reference set");
}

enum class Color : int32_t { Red, Green, Blue };

void scalar_keys() {
    std::mt19937 rng(11);
    tpy::ordered_set<int32_t> s;
    tpy::ordered_map<double, int32_t> m;
    std::set<int32_t> ref;
    bool ok = true;
    for (int step = 0; step < 20000; ++step) {
        // Multiples of 2^20 share their low bits: long probe runs.
        int32_t k = static_cast<int32_t>(rng() % 200) << 20;
        if (rng() % 3 == 0) {
            bool had = ref.erase(k) > 0;
            ok = ok && s.erase(k) == had && m.erase(static_cast<double>(k)) == had;
        } else {
            ok = ok && s.insert(k) == ref.insert(k).second;
            m.insert_or_assign(static_cast<double>(k), k);
        }
        if (step % 89 == 0 && !s.empty()) {
            int32_t front = s.front();
            s.pop_front();
            ref.erase(front);
            m.erase(static_cast<double>(front));
        }
    }
    ok = ok && static_cast<size_t>(s.size()) == ref.size() && static_cast<size_t>(m.size()) == ref.size();
    for (int32_t i = 0; i < 200; ++i) {
        int32_t k = i << 20;
        bool in = ref.count(k) > 0;
        ok = ok && s.contains(k) == in && m.contains(static_cast<double>(k)) == in;
    }
    check(ok, "scalar keys: random inserts and erasures agree with a reference set");

    m.clear();
    m.insert_or_assign(0.0, 1);
    check(m.contains(-0.0) && m.size() == 1, "scalar keys: -0.0 finds 0.0");

    tpy::ordered_map<Color, int32_t> c;
    c.insert_or_assign(Color::Green, 2);
    c.insert_or_assign(Color::Red, 1);
    tpy::ordered_map<Color, int32_t> cc(c);
    c.erase(c.items_begin());
    check(!c.contains(Color::Green) && c.contains(Color::Red) && cc.size() == 2
          && cc.contains(Color::Green), "enum keys: copy, erase by node, lookups");
}

// --- 6. operations between containers use the stored hash ------------------

// {0, 1, 2} with 1 changed to 1001 in place: stored under hash(1).
tpy::ordered_set<Key> changed_set() {
    tpy::ordered_set<Key> s;
    for (int64_t i = 0; i < 3; ++i) s.insert(Key(i));
    for (auto& k : s) {
        if (k.n == 1) k.n = 1001;
    }
    return s;
}

tpy::ordered_set<Key> set_of(std::initializer_list<int64_t> ns) {
    tpy::ordered_set<Key> s;
    for (int64_t n : ns) s.insert(Key(n));
    return s;
}

void stored_hash_ops() {
    // Expected sizes are CPython's for the same program.
    auto a = changed_set();
    auto t = set_of({1001, 5});
    auto big = set_of({1001, 5, 6, 7, 8, 9});
    hash_calls = 0;
    check(tpy::set_difference(a, t).size() == 3, "set: a - t misses the changed element");
    check(tpy::set_difference(a, big).size() == 3, "set: a - big");
    check(tpy::set_symmetric_difference(a, t).size() == 5, "set: a ^ t");
    check(!tpy::set_issubset(a, big) && tpy::set_isdisjoint(a, t), "set: <= and isdisjoint");
    check(tpy::set_intersection(a, big).empty(), "set: a & big");
    check(tpy::set_union(a, t).size() == 5, "set: a | t");
    check(hash_calls == 0, "set: algebra between sets hashes nothing");

    auto s = changed_set();
    tpy::set_difference_update(s, t);
    check(s.size() == 3, "set: -=");
    s = changed_set();
    tpy::set_intersection_update(s, big);
    check(s.empty(), "set: &= removes the changed element by its node");
    s = changed_set();
    tpy::set_update(s, t);
    check(s.size() == 5, "set: |=");

    tpy::ordered_set<Key> u;
    tpy::set_update(u, changed_set());
    check(u.size() == 3 && !u.contains(Key(1)) && !u.contains(Key(1001)),
          "set: update keeps the stored hash");
    auto v = set_of({1001});
    tpy::set_update(v, changed_set());
    check(v.size() == 4, "set: update probes by the stored hash");

    tpy::ordered_map<Key, int32_t> d;
    for (int64_t i = 0; i < 3; ++i) d.insert_or_assign(Key(i), 0);
    for (auto& k : d) {
        if (k.n == 1) k.n = 1001;
    }
    tpy::ordered_map<Key, int32_t> e;
    hash_calls = 0;
    tpy::dict_update(e, d);
    check(hash_calls == 0, "dict: update hashes nothing");
    check(e.size() == 3 && !e.contains(Key(1)) && !e.contains(Key(1001)),
          "dict: update keeps the stored hash");
    tpy::ordered_map<Key, int32_t> b;
    b.insert_or_assign(Key(1001), 9);
    tpy::dict_update(b, d);
    check(b.size() == 4, "dict: update probes by the stored hash");
}

// --- 7. an empty copy allocates nothing ------------------------------------

void empty_copy() {
    tpy::ordered_map<Key, int32_t> m;
    tpy::ordered_set<Key> s;
    unsigned long before = allocations;
    tpy::ordered_map<Key, int32_t> mc(m);
    tpy::ordered_set<Key> sc(s);
    mc = m;
    sc = s;
    check(allocations == before, "an empty dict or set copies without allocating");
    check(mc.empty() && sc.empty() && !mc.contains(Key(1)) && !sc.contains(Key(1)),
          "an empty copy answers lookups");
}

// --- 8. rebuilding a container from another ----------------------------

int same_hash_calls = 0;
int same_eq_calls = 0;

// Every value hashes alike, so two values made equal while stored meet in
// one probe run and only `__eq__` tells them apart.
struct Same {
    int64_t n;
    bool operator==(const Same& o) const {
        ++same_eq_calls;
        return n == o.n;
    }
};

}  // namespace

template<> struct std::hash<Same> {
    size_t operator()(const Same&) const noexcept {
        ++same_hash_calls;
        return 0;
    }
};

namespace {

void reset_same() {
    same_hash_calls = 0;
    same_eq_calls = 0;
}

bool counted(int32_t size, int32_t want, int hashes, int eqs) {
    return size == want && same_hash_calls == hashes && same_eq_calls == eqs;
}

// {1, 2} with 2 changed to 1 in place: two equal elements, one stored hash.
tpy::ordered_set<Same> equalized_set() {
    tpy::ordered_set<Same> s;
    s.insert(Same{1});
    s.insert(Same{2});
    for (auto& e : s) e.n = 1;
    return s;
}

tpy::ordered_map<Same, int32_t> equalized_dict() {
    tpy::ordered_map<Same, int32_t> d;
    d.insert_or_assign(Same{1}, 1);
    d.insert_or_assign(Same{2}, 2);
    for (auto& k : d) k.n = 1;
    return d;
}

void rebuild_ops() {
    // Expected counts are CPython 3.12's for the same program.
    auto s = equalized_set();
    reset_same();
    check(counted(tpy::set_construct<Same>(s).size(), 2, 0, 0),
          "set(s): entries transfer with their stored hash, uncompared");
    auto handed = equalized_set();
    reset_same();
    check(counted(tpy::set_construct<Same>(std::move(handed)).size(), 2, 0, 0),
          "set(s) of a handed-over set: the same transfer");
    reset_same();
    check(counted(tpy::set_copy(s).size(), 2, 0, 0), "s.copy(): uncompared");
    tpy::ordered_set<Same> into;
    reset_same();
    tpy::set_update(into, s);
    check(counted(into.size(), 2, 0, 0),
          "set().update(s): an empty target takes the entries uncompared");
    reset_same();
    tpy::set_update(s, s);
    check(counted(s.size(), 2, 0, 0), "s.update(s): returns before comparing");

    auto d = equalized_dict();
    reset_same();
    check(counted(tpy::set_construct<Same>(d).size(), 1, 0, 1),
          "set(d): the dict's stored hashes, compared");
    auto handed_d = equalized_dict();
    reset_same();
    check(counted(tpy::set_construct<Same>(std::move(handed_d)).size(), 1, 0, 1),
          "set(d) of a handed-over dict: the same");
    reset_same();
    check(counted(tpy::set_construct<Same>(tpy::dict_keys(d)).size(), 1, 2, 1),
          "set(d.keys()): a view rehashes, as CPython");
    reset_same();
    tpy::ordered_map<Same, int32_t> dcopy(d);
    check(counted(dcopy.size(), 2, 0, 0), "d.copy(): uncompared");
    tpy::ordered_map<Same, int32_t> dinto;
    reset_same();
    tpy::dict_update(dinto, d);
    check(counted(dinto.size(), 2, 0, 0),
          "{}.update(d): an empty target takes the entries uncompared");
    reset_same();
    tpy::dict_update(d, d);
    check(counted(d.size(), 2, 0, 0), "d.update(d): returns before comparing");

    // A non-empty target still probes each entry by its stored hash.
    tpy::ordered_set<Same> one;
    one.insert(Same{1});
    auto src = equalized_set();
    reset_same();
    tpy::set_update(one, src);
    check(counted(one.size(), 1, 0, 2), "set update into a non-empty set compares");
    tpy::ordered_map<Same, int32_t> done;
    done.insert_or_assign(Same{1}, 0);
    auto dsrc = equalized_dict();
    reset_same();
    tpy::dict_update(done, dsrc);
    check(counted(done.size(), 1, 0, 2), "dict update into a non-empty dict compares");
}

}  // namespace

int main() {
    access();
    mutated_key();
    calls();
    no_stored_copy();
    random_ops();
    scalar_keys();
    stored_hash_ops();
    empty_copy();
    rebuild_ops();
    if (failures == 0) std::printf("ok\n");
    return failures == 0 ? 0 : 1;
}
