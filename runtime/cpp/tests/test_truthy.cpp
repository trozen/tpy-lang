/**
 * `::tpy::truthy`, Python's truth test at every runtime position.
 *
 * Pins each arm in CPython's order: `__bool__`, else `__len__() != 0`, else
 * True; None / nullptr / monostate false; a char (a one-character str, NUL
 * included) true; an optional or pointer engaged AND its payload's truth; a
 * `void` / function pointee non-null only; a union its active member; a
 * tuple non-empty; a
 * builtin storage by its C++ base's emptiness (a subclass's own `empty()`
 * never decides); a dunder called with the argument's own access (a mutating
 * one runs on a mutable argument and raises TypeError on a const one); a
 * `__bool__` of a non-bool result TypeError; a `__len__` negative ValueError,
 * past Py_ssize_t OverflowError, non-integer TypeError, wide not narrowed;
 * a string literal not hijacked by the pointer arm; an Any payload through
 * its slot, also inside an optional, a pointer, a union, a container; a
 * recursive union alias's wrapper by its union; `Own[@dynamic P]` through
 * the protocol's own `__bool__`; a binding's free dunders checked as members;
 * a C++ class's own truth in its order (`__bool__`, `explicit operator bool`,
 * a free `__bool__`, `__len__`); a binding's resolved operation through the
 * predicate composers (Optional, pointer, union by alternative index, a
 * mutating op, all / any / filter(None), an Any cell); an implicit integer
 * conversion no truth of its own; the one-argument all / any; an Any cell
 * building only the passed slot; a dunder no zero-argument call takes; a
 * `__len__` result through its resolved `__index__`; a valueless union.
 *
 * Exits non-zero on failure.
 */
#include <cstdint>
#include <cstdio>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <variant>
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

template<typename E, typename F>
void check_raises(F&& f, const char* what) {
    try {
        static_cast<void>(f());
        std::printf("FAIL (no raise): %s\n", what);
        ++failures;
    } catch (const E&) {
    }
}

struct Plain { int v = 0; };
struct Opaque;
struct Flag {
    bool on;
    bool __bool__() const { return on; }
};
struct Bag {
    int32_t n;
    int32_t __len__() const { return n; }
};
// A consuming `__bool__` (`self: Own[Self]`): readonly, and writing.
struct TakesBool {
    bool v;
    int32_t len = 1;
    bool __bool__() const&& { return v; }
    int32_t __len__() const { return len; }
};
struct TakesMutBool {
    bool __bool__() && { return false; }
    int32_t __len__() const { return 1; }
};
struct Counting {
    int calls = 0;
    bool __bool__() { ++calls; return false; }
    std::string __repr__() const { return "Counting()"; }
    std::string __str__() const { return "Counting()"; }
};
struct IntBool {
    int32_t __bool__() const { return 0; }
};
struct WideLen {
    int64_t __len__() const { return int64_t{1} << 32; }
};
struct NegLen {
    int32_t __len__() const { return -1; }
};
struct HugeLen {
    uint64_t __len__() const { return ~uint64_t{0}; }
};
struct BigLen {
    ::tpy::BigInt n;
    ::tpy::BigInt __len__() const { return n; }
};
struct Idx {
    int32_t v;
    int32_t __index__() const { return v; }
};
struct IndexLen {
    int32_t v;
    Idx __len__() const { return Idx{v}; }
};
struct FloatLen {
    double __len__() const { return 1.0; }
};
// A subclass's own `empty()` never decides a builtin's emptiness.
struct EmptyStr : std::string {
    using std::string::string;
    bool empty() const { return false; }
};
struct EmptyList : std::vector<int32_t> {
    bool empty() const { return false; }
};
struct EmptyDict : ::tpy::ordered_map<int32_t, int32_t> {
    bool empty() const { return false; }
};
struct LenStr : std::string {
    int32_t __len__() const { return 1; }
};
struct SubInt : ::tpy::BigInt { using ::tpy::BigInt::BigInt; };
// `int.__bool__` comes before a subclass's own `__len__` in the MRO.
struct LenInt : ::tpy::BigInt {
    using ::tpy::BigInt::BigInt;
    int32_t __len__() const { return 0; }
};
struct CharLen {
    char __len__() const { return 'a'; }
};
struct VoidLen {
    void __len__() const {}
};
struct VoidBool {
    void __bool__() const {}
};
struct AnyBool {
    bool b;
    ::tpy::Any __bool__() const { return ::tpy::make_any(b); }
};
struct AnyIntBool {
    ::tpy::Any __bool__() const { return ::tpy::make_any(int32_t{1}); }
};
struct IdxIdx {
    Idx __index__() const { return Idx{1}; }
};
struct IndexIndexLen {
    IdxIdx __len__() const { return IdxIdx{}; }
};
// The wrapper struct of a recursive union alias: its union is `value`.
struct Tree {
    using variant_type = ::tpy::Union<int32_t, std::vector<Tree>>;
    variant_type value;
};

enum class Color : int32_t { RED = 0, GREEN = 1 };
enum class Num : int32_t { ZERO = 0, ONE = 1 };

struct EnumLen {
    Num n;
    Num __len__() const { return n; }
};

// A binding's free `__len__` / `__bool__` takes the members' checks.
namespace binding {
struct NegFreeLen {};
struct IntFreeBool {};
int32_t __len__(const NegFreeLen&) { return -1; }
int32_t __bool__(const IntFreeBool&) { return 2; }
}

bool fn() { return true; }

}  // namespace

// The C++ type's own truth at a position the TPy type does not reach:
// `explicit operator bool` first, then a `__bool__` member, then a host's
// free `__bool__` (its result converted), then `__len__`, else True.
namespace cxx {
struct BoolAndConv {
    bool __bool__() const { return false; }
    explicit operator bool() const { return true; }
};
struct ConvAndLen {
    explicit operator bool() const { return false; }
    int __len__() const { return 1; }
};
struct FreeAndLen {
    int __len__() const { return 1; }
};
bool __bool__(const FreeAndLen&) { return false; }
// A free `__bool__` whose result converts to bool only explicitly.
struct ExplicitResult { bool on; explicit operator bool() const { return on; } };
struct FreeExplicitAndLen {
    int __len__() const { return 1; }
};
ExplicitResult __bool__(const FreeExplicitAndLen&) { return {false}; }
// A host with a wrapper's member names over a plain `std::variant`: no
// recursive-union wrapper, its own `operator bool` answers.
struct VariantNamedHost {
    using variant_type = std::variant<int, float>;
    variant_type value = 0;
    explicit operator bool() const { return true; }
};
struct OnlyConv {
    bool on;
    explicit operator bool() const { return on; }
};
}

// Bindings whose truth dunder has another C++ spelling, tested through the
// test the compiler builds for them.
namespace bind {
struct SizeBag { int32_t n; int32_t size() const { return n; } };
// An implicit conversion to an integer is no truth of the class's own.
struct ToInt { operator int() const { return 0; } };
// A C++ `__bool__` the predicate never calls: its result type is incomplete.
struct Pending;
struct UnusedBool { bool on; const Pending& __bool__() const; };
// A `__len__` result whose `__index__` the compiler resolved to `to_index`.
struct RenamedIdx { int32_t v; int32_t to_index() const { return v; } };

}

// The truth tests the compiler builds for a binding's renamed dunders: the
// explicit call, its result checked.
const auto size_pred = [](const bind::SizeBag& t) -> bool { return ::tpy::len_truth(t.size()); };

template<>
struct tpy::EnumUtil<Color> {
    static constexpr bool int_valued = false;
    static std::string_view name(Color) { return "RED"; }
};
template<>
struct tpy::EnumUtil<Num> {
    static constexpr bool int_valued = true;
    static std::string_view name(Num) { return "ZERO"; }
};

// An abstract @dynamic protocol base with and without its own `__bool__`.
struct DynTruth {
    virtual bool __bool__() const = 0;
    virtual ~DynTruth() = default;
};
struct DynNoTruth {
    virtual int32_t val() const = 0;
    virtual ~DynNoTruth() = default;
};
template<> struct tpy::is_dyn_protocol_base<DynTruth> : std::true_type {};
template<> struct tpy::is_dyn_protocol_base<DynNoTruth> : std::true_type {};
struct FalsyImpl : DynTruth { bool __bool__() const override { return false; } };
struct NoTruthImpl : DynNoTruth { int32_t val() const override { return 1; } };

static_assert(!::tpy::truthy(false) && ::tpy::truthy(true));
static_assert(!::tpy::truthy(nullptr) && !::tpy::truthy(std::monostate{}));
static_assert(::tpy::truthy('\0') && ::tpy::truthy('a'), "a char is a one-character str");
static_assert(!::tpy::truthy(int32_t{0}) && ::tpy::truthy(int8_t{-1}) && ::tpy::truthy(uint64_t{2}));
static_assert(!::tpy::truthy(0.0) && !::tpy::truthy(-0.0f) && ::tpy::truthy(0.5));
static_assert(!::tpy::truthy("") && ::tpy::truthy("a"), "a string literal is a str, not a pointer");
static_assert(!::tpy::truthy(std::tuple<>{}) && ::tpy::truthy(std::tuple<int>{0}));
static_assert(::tpy::truthy(Plain{}), "no dunder: true");
static_assert(::tpy::truthy(Color::RED), "a plain Enum member is true");
static_assert(!::tpy::truthy(Num::ZERO) && ::tpy::truthy(Num::ONE), "an int-valued member is its value");
static_assert(::tpy::__bool__(static_cast<const int*>(nullptr)) == false,
              "a pointer's free __bool__ is its Optional truth");
static_assert(!::tpy::__bool__(std::monostate{}) && !::tpy::__bool__(std::nullopt),
              "None.__bool__");
static_assert(!::tpy::__bool__(Num::ZERO) && ::tpy::__bool__(Num::ONE),
              "an int-valued enum member has int's __bool__");
template<typename T>
concept has_free_bool = requires(T t) { ::tpy::__bool__(t); };
static_assert(!has_free_bool<Color>, "a plain Enum defines no __bool__");

int main() {
    // numbers and BigInt
    check(!::tpy::truthy(::tpy::BigInt(0)) && ::tpy::truthy(::tpy::BigInt(-7)), "BigInt");
    check(!::tpy::truthy(SubInt(0)) && ::tpy::truthy(SubInt(3)), "int subclass");
    check(::tpy::truthy(LenInt(2)) && !::tpy::truthy(LenInt(0)), "int subclass's own __len__ comes after int.__bool__");

    // text, bytes, containers: full-width emptiness of the C++ base
    check(!::tpy::truthy(std::string()) && ::tpy::truthy(std::string("a")), "str");
    check(!::tpy::truthy(::tpy::String()) && ::tpy::truthy(::tpy::String("a")), "String");
    check(!::tpy::truthy(std::string_view()) && ::tpy::truthy(std::string_view("a")), "StrView");
    check(!::tpy::truthy(EmptyStr()) && ::tpy::truthy(EmptyStr("x")), "str subclass's own empty()");
    check(::tpy::truthy(LenStr()), "str subclass's own __len__ decides");
    check(!::tpy::truthy(EmptyList()), "list subclass's own empty()");
    check(!::tpy::truthy(EmptyDict()), "dict subclass's own empty()");
    check(!::tpy::truthy(std::vector<int32_t>{}) && ::tpy::truthy(std::vector<int32_t>{0}), "list");
    {
        std::vector<bool> xs{true, false};
        const std::vector<bool>& cx = xs;
        check(::tpy::truthy(xs[0]) && !::tpy::truthy(xs[1]), "mutable bit proxy");
        check(::tpy::truthy(cx[0]) && !::tpy::truthy(cx[1]), "const bit proxy");
    }
    check(!::tpy::truthy(std::array<int, 0>{}) && ::tpy::truthy(std::array<int, 1>{}), "Array");
    {
        std::vector<int32_t> v{1};
        check(::tpy::truthy(std::span<int32_t>(v)) && !::tpy::truthy(std::span<const int32_t>()), "Span");
    }
    check(!::tpy::truthy(::tpy::Bytes()) && !::tpy::truthy(::tpy::BytesView()), "bytes / BytesView");
    {
        ::tpy::ordered_map<int32_t, int32_t> d;
        check(!::tpy::truthy(d) && !::tpy::truthy(::tpy::dict_keys(d))
              && !::tpy::truthy(::tpy::dict_values(d)) && !::tpy::truthy(::tpy::dict_items(d)),
              "empty dict and its views");
        d[1] = 2;
        check(::tpy::truthy(d) && ::tpy::truthy(::tpy::dict_keys(d))
              && ::tpy::truthy(::tpy::dict_values(d)) && ::tpy::truthy(::tpy::dict_items(d)),
              "dict and its views");
        ::tpy::ordered_set<int32_t> s;
        check(!::tpy::truthy(s), "set");
    }
    check(!::tpy::truthy(::tpy::Range<int32_t>(0)) && ::tpy::truthy(::tpy::Range<int32_t>(3))
          && !::tpy::truthy(::tpy::Range<int32_t>(5, 1)) && ::tpy::truthy(::tpy::Range<int32_t>(5, 1, -1)),
          "range");

    // records
    check(!::tpy::truthy(Flag{false}) && ::tpy::truthy(Flag{true}), "own __bool__");
    check(!::tpy::truthy(Bag{0}) && ::tpy::truthy(Bag{2}), "own __len__");
    {
        Counting c;
        check(!::tpy::truthy(c) && c.calls == 1, "a mutating __bool__ runs on a mutable argument, once");
        const Counting& cc = c;
        check_raises<::tpy::TypeError>([&] { return ::tpy::truthy(cc); },
                                       "a mutating __bool__ through const access");
    }
    {
        const TakesBool f{false};
        check(!::tpy::truthy(f), "a readonly consuming __bool__ runs on const access, before __len__");
        check_raises<::tpy::TypeError>([] { const TakesMutBool m{}; return ::tpy::truthy(m); },
                                       "a writing consuming __bool__ through const access");
    }
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(IntBool{}); }, "__bool__ returning int");
    check(::tpy::truthy(WideLen{}), "a __len__ past int32 is not narrowed");
    check_raises<::tpy::ValueError>([] { return ::tpy::truthy(NegLen{}); }, "negative __len__");
    check_raises<::tpy::OverflowError>([] { return ::tpy::truthy(HugeLen{}); }, "__len__ past Py_ssize_t");
    check(!::tpy::truthy(BigLen{::tpy::BigInt(0)}) && ::tpy::truthy(BigLen{::tpy::BigInt(5)}), "BigInt __len__");
    check_raises<::tpy::OverflowError>(
        [] { return ::tpy::truthy(BigLen{::tpy::BigInt(1) << 70}); }, "BigInt __len__ past Py_ssize_t");
    check(!::tpy::truthy(IndexLen{0}) && ::tpy::truthy(IndexLen{4}), "__len__ through __index__");
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(FloatLen{}); }, "non-integer __len__");
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(CharLen{}); }, "a char __len__ is a str");
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(VoidLen{}); }, "a None __len__");
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(VoidBool{}); }, "a None __bool__");
    check(!::tpy::truthy(EnumLen{Num::ZERO}) && ::tpy::truthy(EnumLen{Num::ONE}), "an IntEnum __len__ is an integer");
    check(!::tpy::truthy(AnyBool{false}) && ::tpy::truthy(AnyBool{true}), "an Any holding a bool");
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(AnyIntBool{}); }, "an Any holding no bool");
    check_raises<::tpy::TypeError>([] { return ::tpy::truthy(IndexIndexLen{}); },
                                   "__index__ is applied one step");
    check_raises<::tpy::ValueError>([] { return ::tpy::truthy(binding::NegFreeLen{}); }, "a free negative __len__");
    check(::tpy::truthy(binding::IntFreeBool{}), "a free __bool__ returning int converts");
    check_raises<::tpy::ValueError>(
        [] { return ::tpy::truthy(BigLen{-(::tpy::BigInt(1) << 70)}); }, "a huge negative BigInt __len__");

    // the C++ type's own truth, in its order
    check(::tpy::truthy(cxx::BoolAndConv{}), "explicit operator bool before a __bool__ member");
    check(!::tpy::truthy(cxx::ConvAndLen{}), "explicit operator bool before __len__");
    check(!::tpy::truthy(cxx::FreeAndLen{}), "a host's free __bool__ before __len__");
    check(!::tpy::truthy(cxx::FreeExplicitAndLen{}), "a free __bool__ with an explicit-bool result");
    check(::tpy::truthy(cxx::VariantNamedHost{}), "a std::variant `value` is no recursive-union wrapper");
    check(!::tpy::truthy(cxx::OnlyConv{false}) && ::tpy::truthy(cxx::OnlyConv{true}),
          "explicit operator bool");

    // the caller of a test the compiler built: an Any box
    {
        bind::SizeBag empty{0};
        check(::tpy::truthy(empty), "the C++ type alone answers True for it");
        ::tpy::Any a = ::tpy::make_any(empty, size_pred);
        ::tpy::Any b = a;
        check(!::tpy::truthy(a) && !::tpy::truthy(b), "an Any cell keeps the test it was boxed with");
    }

    // optionals, pointers, unions
    check(!::tpy::truthy(std::optional<int32_t>{}) && !::tpy::truthy(std::optional<int32_t>{0})
          && ::tpy::truthy(std::optional<int32_t>{3}), "Optional value");
    check(!::tpy::truthy(std::optional<std::string>{""}) && ::tpy::truthy(std::optional<std::string>{"a"}),
          "Optional str");
    check(!::tpy::truthy(std::optional<Flag>{Flag{false}}), "Optional record payload");
    check(!::tpy::truthy(std::optional<std::tuple<>>{std::tuple<>{}}), "Optional empty tuple");
    {
        Flag f{false};
        Flag t{true};
        Flag* null = nullptr;
        check(!::tpy::truthy(null) && !::tpy::truthy(&f) && ::tpy::truthy(&t), "pointer: null, falsy, truthy");
        const Flag* cf = &t;
        check(::tpy::truthy(cf), "const pointer");
        int zero = 0;
        void* vp = &zero;
        check(::tpy::truthy(vp) && !::tpy::truthy(static_cast<void*>(nullptr)), "void* is non-null only");
        bool (*fp)() = &fn;
        check(::tpy::truthy(fp), "function pointer is non-null only");
        const char* cs = "";
        check(::tpy::truthy(cs), "a C string's pointee is a char: non-null is true");
        Counting c;
        check(!::tpy::truthy(&c) && c.calls == 1, "a mutable pointee runs its mutating __bool__");
        Opaque* handle = reinterpret_cast<Opaque*>(&c);
        Opaque* no_handle = nullptr;
        check(::tpy::truthy(handle) && !::tpy::truthy(no_handle), "an incomplete pointee: its null test only");
        int32_t row[2] = {0, 0};
        int32_t (*rp)[2] = &row;
        check(::tpy::truthy(rp) && !::tpy::truthy(static_cast<int32_t (*)[2]>(nullptr)),
              "a C array pointee no truth operation takes: its null test only");
    }
    {
        ::tpy::Union<int32_t, std::string> u = std::string("");
        check(!::tpy::truthy(u), "union: active str member");
        u = int32_t{4};
        check(::tpy::truthy(u), "union: active int member");
        std::variant<std::monostate, Flag> v;
        check(!::tpy::truthy(v), "variant holding None");
        Flag f{true};
        ::tpy::Union<Flag*, Bag*> pu = &f;
        check(::tpy::truthy(pu), "pointer union");
    }

    // Own[@dynamic P]
    {
        std::unique_ptr<DynTruth> p = std::make_unique<FalsyImpl>();
        check(!::tpy::truthy(p), "Own[@dynamic P]: the protocol's __bool__");
        std::unique_ptr<DynTruth> none;
        check(!::tpy::truthy(none), "a null owner is false");
        std::unique_ptr<DynNoTruth> q = std::make_unique<NoTruthImpl>();
        check_raises<::tpy::TypeError>([&] { return ::tpy::truthy(q); },
                                       "a protocol with no __bool__ does not guess");
        NoTruthImpl impl;
        const DynNoTruth& r = impl;
        check_raises<::tpy::TypeError>([&] { return ::tpy::truthy(r); },
                                       "a protocol reference with no __bool__");
    }

    // Any payloads
    {
        check(!::tpy::truthy(::tpy::make_any(std::string(""))) && ::tpy::truthy(::tpy::make_any(int32_t{3})),
              "Any payloads");
        check(!::tpy::truthy(::tpy::make_any(std::optional<Counting>{})), "Any: an absent optional is false");
        check_raises<::tpy::TypeError>([] { return ::tpy::truthy(::tpy::make_any(Counting{})); },
                                       "Any: a mutating __bool__ raises when tested");
        // the qualified calls inside truthy find the Any overload
        std::optional<::tpy::Any> none;
        std::optional<::tpy::Any> zero = ::tpy::make_any(int32_t{0});
        check(!::tpy::truthy(none) && !::tpy::truthy(zero), "Optional[Any]");
        ::tpy::Any one = ::tpy::make_any(int32_t{1});
        ::tpy::Any* p = &one;
        check(::tpy::truthy(p) && !::tpy::truthy(static_cast<::tpy::Any*>(nullptr)), "a pointer to Any");
        std::vector<::tpy::Any> xs;
        xs.push_back(::tpy::make_any(int32_t{0}));
        check(!::tpy::builtin_all(xs) && !::tpy::builtin_any(xs), "all / any over Any elements");
        ::tpy::Union<int32_t, ::tpy::Any> u = ::tpy::make_any(std::string(""));
        check(!::tpy::truthy(u), "a union with an Any member");
    }

    // the round-3 runtime arms
    {
        check(::tpy::truthy(bind::ToInt{}), "an implicit integer conversion is no truth of its own");
        std::vector<int32_t> xs{0, 1};
        check(::tpy::builtin_any(xs) && !::tpy::builtin_all(xs), "all / any keep their one-argument form");
        auto on = [](const bind::UnusedBool& t) -> bool { return t.on; };
        ::tpy::Any a = ::tpy::make_any(bind::UnusedBool{false}, on);
        check(!::tpy::truthy(a), "an Any cell builds only the passed truth slot");
        auto refused = [](const Plain&) -> bool { return ::tpy::truth_raise("refused"); };
        check_raises<::tpy::TypeError>([&] { return ::tpy::truthy(::tpy::make_any(Plain{}, refused)); },
                                       "a box whose class refuses the call raises when tested");
    }

    // a recursive union alias's wrapper
    {
        Tree zero{int32_t{0}};
        Tree empty{std::vector<Tree>{}};
        Tree full{std::vector<Tree>{zero}};
        check(!::tpy::truthy(zero) && !::tpy::truthy(empty) && ::tpy::truthy(full), "recursive union wrapper");
    }

    // the result checks of a truth test built as the explicit call
    {
        check(!::tpy::len_truth(int64_t{0}) && ::tpy::len_truth(int64_t{1} << 40), "len_truth at the result's own width");
        check_raises<::tpy::ValueError>([] { return ::tpy::len_truth(int32_t{-1}); }, "len_truth of a negative length");
        check(::tpy::len_truth(std::optional<int32_t>{3}), "len_truth through an Optional result");
        const int32_t three = 3;
        check(::tpy::len_truth(&three), "len_truth through a borrowed Optional result");
        check_raises<::tpy::TypeError>([] { return ::tpy::len_truth(static_cast<const int32_t*>(nullptr)); },
                                       "len_truth of a None borrowed result");
        check_raises<::tpy::TypeError>([] { return ::tpy::len_truth(std::optional<int32_t>{}); },
                                       "len_truth of a None result");
        check(!::tpy::len_truth(::tpy::make_any(::tpy::BigInt(0))), "len_truth through an Any result");
        check(::tpy::index_truth(int32_t{2}) && !::tpy::index_truth(false), "index_truth of an integer");
        check_raises<::tpy::TypeError>([] { return ::tpy::index_truth(1.5); }, "index_truth of a float");
        check(::tpy::bool_result_truth(std::optional<bool>{true}), "bool_result through an Optional bool");
        check_raises<::tpy::TypeError>([] { return ::tpy::bool_result_truth(int32_t{1}); }, "bool_result of an int");
    }

    // a boxed payload read as a length: its class's `__index__` is only the
    // one the compiler passes
    {
        auto idx = [](auto&& r) -> int32_t { return r.to_index(); };
        ::tpy::Any boxed = ::tpy::make_any(bind::RenamedIdx{0}, ::tpy::truth_default, idx);
        check(!::tpy::any_length_nonzero(boxed, false), "a boxed class's resolved __index__");
        check_raises<::tpy::TypeError>([&] { return ::tpy::any_length_nonzero(boxed, true); },
                                       "an __index__ result's own __index__ is never called");
        ::tpy::Any bare = ::tpy::make_any(bind::RenamedIdx{4});
        check_raises<::tpy::TypeError>([&] { return ::tpy::any_length_nonzero(bare, false); },
                                       "a boxed class with no resolved __index__");
        check(::tpy::any_length_nonzero(::tpy::make_any(int32_t{4}), false), "a boxed integer");
    }
    return failures == 0 ? 0 : 1;
}
