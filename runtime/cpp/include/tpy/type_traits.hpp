/**
 * TurboPython Runtime - Type Traits
 *
 * Compile-time type classification for value vs reference semantics.
 */

#pragma once

#include <algorithm>
#include <array>
#include <concepts>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <iterator>
#include <memory>
#include <optional>
#include <ranges>
#include <span>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace tpy {

// Forward declaration for BigInt specialization
class BigInt;

// A pointer to one object, which every runtime overload reads through: its
// pointee's text, hash or length, `None` when null -- never its address. A
// `char*` included: a string literal reaches the runtime as a `const
// char[N]` array (or the compiler's `std::string_view`), never as a bare
// pointer. Never an opaque `void*`.
template<typename T>
concept object_pointer = std::is_pointer_v<T>
                         && !std::is_void_v<std::remove_pointer_t<T>>;

// --- Type trait for value vs reference semantics ---

/**
 * is_value_type - Type trait for determining copy vs reference semantics.
 *
 * Value types (primitives) are returned by copy when accessed from containers.
 * Object types (records, nested containers) are returned by reference.
 */
// Enums are decided by kind, not one specialization per enum: every TPy enum
// (and every @native enum binding a C/C++ one) is a value type in
// `tpyc/type_def_registry.py`, and no TPy reference type renders as a C++ enum.
template<typename T> struct is_value_type : std::bool_constant<std::is_enum_v<T>> {};

// const-qualified types share their unqualified value-ness, so a readonly
// `*args` param lowered to `varargs<const T>` selects the same specialization
// (value vs dual-mode) as the mutable `varargs<T>`.
template<typename T> struct is_value_type<const T> : is_value_type<T> {};

// The value-type rows below are the ones whose type has no defining header of
// ours: the std:: and builtin types, plus val_or_ref, defined here. A TPy
// runtime type declares its own value-ness -- and the Send / Sync overrides
// that go with it -- next to its definition: span_iter.hpp, slice.hpp,
// range.hpp, varargs.hpp, dict_ops.hpp. (The is_send / is_sync rows for
// ordered_map / ordered_set are still here behind forward declarations; they
// are reference types, so they have no value-type row to travel with.)

// Primitive value types
template<> struct is_value_type<int8_t> : std::true_type {};
template<> struct is_value_type<int16_t> : std::true_type {};
template<> struct is_value_type<int32_t> : std::true_type {};
template<> struct is_value_type<int64_t> : std::true_type {};
template<> struct is_value_type<uint8_t> : std::true_type {};
template<> struct is_value_type<uint16_t> : std::true_type {};
template<> struct is_value_type<uint32_t> : std::true_type {};
template<> struct is_value_type<uint64_t> : std::true_type {};
template<> struct is_value_type<bool> : std::true_type {};
template<> struct is_value_type<char> : std::true_type {};
template<> struct is_value_type<double> : std::true_type {};
template<> struct is_value_type<float> : std::true_type {};
template<> struct is_value_type<std::string> : std::true_type {};
template<> struct is_value_type<std::string_view> : std::true_type {};
template<> struct is_value_type<BigInt> : std::true_type {};
// std::monostate -- TPy NoneType at value-bearing positions (e.g. Future[None]).
// Pure unit type, trivially copyable; passes through containers and generics
// the same way primitives do.
template<> struct is_value_type<std::monostate> : std::true_type {};

// A borrowed view is copied, not aliased, at a generic slot. One row covers
// two TypeDefs -- Span[T] and Span[readonly[T]]; BytesView is its own type
// (buffer_types.hpp). `tests/test_runtime_value_type_parity.py` holds every
// such row (here and in the defining headers) against the registry, with the
// two C++ types that cannot be decided at all.
template<typename T, std::size_t E> struct is_value_type<std::span<T, E>> : std::true_type {};

// Tuples are value types (immutable in Python, always copied/moved)
template<typename... Ts> struct is_value_type<std::tuple<Ts...>> : std::true_type {};

// val_or_ref<T> is a lightweight pointer/value wrapper, always passed by value
template<typename T> struct val_or_ref;
template<typename T> struct is_value_type<val_or_ref<T>> : std::true_type {};

// own_arg<X> -- a generic's type argument `Own[X]` (`take[Own[P]]`,
// `app(mk, q)` binding `R = Own[P]`): the instantiation owns where its text
// says `T`. Never a C++ object type, so it stays incomplete; each form trait
// below gives it the owned arm the hand-written `Own[X]` twin spells.
// Sema writes the tag only where `Own[X]` is not plain `X` (a by-value
// scalar such as `int32` owns either way).
template<typename X> struct own_arg;

// part_own_arg<std::tuple<Ts...>, M...> -- a tuple type argument whose
// element i is owned where M[i] is 1 and lent otherwise (`tuple[Own[R], Q]`,
// which shares its storage spelling with `tuple[R, Q]` but not its twin's
// forms). The mask rides at the top of the argument: an element tag inside
// the `std::tuple` would instantiate with it. Incomplete, like own_arg; its
// storage is the tuple.
template<typename Tup, int... M> struct part_own_arg;

namespace detail {
    template<typename T> struct own_arg_peel { using type = T; };
    template<typename Tup, int... M> struct own_arg_peel<part_own_arg<Tup, M...>> { using type = Tup; };
    template<typename Tup, int... M> struct own_arg_peel<const part_own_arg<Tup, M...>> { using type = Tup; };
    // `T := readonly[C]` (`const C`): storage owns a mutable `C`, as the
    // twin's `readonly[C]` field / element does.
    template<typename T> struct own_arg_peel<const T> { using type = T; };
    template<typename X> struct own_arg_peel<own_arg<X>> { using type = X; };
    template<typename X> struct own_arg_peel<const own_arg<X>> { using type = const X; };
    template<typename T> inline constexpr bool is_own_arg = false;
    template<typename X> inline constexpr bool is_own_arg<own_arg<X>> = true;
    template<typename X> inline constexpr bool is_own_arg<const own_arg<X>> = true;
    template<typename T> inline constexpr bool always_false = false;
}

// The storage form of a generic `T`: what a container element, a field or
// a concept test holds -- `X` at `own_arg<X>`, `T` otherwise.
template<typename T> using storage_t = typename detail::own_arg_peel<T>::type;

// `Unowned(T)` as a type argument handed on: `X` at `own_arg<X>`, but
// `const C` (`T := readonly[C]`) stays const -- the callee's parameter
// borrows it const, as the twin's does.
namespace detail {
    template<typename T> struct unowned_peel { using type = T; };
    template<typename X> struct unowned_peel<own_arg<X>> { using type = X; };
    template<typename X> struct unowned_peel<const own_arg<X>> { using type = const X; };
}
template<typename T> using unowned_t = typename detail::unowned_peel<T>::type;

// A deduced borrow of an open `T`'s element (a loop variable `auto&&`, a
// tuple-unpack head, a frame pointer over `begin_elem_t`): `R` is what the
// deduction gives -- `X&`, `X&&`, `X*` or a pointee `X` -- made const where
// the borrow form `B` (`unowned_t<T>`) is. `list[T]` stores `C` at
// `T := readonly[C]`, so the deduction alone would drop the const; at every
// other `T` it is `R` itself.
namespace detail {
    template<bool Const, typename R> struct borrow_like { using type = R; };
    template<typename R> struct borrow_like<true, R> { using type = const R; };
    template<typename X> struct borrow_like<true, X&> { using type = const X&; };
    template<typename X> struct borrow_like<true, X&&> { using type = const X&&; };
    template<typename X> struct borrow_like<true, X*> { using type = const X*; };
}
template<typename B, typename R>
using borrow_like_t = typename detail::borrow_like<std::is_const_v<B>, R>::type;

// `readonly[T]` handed on as a type argument: the twin's `readonly[X]` --
// `const X` at a reference X, plain `X` at a value one.
template<typename T> using readonly_arg_t = std::conditional_t<
    is_value_type<std::remove_const_t<unowned_t<T>>>::value,
    std::remove_const_t<unowned_t<T>>, const unowned_t<T>>;

template<typename T>
inline constexpr bool is_own_arg_v = detail::is_own_arg<T>;

// A trait that asks the value-ness of the owned tag itself has no owned arm:
// fail its instantiation here rather than answer `false` and form an
// `own_arg<X>*` or `own_arg<X>&` downstream.
template<typename X> struct is_value_type<own_arg<X>> {
    static_assert(detail::always_false<X>,
                  "own_arg<X> reached a form trait without an owned arm; "
                  "ask storage_t<T> or add the arm");
};

template<typename T>
inline constexpr bool is_value_type_v = is_value_type<T>::value;

// A generic argument may arrive in its borrow slot (`val_or_ref<X>`, itself a
// value), so the two marker concepts answer by the slot's referent -- which
// keeps them mutually exclusive.
namespace detail {
    template<typename T> struct slot_referent { using type = T; };
    template<typename T> struct slot_referent<val_or_ref<T>> { using type = T; };
}

// C++ concept for the ValueType marker protocol
template<typename T>
concept ValueType =
    is_value_type_v<typename detail::slot_referent<
        std::remove_cv_t<storage_t<std::remove_cv_t<T>>>>::type>;

// C++ concept for the ReferenceType marker protocol. Sema decides which types
// conform; this refuses only a value type.
template<typename T>
concept ReferenceType = !ValueType<T>;

// A record tpyc compiled, as opposed to a runtime or @native type.
template<typename T>
inline constexpr bool is_tpy_record_v =
    requires { std::remove_cvref_t<T>::__tpy_class_name__; };

// C++ concept for the Copyable marker protocol. Maps to copy-constructibility,
// which is the operation a generic method like Box[T].clone() actually needs.
// std::copy_constructible would also require move-constructibility; we want
// just the copy step here, so check the trait directly. Two theoretical edge
// cases the trait admits but std::copy_constructible would reject: types with
// an `explicit`-only copy ctor (direct-init works, copy-init doesn't) and
// types that are copy-constructible but not destructible. Neither pattern is
// generated by TPy today; if @native ever introduces one, switch to the
// standard concept or add a static_assert in the requires-clause emit path.
template<typename T>
concept Copyable = std::is_copy_constructible_v<storage_t<T>>;

// C++ concept for the Default marker protocol: zero-argument construction
// of the type `T` holds (`X` at `T = Own[X]`).
template<typename T>
concept Default = std::default_initializable<storage_t<T>>;

// A call through an `Fn[[...], R]` parameter returns what the slot takes:
// convertible to its storage form (`X` at `R = Own[X]`).
template<typename Got, typename R>
concept returns_form = std::convertible_to<Got, storage_t<R>>;

// --- Ranges a consumer iterates directly ---

// A standard input range a consumer (sum, list(), str.join, extend, ...) may
// iterate through begin()/end(). A class declaring `tpy_iter_dunder` iterates
// by its own `__iter__` although it inherits a range -- the compiler declares
// it on a `class L(list[T])` that overrides `__iter__`, whose override every
// Python consumer calls.
template<typename R>
concept iterates_by_dunder = requires { typename std::remove_cvref_t<R>::tpy_iter_dunder; };

template<typename R>
concept native_input_range = std::ranges::input_range<R> && !iterates_by_dunder<R>;

// --- Lossless entry conversion ---

namespace detail {
template<typename From, typename To>
constexpr bool widens_scalar() {
    if constexpr (std::is_same_v<From, To>) {
        return true;
    } else if constexpr (!std::is_arithmetic_v<From>
                         || !std::is_arithmetic_v<To>
                         || std::is_same_v<From, bool>
                         || std::is_same_v<To, bool>) {
        return false;
    } else if constexpr (std::is_floating_point_v<From>
                         || std::is_floating_point_v<To>) {
        return std::is_floating_point_v<From> && std::is_floating_point_v<To>
            && sizeof(To) >= sizeof(From);
    } else if constexpr (std::is_signed_v<From> == std::is_signed_v<To>) {
        return sizeof(To) >= sizeof(From);
    } else {
        return std::is_unsigned_v<From> && sizeof(To) > sizeof(From);
    }
}
}  // namespace detail

/**
 * widens_to - whether every value of `From` converts to `To` unchanged: the
 * same type, an integer to one of its signedness at least as wide, an
 * unsigned integer to a strictly wider signed one, a floating type to one at
 * least as wide, and a tuple member by member. An integer to a floating type
 * is not one (int64 rounds in a double), nor is any container, `bool` or
 * class conversion: an update between two containers converts its entries
 * only where sema decided the source narrower than the target.
 */
template<typename From, typename To>
struct widens_to : std::bool_constant<detail::widens_scalar<From, To>()> {};

template<typename... From, typename... To>
    requires (sizeof...(From) == sizeof...(To))
struct widens_to<std::tuple<From...>, std::tuple<To...>>
    : std::bool_constant<(widens_to<From, To>::value && ...)> {};

template<typename From, typename To>
inline constexpr bool widens_to_v = widens_to<From, To>::value;

// --- Thread safety markers ---

/**
 * is_send - Type trait for thread-safe ownership transfer.
 *
 * Send types can be safely moved to another thread. All value types are Send
 * by default. Raw pointers and non-owning views are not Send.
 * Sema owns the authoritative per-type answer; codegen-emitted per-record
 * specializations mirroring it are deferred until hand-written C++ needs
 * to constrain on user records.
 */
template<typename T> struct is_send : is_value_type<T> {};

// Pointers are not Send (raw pointer, no ownership guarantee)
template<typename T> struct is_send<T*> : std::false_type {};
template<typename T> struct is_send<const T*> : std::false_type {};

// string_view is not Send (borrows from another string)
template<> struct is_send<std::string_view> : std::false_type {};

// span is not Send (non-owning view of another container's storage)
template<typename T, std::size_t E> struct is_send<std::span<T, E>> : std::false_type {};

// Containers: Send if elements are Send
template<typename T, typename A> struct is_send<std::vector<T, A>> : is_send<T> {};
template<typename T, std::size_t N> struct is_send<std::array<T, N>> : is_send<T> {};

// Forward declarations for container specializations
template<typename K, typename V> class ordered_map;
template<typename T> class ordered_set;

// ordered_map: Send if both key and value are Send
template<typename K, typename V>
struct is_send<ordered_map<K, V>>
    : std::bool_constant<is_send<K>::value && is_send<V>::value> {};

// ordered_set: Send if element is Send
template<typename T>
struct is_send<ordered_set<T>> : is_send<T> {};

template<typename T>
concept Send = is_send<storage_t<T>>::value;

/**
 * is_sync - Type trait for thread-safe shared access.
 *
 * Sync types can be safely referenced from multiple threads. Immutable types
 * are Sync. Mutable containers (vector, ordered_map) are not Sync.
 * Sema owns the authoritative per-type answer; see is_send above for the
 * per-record mirror status.
 */
template<typename T> struct is_sync : is_value_type<T> {};

// Mutable pointers are not Sync
template<typename T> struct is_sync<T*> : std::false_type {};
// Const pointers are Sync if the pointee is Sync
template<typename T> struct is_sync<const T*> : is_sync<T> {};

// Mutable containers are not Sync
template<typename T, typename A> struct is_sync<std::vector<T, A>> : std::false_type {};
template<typename K, typename V> struct is_sync<ordered_map<K, V>> : std::false_type {};
template<typename T> struct is_sync<ordered_set<T>> : std::false_type {};
template<typename T, std::size_t N> struct is_sync<std::array<T, N>> : is_sync<T> {};

// Mutable span is not Sync; a read-only span is Sync if the element is
template<typename T, std::size_t E> struct is_sync<std::span<T, E>> : std::false_type {};
template<typename T, std::size_t E> struct is_sync<std::span<const T, E>> : is_sync<T> {};

template<typename T>
concept Sync = is_sync<storage_t<T>>::value;

// Dispatched through impl structs so `T = void` can be specialized;
// `val_or_ref_t<void> = void` lets `def f[T] -> T` instantiate with
// T=None (the naked `std::conditional_t<..., void, void&>` form would
// substitute to ill-formed `void&`).
namespace detail {
    template<typename T> struct val_or_ref_impl       { using type = std::conditional_t<is_value_type<T>::value, T,        T&>; };
    template<typename T> struct val_or_cref_impl      { using type = std::conditional_t<is_value_type<T>::value, T,        const T&>; };
    template<typename T> struct param_val_or_ref_impl { using type = std::conditional_t<is_value_type<T>::value, T,        T&>; };

    template<> struct val_or_ref_impl<void>       { using type = void; };

    // At `T = Own[X]` a result hands over: the twin's `-> Own[X]` by value
    // (`unique_ptr<X>` for a @dynamic base), in mutable and const slots alike.
    template<typename X> struct val_or_ref_impl<own_arg<X>>;
    template<typename X> struct val_or_cref_impl<own_arg<X>>;
    template<typename X> struct param_val_or_ref_impl<own_arg<X>>;
    template<> struct val_or_cref_impl<void>      { using type = void; };
    template<> struct param_val_or_ref_impl<void> { using type = void; };

    // `std::string` is TPy `str` and nothing else (TPy `String` is
    // `tpy::String`), so a generic slot at it takes the twin's parameter form:
    // the view, not an owned `std::string` the caller would have to
    // materialize. The bytes sibling of this row lives in buffer_types.hpp,
    // next to `tpy::Bytes`.
    template<> struct param_val_or_ref_impl<std::string> {
        using type = std::string_view;
    };

    // The value types whose hand-written parameter is a const reference
    // (`TypeDef.param_passing` CONST_REF, a tuple's `_param_spelling`): a
    // generic slot at one of them takes that form too, so it neither copies
    // where the twin borrows nor differs from it. `String`'s row lives in
    // buffer_types.hpp, next to `tpy::String`.
    // A pointer (`Ptr[T]`) is a value its hand-written twin passes and
    // returns by value (`A*`): a generic slot at it does the same, so a
    // fresh pointer binds it and a closure captures the pointer, not the
    // caller's variable holding it.
    template<typename T> struct val_or_ref_impl<T*>       { using type = T*; };
    template<typename T> struct val_or_cref_impl<T*>      { using type = T*; };
    template<typename T> struct param_val_or_ref_impl<T*> { using type = T*; };

    template<> struct param_val_or_ref_impl<BigInt> {
        using type = const BigInt&;
    };
    template<typename... Ts> struct param_val_or_ref_impl<std::tuple<Ts...>> {
        using type = const std::tuple<Ts...>&;
    };
}

template<typename T> using val_or_ref_t       = typename detail::val_or_ref_impl<T>::type;
template<typename T> using val_or_cref_t      = typename detail::val_or_cref_impl<T>::type;
template<typename T> using param_val_or_ref_t = typename detail::param_val_or_ref_impl<T>::type;

// A generic `T` parameter slot holds a value of its storage type -- at
// `T = Own[X]`, and at a value instantiation whose parameter form is by value
// (`int32_t`, a ValueType record) -- rather than borrowing the caller's (a
// reference, or a view such as `string_view` at `str`). `param_handoff`
// below moves such a slot where the hand-written twin moves its by-value
// parameter: a hand-off, a direct `return x;`. Both operands are
// instantiated: the owned tag's own `param_val_or_ref_impl` row keeps it away
// from `is_value_type`. A value with no move constructor (a `@nomove`
// binding) keeps its copy.
template<typename T>
inline constexpr bool param_holds_value_v =
    is_own_arg_v<T>
    || (std::is_same_v<param_val_or_ref_t<T>, storage_t<T>>
        && std::is_move_constructible_v<storage_t<T>>);

// What a closure holds of a `T` parameter declared `P`: a value of its own (the
// parameter may be a view or a reference the call ends), or the caller's object
// through the parameter's own reference, so its const-ness stays the signature's.
// A struct because an init-capture deduces a value; this keeps the reference arm
// with one spelling. The forwarding ctor, not brace-init: `string_view` converts
// to `std::string` only explicitly. A parameter passed as `X&&` owns its value,
// so the closure holds an `X` of its own: `T = Own[X]` shows through `P` only,
// as the first argument is the storage form (`X`).
template<typename T, typename P>
struct capture_slot {
    std::conditional_t<is_value_type<T>::value, val_or_ref_t<T>,
                       std::conditional_t<std::is_rvalue_reference_v<P>,
                                          std::remove_cvref_t<P>, P>> v;
    template<typename U>
        requires (!std::same_as<std::remove_cvref_t<U>, capture_slot>)
    explicit capture_slot(U&& u) : v(std::forward<U>(u)) {}
};

// Tuple-element borrow form for a generic T -- the pointer sibling of
// val_or_ref_t. A reference can't be a std::tuple member and the concrete
// tuple borrow form is std::tuple<..., T*>, so generic tuple slots use a bare
// pointer for non-value Ts (value Ts stay by value). This keeps a generic
// `tuple[T, ...]` param/return ABI-compatible with concrete pointer-form
// tuples at instantiation.
// At `T = Own[X]` the element owns (the twin's `tuple[Own[X], ...]` holds
// `X`); that arm sits beside the other owned arms below.
namespace detail {
    template<typename T> struct val_or_ptr_impl  { using type = std::conditional_t<is_value_type<T>::value, T, T*>; };
    template<typename T> struct val_or_cptr_impl { using type = std::conditional_t<is_value_type<T>::value, T, const T*>; };
    template<> struct val_or_ptr_impl<void>  { using type = void; };
    template<> struct val_or_cptr_impl<void> { using type = void; };
}
template<typename T> using val_or_ptr_t  = typename detail::val_or_ptr_impl<T>::type;
template<typename T> using val_or_cptr_t = typename detail::val_or_cptr_impl<T>::type;

// The `T | None` form for a generic T -- the nullable sibling of
// val_or_ptr_t, at a parameter, a result and a local alike. A value T takes
// std::optional<T> by value, which is what the monomorphic twin
// (`int32 | None`) takes and returns, so a caller passes and binds the value
// exactly as it would with the twin. A reference T stays a pointer, so a
// mutation through the slot is visible to the caller (std::optional<T> would
// copy it).
// At `T = Own[X]` the slot owns its payload, as the twin's `Own[X] | None`
// (`std::optional<X>`): a borrow there would let the body write through to an
// object the caller handed over.
namespace detail {
    template<typename T> struct opt_val_or_ptr_impl  { using type = std::conditional_t<is_value_type<T>::value, std::optional<T>, T*>; };
    template<typename T> struct opt_val_or_cptr_impl { using type = std::conditional_t<is_value_type<T>::value, std::optional<T>, const T*>; };
    template<typename X> struct opt_val_or_ptr_impl<own_arg<X>>  { using type = std::optional<X>; };
    template<typename X> struct opt_val_or_cptr_impl<own_arg<X>> { using type = std::optional<X>; };
}
template<typename T> using opt_val_or_ptr_t  = typename detail::opt_val_or_ptr_impl<T>::type;
template<typename T> using opt_val_or_cptr_t = typename detail::opt_val_or_cptr_impl<T>::type;

template<typename T> inline constexpr bool is_std_optional_v = false;
template<typename X> inline constexpr bool is_std_optional_v<std::optional<X>> = true;

template<class... Ts> struct Union;
struct Any;

// Here, beside `Union`'s forward declaration, so the traits below can ask
// it before union_type.hpp defines `Union`.
// Whether `T` is a `Union` specialization (not merely a `std::variant`).
template<class T> struct is_tpy_union : std::false_type {};
template<class... Ts> struct is_tpy_union<Union<Ts...>> : std::true_type {};
template<class T> inline constexpr bool is_tpy_union_v = is_tpy_union<T>::value;

// The wrapper struct of a recursive union alias (`type Tree = int32 |
// list[Tree]`): its union is the `value` member. The wrapper carries no tag
// of its own; its `variant_type` being a `::tpy::Union` is what tells it
// from a C++ class that happens to declare the same member names.
template<typename T>
concept recursive_union_wrapper = requires {
    typename T::variant_type;
    requires is_tpy_union_v<typename T::variant_type>;
    requires std::same_as<decltype(T::value), typename T::variant_type>;
};

// Whether a value is None to Python: the monostate alternative, or an
// empty optional / null pointer alternative (a type argument that holds
// None, `Tree[int32 | None]`), at any variant or wrapper depth.
template<typename V>
constexpr bool value_is_none(const V& v);

namespace detail {
// Deduce the std::variant a type IS or DERIVES FROM; void for anything else.
// A partial specialisation on `std::variant<Ts...>` misses a derived class,
// and every storage-form union (`::tpy::Union<Ts...>`) is one.
template<typename... Ts> std::variant<Ts...> variant_base_of(const std::variant<Ts...>&);
void variant_base_of(...);
}  // namespace detail

template<typename T>
using variant_base_t =
    decltype(detail::variant_base_of(std::declval<const std::remove_cvref_t<T>&>()));

namespace detail {
template<typename T> inline constexpr bool is_std_variant_v = false;
template<typename... Ts> inline constexpr bool is_std_variant_v<std::variant<Ts...>> = true;

// A union whose alternatives `value_is_none` looks through: a `Union`, a
// `std::variant`; a class only privately or incidentally deriving one is
// not asked.
template<typename V>
inline constexpr bool none_visible_union_v = is_tpy_union_v<V> || is_std_variant_v<V>;

template<typename V>
constexpr bool may_hold_none();
}  // namespace detail

// Whether a value of type `V` can be None to Python at all: what
// `value_is_none` looks through (a pointer's or optional's payload, a
// wrapper's or union's alternatives). A variable template, so a type
// shared by nested wrappers is answered once. Instantiate only where a
// wrapper `V` is complete: the answer is cached.
template<typename V>
inline constexpr bool may_hold_none_v = detail::may_hold_none<std::remove_cv_t<V>>();

namespace detail {
template<typename... Ts>
constexpr bool any_may_hold_none(std::variant<Ts...>*) {
    return (may_hold_none_v<Ts> || ...);
}

template<typename V>
constexpr bool may_hold_none() {
    if constexpr (std::is_void_v<V>) {
        // A `void*` payload (`Ptr[None]`) is no value to look through.
        return false;
    } else if constexpr (std::is_same_v<V, std::monostate> || std::is_pointer_v<V>
                         || is_std_optional_v<V>) {
        return true;
    } else if constexpr (recursive_union_wrapper<V>) {
        return may_hold_none_v<typename V::variant_type>;
    } else if constexpr (none_visible_union_v<V>) {
        return any_may_hold_none(static_cast<variant_base_t<V>*>(nullptr));
    } else {
        return false;
    }
}
}  // namespace detail

template<typename V>
constexpr bool value_is_none(const V& v) {
    if constexpr (std::is_same_v<std::remove_cv_t<V>, std::monostate>) {
        return true;
    } else if constexpr (recursive_union_wrapper<std::remove_cv_t<V>>) {
        if constexpr (may_hold_none_v<V>) {
            return ::tpy::value_is_none(v.value);
        } else {
            return false;
        }
    } else if constexpr (std::is_pointer_v<std::remove_cv_t<V>>) {
        using P = std::remove_cv_t<std::remove_pointer_t<std::remove_cv_t<V>>>;
        if constexpr (may_hold_none_v<P>) {
            return v == nullptr || ::tpy::value_is_none(*v);
        } else {
            return v == nullptr;
        }
    } else if constexpr (is_std_optional_v<std::remove_cv_t<V>>) {
        if constexpr (may_hold_none_v<typename std::remove_cv_t<V>::value_type>) {
            return !v.has_value() || ::tpy::value_is_none(*v);
        } else {
            return !v.has_value();
        }
    } else if constexpr (detail::none_visible_union_v<std::remove_cv_t<V>>) {
        if constexpr (may_hold_none_v<V>) {
            return std::visit([](const auto& a) { return ::tpy::value_is_none(a); },
                              static_cast<const variant_base_t<V>&>(v));
        } else {
            return false;
        }
    } else {
        return false;
    }
}


namespace detail {
    template<typename S> inline constexpr bool union_holds_none_v = false;
    template<typename... Ts> inline constexpr bool union_holds_none_v<Union<Ts...>> =
        (std::is_same_v<Ts, std::monostate> || ...);
    template<typename S> inline constexpr bool union_none_first_v = false;
    template<typename... Ts> inline constexpr bool union_none_first_v<Union<std::monostate, Ts...>> = true;
}

// Read a generic `T | None` slot: `x is not None` is has_value() on the
// optional form, a null test on the pointer form, the None member's absence
// on a union holding None; None itself has no value, and `Any` answers in
// any.hpp. Spelled once here so a generic body's null test is form-neutral.
// A payload that is a wrapper holding None is None too, so every form
// answers as the flattened union does: `value_is_none` decides them all.
template<typename T>
constexpr bool opt_has_value(const T& x) {
    if constexpr (std::is_pointer_v<T> || is_std_optional_v<T>
                  || std::is_same_v<T, std::monostate>
                  || detail::union_holds_none_v<T>) {
        return !::tpy::value_is_none(x);
    } else {
        return x.has_value();
    }
}

// None in the slot form `Slot` of a generic `T | None`, as a value of the
// slot's own type (a declared slot type, so a reference or const on it is
// looked through): the empty Optional, the null pointer, a union's None
// member (the first, as `make_union` orders it), None itself; `Any`'s None
// cell is specialized in any.hpp, since an empty `Any` is the moved-from
// state, not None.
template<typename Slot>
constexpr std::remove_cvref_t<Slot> none_of() {
    using S = std::remove_cvref_t<Slot>;
    if constexpr (!std::is_same_v<S, Slot>) {
        return none_of<S>();
    } else {
        static_assert(is_std_optional_v<S> || std::is_pointer_v<S>
                          || std::is_same_v<S, std::monostate>
                          || detail::union_holds_none_v<S>,
                      "none_of: the slot form holds no None");
        if constexpr (detail::union_holds_none_v<S>) {
            static_assert(detail::union_none_first_v<S>,
                          "none_of: a union slot holds None as its first member");
        }
        return S{};
    }
}

// The narrowed read of a generic `T | None` slot `p` (`x is not None`): the
// payload of the Optional or pointer form; a slot that is T itself (a union
// or `Any` holding None, where `T | None` is T) reads as it is.
template<typename T, typename P>
decltype(auto) opt_payload(P& p) {
    using F = std::remove_const_t<P>;
    if constexpr (std::is_pointer_v<F> || is_std_optional_v<F>) {
        return (*p);
    } else {
        // A union holding None, in its storage or its borrow form.
        static_assert(std::is_same_v<F, std::remove_const_t<storage_t<T>>>
                          || detail::union_holds_none_v<F>,
                      "opt_payload: a slot neither the Optional / pointer form nor T itself");
        return (p);
    }
}

// Unwrap val_or_ref<T> via .get(), pass through plain T unchanged.
template<typename T>
decltype(auto) unwrap_ref(T& v) {
    if constexpr (requires { typename T::is_val_or_ref_tag; }) {
        return v.get();
    } else {
        return (v);
    }
}

// Move-aware unwrap: moves plain values out (for expression-level unwrap
// where the source is temporary), returns reference for val_or_ref.
//
// A val_or_ref over a VALUE payload owns its copy -- the step result is
// consumed here and the wrapper dies with it -- so move that copy out: the
// bare slot spelling hands back a `T&&`, and a slot that only lent an lvalue
// would make every collect/list()/extend copy where the monomorphic twin
// moved. The payload is read through `data_`, not `get()`: a
// `val_or_ref<const X>` stores a mutable `X` but `get()` lends it const,
// which would turn the move into a copy. A const wrapper still copies. A
// REFERENCE payload points at storage someone else owns, so it stays an
// lvalue.
template<typename T>
decltype(auto) unwrap_ref_move(T& v) {
    if constexpr (requires { typename T::is_val_or_ref_tag; }) {
        if constexpr (T::is_val) return std::move(v.data_);
        else return v.get();
    } else {
        return std::move(v);
    }
}

// unwrap_ref_move of a step result that is itself a temporary: an owned payload
// comes back by value, so a caller that keeps it past the full expression
// (`auto&& x = ...`) extends its lifetime instead of naming a dead wrapper.
template<typename T>
    requires(!std::is_lvalue_reference_v<T>)
decltype(auto) unwrap_step(T&& v) {
    using payload = decltype(unwrap_ref_move(v));
    if constexpr (std::is_lvalue_reference_v<payload>) return unwrap_ref_move(v);
    else return std::remove_cvref_t<payload>(unwrap_ref_move(v));
}

namespace detail {
    template<typename Dest, typename S>
    inline constexpr bool opt_wraps_slot_v = false;
    template<typename Dest, typename X>
    inline constexpr bool opt_wraps_slot_v<Dest, std::optional<val_or_ref<X>>> =
        !std::is_same_v<Dest, std::optional<val_or_ref<X>>>;
}

// Convert a nullable source (a `T | None` field, parameter, local or result,
// in either form) into the nullable slot `Dest` names: a value optional, or a
// pointer for a reference payload. Optional to optional forwards, except a
// stored `readonly[X]` wrapper, which reads as its referent (or payload); a
// pointer into an optional copies the pointee, null becoming empty; an
// optional into a pointer lends the payload's address, so only an lvalue
// optional (one that outlives the read) is accepted there. Dest is explicit
// for the same reason to_val_or_ptr's is -- the source alone does not name the
// slot. A bare `nullptr` is not a nullable source: a None at the slot is
// `Dest{}`, and `std::optional<bool>` would otherwise take the null pointer as
// `false`.

template<typename Dest, typename T>
    requires (!is_std_optional_v<Dest>
              || (!std::is_pointer_v<std::remove_cvref_t<T>>
                  && !std::is_null_pointer_v<std::remove_cvref_t<T>>))
Dest to_val_or_ptr(T&& x);

template<typename Dest, typename Src>
    requires (!std::is_null_pointer_v<std::remove_cvref_t<Src>>)
Dest to_opt_form(Src&& s) {
    using S = std::remove_cvref_t<Src>;
    if constexpr (std::is_pointer_v<Dest>) {
        if constexpr (std::is_pointer_v<S>) {
            return s;
        } else {
            static_assert(std::is_lvalue_reference_v<Src&&>,
                          "a borrow slot cannot point into a temporary optional");
            if constexpr (requires { typename S::value_type::is_val_or_ref_tag; }) {
                return s.has_value() ? to_val_or_ptr<Dest>(*s) : nullptr;
            } else {
                return s.has_value() ? &*s : nullptr;
            }
        }
    } else if constexpr (detail::opt_wraps_slot_v<Dest, S>) {
        // A temporary optional's wrapper owns its payload, as the twin's
        // temporary `std::optional<X>` does: it relocates.
        if (s.has_value()) return to_val_or_ptr<Dest>(*std::forward<Src>(s));
        return Dest{};
    } else if constexpr (std::is_pointer_v<S>) {
        if (s != nullptr) return Dest(*s);
        return Dest{};
    } else {
        return Dest(std::forward<Src>(s));
    }
}

// to_opt_form's move sibling: the caller has given up the pointee (or the
// optional), so the payload relocates instead of being copied -- a stored
// `readonly[X]` wrapper's own payload included. Into a pointer slot nothing
// relocates, so it is to_opt_form.
template<typename Dest, typename Src>
    requires (!std::is_null_pointer_v<std::remove_cvref_t<Src>>)
Dest to_opt_form_move(Src&& s) {
    using S = std::remove_cvref_t<Src>;
    if constexpr (std::is_pointer_v<Dest>) {
        return to_opt_form<Dest>(std::forward<Src>(s));
    } else if constexpr (detail::opt_wraps_slot_v<Dest, S>) {
        if (s.has_value()) return to_val_or_ptr<Dest>(std::move(*s));
        return Dest{};
    } else if constexpr (std::is_pointer_v<S>) {
        if (s != nullptr) return Dest(std::move(*s));
        return Dest{};
    } else if constexpr (std::is_lvalue_reference_v<Src&&>
                         && !std::is_const_v<std::remove_reference_t<Src>>) {
        return Dest(std::move(s));
    } else {
        return Dest(std::forward<Src>(s));
    }
}

// Read a generic tuple slot (val_or_ptr_t<T>) as a usable value/reference:
// deref the non-value pointer case, pass value slots through. Constrained to
// lvalues (and pointers, whose deref outlives the call regardless of the
// pointer's own value category): a value-type rvalue would have its T&&
// forwarded out of the call -- a dangling reference to the dead parameter.
template<typename T>
    requires (std::is_lvalue_reference_v<T>
              || std::is_pointer_v<std::remove_cvref_t<T>>)
decltype(auto) tuple_elem_ref(T&& x) {
    using D = std::remove_cvref_t<T>;
    if constexpr (std::is_pointer_v<D>) {
        return (*x);
    } else {
        return std::forward<T>(x);
    }
}

// Build a generic slot value (tuple element or async return payload), with
// the slot type given explicitly (Dest = val_or_ptr_t<T>): borrow into a
// pointer slot by address (pass already-pointer sources through), construct/
// copy/move into a value slot; a `val_or_ref` source whose slot is not the
// wrapper itself passes its referent (or payload). Dest must be explicit -- the source alone
// can't distinguish a `T = val_or_ref<U>` instantiation (value slot
// constructed from U&) from a plain non-value `T = U` (pointer slot taking
// &x). Forwarding reference: a source whose render is an lvalue at an
// object-typed instantiation (a borrow-returning call) may be a prvalue at a
// value-typed one, where the value slot absorbs it; sema's borrow gating
// makes a temporary at a pointer slot unreachable -- the static_assert
// documents that invariant.
template<typename Dest, typename T>
    requires (!is_std_optional_v<Dest>
              || (!std::is_pointer_v<std::remove_cvref_t<T>>
                  && !std::is_null_pointer_v<std::remove_cvref_t<T>>))
Dest to_val_or_ptr(T&& x) {
    using Src = std::remove_cvref_t<T>;
    if constexpr (requires { typename Src::is_val_or_ref_tag; }
                  && !std::is_same_v<Dest, Src>) {
        // A `readonly[X]` argument's wrapper into the twin's `readonly[X] |
        // None` slot: borrow the referent (or the payload) it carries, never
        // the wrapper itself, which may be the callee's by-value parameter. A
        // nested wrapper peels one level per step.
        using In = std::remove_cvref_t<decltype(x.get())>;
        if constexpr (std::is_pointer_v<Dest>
                      && !requires { typename In::is_val_or_ref_tag; }) {
            static_assert(!Src::is_val || std::is_lvalue_reference_v<T>,
                          "borrow slot cannot take a temporary");
            return &x.get();
        } else if constexpr (Src::is_val && !std::is_lvalue_reference_v<T>) {
            // An rvalue wrapper owns its payload: relocate it.
            return to_val_or_ptr<Dest>(unwrap_ref_move(x));
        } else {
            return to_val_or_ptr<Dest>(x.get());
        }
    } else if constexpr (std::is_pointer_v<Dest>) {
        if constexpr (std::is_pointer_v<std::remove_cvref_t<T>>) {
            return x;
        } else {
            static_assert(std::is_lvalue_reference_v<T>,
                          "borrow slot cannot take a temporary");
            return &x;
        }
    } else if constexpr (is_std_optional_v<Dest>) {
        // Direct-init: a view materializes its owner. A nullable source is
        // to_opt_form's (the constraint above): here a pointer would convert
        // silently into `std::optional<bool>` as its null test.
        return Dest(std::forward<T>(x));
    } else {
        return std::forward<T>(x);
    }
}

// The READ-ONLY form of a generic `T` parameter slot -- what a constructor's
// parameter, a `@readonly` method's and an explicit `readonly[T]` spell. Derived
// from the parameter form rather than from `T`: a mutable reference becomes
// const (so a reference type keeps exactly the `const T&` it had), and anything
// else -- a view, a const reference, a by-value scalar -- passes through
// unchanged. Spelling `const T&` directly instead would not bind at the two
// types whose parameter form is a distinct view, and there is nothing for a
// caller inside a generic body to materialize: `T` is not fixed yet.
template <typename T>
using param_val_or_cref_t = std::conditional_t<
    std::is_lvalue_reference_v<param_val_or_ref_t<T>>
        && !std::is_const_v<std::remove_reference_t<param_val_or_ref_t<T>>>,
    const std::remove_reference_t<param_val_or_ref_t<T>>&,
    param_val_or_ref_t<T>>;

// The STORAGE form of a value handed in through a generic `T` parameter slot,
// for the three body positions a borrow form cannot serve: a store into `T`
// storage, an address-of, and a by-value `T` return. Keyed on the constructions
// the C++ type admits (a view-form source is not implicitly convertible to its
// owning form), never on which container T is. A generic tuple element's
// borrow form (`val_or_ptr_t<T>`, a `T*`) copies its pointee: the source only
// lends it, so a moved element read moves at a value instantiation alone.
template <class T, class Src>
storage_t<T> param_to_storage(Src&& s) {
    using S = std::remove_cvref_t<Src>;
    if constexpr (is_own_arg_v<T>) {
        // A borrow read at `T = Own[X]`: the storage copies it, as the twin's
        // `Own[X]` parameter read into storage that is not its last use.
        return param_to_storage<storage_t<T>>(std::forward<Src>(s));
    } else if constexpr (std::is_same_v<S, T*> || std::is_same_v<S, const T*>) {
        return T(*s);
    } else if constexpr (std::is_constructible_v<T, Src&&>) {
        return T(std::forward<Src>(s));
    } else {
        return T(std::begin(s), std::end(s));
    }
}

// param_to_storage at an assignment into existing `T` storage: a source the
// storage assigns from as it is (a value, a `string_view` into
// `std::string`) is handed over unchanged, so the assignment reuses the
// storage; one it does not (a `BytesView` into `Bytes`) is built first.
// The test is on `T&` also where the target is a `std::optional<T>` payload
// slot: optional's converting assignment needs exactly that assignability.
template <class T, class Src>
decltype(auto) param_to_assign(Src&& s) {
    if constexpr (is_own_arg_v<T>) {
        return param_to_assign<storage_t<T>>(std::forward<Src>(s));
    } else if constexpr (std::is_assignable_v<storage_t<T>&, Src&&>) {
        return std::forward<Src>(s);
    } else {
        return param_to_storage<T>(std::forward<Src>(s));
    }
}

// The result form of a by-value `T` return from a source `Src`: a const
// source (a `readonly[T]` parameter) keeps its const at a reference `T`.
template <class T, class Src>
using param_return_t = std::conditional_t<
    std::is_const_v<std::remove_reference_t<Src>>, val_or_cref_t<T>, val_or_ref_t<T>>;

// param_to_storage at a by-value `T` return: a reference instantiation returns
// the borrow unchanged (it must NOT start copying), a value one owns.
template <class T, class Src>
param_return_t<T, Src> param_to_return(Src&& s) {
    if constexpr (std::is_reference_v<val_or_ref_t<T>>) {
        return s;
    } else {
        return param_to_storage<T>(std::forward<Src>(s));
    }
}

// A generic `-> T` result built fresh (a `copy()`, a construction): at a
// reference `T` the result form `val_or_ref_t<T>` would bind the temporary.
// A statement of its own ahead of the `return`, so the returned expression
// keeps its value category (a prvalue is built in place, a local moves).
template <class T>
inline constexpr bool fresh_return_ok_v = !std::is_reference_v<val_or_ref_t<T>>;

template <class T>
constexpr void fresh_return() {
    static_assert(fresh_return_ok_v<T>,
                  "a generic function returning a new value at `-> T` "
                  "cannot be called with T = a class, readonly[...] of one, "
                  "or a list / dict / set: its result would refer to the new "
                  "value, which no longer exists after the return; declare "
                  "`-> Own[T]`, or return the element itself");
}

// A read of a generic `T` parameter at its LAST use into an owning sink: at
// `T = Own[X]` the parameter owns its value, so the sink takes it over (the
// twin's `std::move(x)`); at any other `T` the sink copies, as the twin's
// `out.push_back(x)` / `: v(v)` of a by-value parameter does.
template <class T, class Src>
storage_t<T> param_consume(Src&& s) {
    if constexpr (is_own_arg_v<T> && std::is_lvalue_reference_v<Src>
                  && !std::is_const_v<std::remove_reference_t<Src>>) {
        return storage_t<T>(std::move(s));
    } else {
        return param_to_storage<T>(std::forward<Src>(s));
    }
}

// param_to_return at the parameter's last use: at `T = Own[X]` the result
// takes the parameter's value over; at any other `T`, `param_to_return` (a
// staged or frame-field return copies, as the twin's `V __tpy_ret_0 = x;`).
// The twin's direct `return x;` moves implicitly: that one return spells
// `param_to_return<T>(param_handoff<T>(x))`.
template <class T, class Src>
param_return_t<T, Src> param_to_return_last(Src&& s) {
    if constexpr (is_own_arg_v<T> && std::is_lvalue_reference_v<Src>
                  && !std::is_const_v<std::remove_reference_t<Src>>) {
        return val_or_ref_t<T>(std::move(s));
    } else {
        return param_to_return<T>(std::forward<Src>(s));
    }
}

// An open-result local (`acc = xs[0]; acc = f(acc, x)`) read at its last use,
// into any sink: at `T = Own[X]` with a value storage type the local holds a
// snapshot in a slot of its own, which the sink takes over; at any other `T`
// it is the read as it is, which the sink copies (as the twin's `W acc` local
// is copied at its last use, BUGS.md#owned-viewfam-local-last-use-copies),
// borrows or, where every binding was an open result at `T = Own[X]`, moves.
template <class T, class Src>
decltype(auto) open_local_last(Src&& s) {
    if constexpr (is_own_arg_v<T> && is_value_type_v<storage_t<T>>
                  && std::is_move_constructible_v<storage_t<T>>
                  && std::is_lvalue_reference_v<Src>
                  && !std::is_const_v<std::remove_reference_t<Src>>) {
        return static_cast<std::remove_reference_t<Src>&&>(s);
    } else {
        return std::forward<Src>(s);
    }
}

// An open-result local dead after the read -- the direct `return acc;`, which
// the twin's local moves implicitly: at a value storage type the local's own
// slot moves out; at a reference one it is the read as it is. Lowering emits
// this only for a local no binder aliases (`BindingRepr.open_aliasing`), so
// at a value storage type the pointee is that local's own non-const slot,
// even where the pointer is spelled const after a readonly source.
template <class T, class Src>
decltype(auto) open_local_handoff(Src&& s) {
    if constexpr (is_value_type_v<storage_t<T>>
                  && std::is_move_constructible_v<storage_t<T>>
                  && std::is_lvalue_reference_v<Src>) {
        using V = std::remove_cv_t<std::remove_reference_t<Src>>;
        return static_cast<V&&>(const_cast<V&>(s));
    } else {
        return std::forward<Src>(s);
    }
}

// A read handed to an open-`T` parameter of a callee at the SAME `T`: at
// `T = Own[X]` that parameter owns (`X&&` / `X`), so a read that is not its
// last use hands over a copy (warned at the instantiating call); at any other
// `T` the read passes through unchanged, which a by-value parameter copies
// and a reference one borrows, as at the twin's parameter. A fresh value at
// a mutable reference parameter is lent as an lvalue for the call, as the
// twin's `as_mut_lvalue` argument is: it lives to the end of the call's
// full expression.
template <class T, class Src>
decltype(auto) param_pass(Src&& s) {
    if constexpr (is_own_arg_v<T>) {
        return param_to_storage<storage_t<T>>(std::forward<Src>(s));
    } else if constexpr (!std::is_lvalue_reference_v<Src>
                         && std::is_lvalue_reference_v<param_val_or_ref_t<T>>
                         && !std::is_const_v<std::remove_reference_t<
                             param_val_or_ref_t<T>>>) {
        return static_cast<std::remove_reference_t<Src>&>(s);
    } else {
        return std::forward<Src>(s);
    }
}

// param_pass at the read's last use: at `T = Own[X]` the value moves on; at
// any other `T` the read passes as `param_pass` does, as the twin's `g(x)`.
template <class T, class Src>
decltype(auto) param_pass_last(Src&& s) {
    if constexpr (is_own_arg_v<T> && std::is_lvalue_reference_v<Src>
                  && !std::is_const_v<std::remove_reference_t<Src>>) {
        return static_cast<std::remove_reference_t<Src>&&>(s);
    } else {
        return param_pass<T>(std::forward<Src>(s));
    }
}

// A parameter the compiler hands on where nothing can read it again -- a
// resumable frame's constructor taking it into its field, a shim or adapter
// forwarding its own parameter, a reassigned parameter's prologue: wherever
// the slot holds a value it moves, as the twin's `std::move(x_)`; otherwise
// it passes as `param_pass` does.
template <class T, class Src>
decltype(auto) param_handoff(Src&& s) {
    if constexpr (param_holds_value_v<T> && std::is_lvalue_reference_v<Src>
                  && !std::is_const_v<std::remove_reference_t<Src>>) {
        return static_cast<std::remove_reference_t<Src>&&>(s);
    } else {
        return param_pass<T>(std::forward<Src>(s));
    }
}

// Panic and abort - called on fatal runtime errors. Defined here rather than
// in core.hpp so a TU reaching `slot_write` through this header alone has the
// panic its failed landing ends in.
[[noreturn, gnu::noinline, gnu::cold]] inline void tpy_panic(
    std::string_view msg) {
    std::fputs("TurboPython panic: ", stderr);
    std::fwrite(msg.data(), 1, msg.size(), stderr);
    std::fputc('\n', stderr);
    std::exit(1);
}

namespace detail {
[[noreturn]] inline void land_failed() {
    tpy_panic("moving a value into its storage raised after the old value "
              "was released");
}

// The old payload is gone when this runs: a throw would leave a pointer the
// program published into the slot aimed at nothing, so it panics instead.
template <class T, class Src>
void land(std::optional<T>& slot, Src&& v) {
    try {
        slot.emplace(std::forward<Src>(v));
    } catch (...) {
        land_failed();
    }
}
}  // namespace detail

// The write of a value into an owning slot a local points into (`p =
// &*::tpy::slot_write(__slot_1, v)`). C++ picks the form per payload type: a
// payload that takes an assignment from the source is assigned, so a source
// aliasing the old value stays valid; a pointer is no value here: it would
// convert into `std::optional<bool>` as its null test.
template <class T, class Src>
    requires (std::is_assignable_v<std::optional<T>&, T&&>
              && std::is_assignable_v<std::optional<T>&, Src&&>
              && (std::is_pointer_v<T>
                  || (!std::is_pointer_v<std::remove_cvref_t<Src>>
                      && !std::is_null_pointer_v<std::remove_cvref_t<Src>>)))
std::optional<T>& slot_write(std::optional<T>& slot, Src&& s) {
    slot = std::forward<Src>(s);
    return slot;
}

// A converting source (a `BytesView` into `optional<Bytes>`): built first,
// then assigned, so a view of the old payload is read before it changes.
template <class T, class Src>
    requires (std::is_assignable_v<std::optional<T>&, T&&>
              && !std::is_assignable_v<std::optional<T>&, Src&&>
              && !is_std_optional_v<std::remove_cvref_t<Src>>
              && !std::is_pointer_v<std::remove_cvref_t<Src>>
              && !std::is_null_pointer_v<std::remove_cvref_t<Src>>)
std::optional<T>& slot_write(std::optional<T>& slot, Src&& s) {
    T next(std::forward<Src>(s));
    slot = std::move(next);
    return slot;
}

// A payload without assignment (a raw-lock holder, a frame): the parameter is
// the new value, complete before the old one goes (a prvalue is elided into
// it; anything else is moved, copied or converted while the old one lives).
template <class T>
    requires (!std::is_assignable_v<std::optional<T>&, T&&>)
std::optional<T>& slot_write(std::optional<T>& slot,
                             std::type_identity_t<T> s) {
    slot.reset();
    detail::land(slot, std::move(s));
    return slot;
}

// An optional source into such a payload: its value when engaged; empty
// empties the slot, as `slot = opt` does for an assignable payload.
template <class T, class U>
    requires (!std::is_assignable_v<std::optional<T>&, T&&>)
std::optional<T>& slot_write(std::optional<T>& slot, std::optional<U>&& s) {
    if (!s.has_value()) {
        slot.reset();
        return slot;
    }
    return ::tpy::slot_write(slot, T(std::move(*s)));
}

// A source such a payload builds from only explicitly (a `span` into a holder
// whose converting constructor is `explicit`): the by-value parameter cannot
// take it, so it is built here, while the old payload lives.
template <class T, class Src>
    requires (!std::is_assignable_v<std::optional<T>&, T&&>
              && !is_std_optional_v<std::remove_cvref_t<Src>>
              && std::is_constructible_v<T, Src&&>
              && !std::is_convertible_v<Src&&, T>)
std::optional<T>& slot_write(std::optional<T>& slot, Src&& s) {
    return ::tpy::slot_write(slot, T(std::forward<Src>(s)));
}

namespace detail {
// `reseat_result`'s write: its rvalue source is a call result or a try temp's
// unwrap, never the slot's own payload, so a payload without assignment is
// landed with one move. Only a `T` rvalue lands directly: any other source is
// built into a `T` by `slot_write` first, so a throwing conversion leaves the
// old payload in place rather than terminating with the slot empty.
template <class T, class Src>
std::optional<T>& slot_write_separate(std::optional<T>& slot, Src&& s) {
    if constexpr (std::is_assignable_v<std::optional<T>&, T&&>
                  || !std::is_same_v<Src, T>) {
        return ::tpy::slot_write(slot, std::forward<Src>(s));
    } else {
        slot.reset();
        detail::land(slot, std::move(s));
        return slot;
    }
}
}  // namespace detail

// Whether an open-`T` result binding from `Src` aliases its source: a
// reference at a reference storage type. A raw pointer (`T = Ptr[A]`) is a
// value: the binding copies the pointer, as the twin's `A* best` does.
template <class T, class Src>
inline constexpr bool result_aliases_v =
    std::is_lvalue_reference_v<Src&&> && !is_value_type_v<storage_t<T>>
    && !std::is_pointer_v<storage_t<T>>;

// The binding of a pointer local holding an open `T` result (`acc =
// xs[0]`, `acc = func(acc, x)`), the declaration's and every rebind's: at
// a reference storage type a reference re-points the local, as the twin's
// `P*` local does, and a value lands in the local's slot, which it then
// points at, as the twin's fresh-result slot; at a value storage type
// (`int32`, `str`) the slot holds a snapshot, as the twin's `int32_t acc`.
template <class T, class Ptr, class Slot, class Src>
void reseat_result(Ptr& p, Slot& slot, Src&& s) {
    if constexpr (result_aliases_v<T, Src>) {
        p = &s;
    } else {
        p = &*detail::slot_write_separate(slot, std::forward<Src>(s));
    }
}

// The pointer is const where it aliases a const source (a readonly
// reference at a reference storage type, `const unowned_t<T>* x = ...`);
// a snapshot in the slot is the local's own.
template <class T, class Slot, class Src>
auto init_result(Slot& slot, Src&& s) {
    using P = std::conditional_t<
        result_aliases_v<T, Src>
            && std::is_const_v<std::remove_reference_t<Src>>,
        const unowned_t<T>*, unowned_t<T>*>;
    P p = nullptr;
    reseat_result<T>(p, slot, std::forward<Src>(s));
    return p;
}

// What a write of a fresh value into a generic `T | None` local
// (`opt_val_or_ptr_t<T>`) holds it in, as `std::optional<opt_fresh_slot_t<T>>`:
// at a reference `T` the local is a pointer, and the value lives in this
// storage of the write's own, as in the twin's `P*` local; at a value `T` the
// local holds the value itself, and the storage holds nothing.
template <class T>
using opt_fresh_slot_t = std::conditional_t<
    std::is_pointer_v<opt_val_or_ptr_t<T>>, storage_t<T>, std::monostate>;

// The write of a fresh value -- a `T | None` result or a `T` -- into a generic
// `T | None` local: at the pointer form the value lands in the write's storage
// and the local points at it, at the value form the local takes the value,
// both through `slot_write`. An empty result leaves the pointer form's storage
// alone, since an alias may still point into what an earlier pass put there. A
// pointer is no fresh value: at the value form it would convert into
// `std::optional<bool>` as its null test.
template <class Dest, class Slot, class Src>
    requires (std::is_pointer_v<Dest>
              || (!std::is_pointer_v<std::remove_cvref_t<Src>>
                  && !std::is_null_pointer_v<std::remove_cvref_t<Src>>))
Dest& opt_write_fresh(Dest& dest, std::optional<Slot>& slot, Src&& s) {
    if constexpr (std::is_pointer_v<Dest>) {
        if constexpr (is_std_optional_v<std::remove_cvref_t<Src>>) {
            if (!s.has_value()) return dest = nullptr;
            return dest = &*::tpy::slot_write(slot, *std::forward<Src>(s));
        } else {
            return dest = &*::tpy::slot_write(slot, std::forward<Src>(s));
        }
    } else if constexpr (is_std_optional_v<std::remove_cvref_t<Src>>
                         && !std::is_assignable_v<Dest&, Src&&>) {
        if (!s.has_value()) {
            dest.reset();
            return dest;
        }
        ::tpy::slot_write(dest, *std::forward<Src>(s));
        return dest;
    } else {
        ::tpy::slot_write(dest, std::forward<Src>(s));
        return dest;
    }
}

// The first binding of a generic `T | None` local from a fresh value its
// declaration put in `slot` (`std::optional<storage_t<T>>`): at the pointer
// form the local points into it (null for an empty one), at the value form
// the value moves out into the local.
template <class Dest, class X>
Dest opt_from_fresh(std::optional<X>& slot) {
    if constexpr (std::is_pointer_v<Dest>) {
        return slot.has_value() ? &*slot : nullptr;
    } else {
        return Dest(std::move(slot));
    }
}

// Equality between two spellings of the same generic `T`: `==` where the two
// forms compare, element-wise where they do not (a span against its owning
// container, which the standard leaves to us).
template <class A, class B>
bool eq(const A& a, const B& b) {
    if constexpr (requires { { a == b } -> std::convertible_to<bool>; }) {
        return a == b;
    } else {
        return std::ranges::equal(a, b);
    }
}

/**
 * is_dyn_protocol_base<T> -- true iff T is a TPy @dynamic protocol abstract
 * base. Codegen emits a specialization next to each @dynamic protocol class;
 * default-false primary tolerates incomplete T (recursive type aliases).
 */
template<typename T> struct is_dyn_protocol_base : std::false_type {};

template<typename T>
inline constexpr bool is_dyn_protocol_base_v = is_dyn_protocol_base<T>::value;

/**
 * own_param_t<T> -- C++ parameter shape for a TPy Own[T] slot, picking per T
 * at template instantiation: unique_ptr<T> for abstract @dynamic bases,
 * T&& otherwise. Lazy via alias, so one template body handles all T.
 */
namespace detail {
    // A value type moves in by value -- the twin's `Own[str]` is
    // `std::string`, not `std::string&&`.
    template<typename T> struct own_param_impl {
        using type = std::conditional_t<
            is_dyn_protocol_base_v<T>,
            std::unique_ptr<T>,
            std::conditional_t<is_value_type<T>::value, T, T&&>>;
    };
    // `Own[Own[X]]` is `Own[X]`; `Own[T]` at `T := readonly[C]` owns a `C`,
    // as the twin's `Own[readonly[C]]` does.
    template<typename X> struct own_param_impl<own_arg<X>> : own_param_impl<X> {};
    template<typename T> struct own_param_impl<const T> : own_param_impl<T> {};
}
template<typename T>
using own_param_t = typename detail::own_param_impl<T>::type;

/**
 * own_return_t<T> -- C++ return shape for a TPy Own[T] result.
 *
 * Companion to own_param_t. The param shape uses T&& for concrete T
 * (rvalue ref to a caller-owned object), but T&& can't be a return type
 * without dangling -- callees can't return a reference to their local.
 * own_return_t is the by-value return shape: T for concrete (move),
 * unique_ptr<T> for abstract @dynamic bases (ownership handle).
 */
namespace detail {
    template<typename T> struct own_return_impl {
        using type = std::conditional_t<
            is_dyn_protocol_base_v<T>, std::unique_ptr<T>, T>;
    };
    template<typename X> struct own_return_impl<own_arg<X>> : own_return_impl<X> {};
    template<typename T> struct own_return_impl<const T> : own_return_impl<T> {};

    // The owned arms of the generic slot forms, completed here because they
    // read `own_param_t` / `own_return_t`: a parameter `x: T` at
    // `T = Own[X]` is the twin's `x: Own[X]`, a result its `-> Own[X]`.
    template<typename X> struct val_or_ref_impl<own_arg<X>>  { using type = typename own_return_impl<X>::type; };
    template<typename X> struct val_or_cref_impl<own_arg<X>> { using type = typename own_return_impl<X>::type; };
    template<typename X> struct param_val_or_ref_impl<own_arg<X>> { using type = typename own_param_impl<X>::type; };
    template<typename X> struct val_or_ptr_impl<own_arg<X>>  { using type = typename own_return_impl<X>::type; };
    template<typename X> struct val_or_cptr_impl<own_arg<X>> { using type = typename own_return_impl<X>::type; };
}
template<typename T>
using own_return_t = typename detail::own_return_impl<T>::type;

/**
 * detail::lent<T> -- THE CONCRETE TWIN'S FORM of a generic's type argument
 * T at each signature slot: what `def c(x: X) -> X` prints where the
 * generic `def g[T](x: T) -> T` is instantiated at `T = X`.
 *
 *   param   `x: T`              cparam  `x: readonly[T]` (and `@pure`)
 *   result  `-> T`              elem    `T` as an element of a tuple slot
 *
 * T is the TAGGED type argument the compiler emits: `own_arg<X>` (`Own[X]`),
 * `part_own_arg<tuple, M...>` (a tuple owning some elements), `const X`
 * (`readonly[X]`). The compiler's side is `typesys.twin_form_cpp`;
 * tests/test_runtime_form_parity.py holds the two equal at every column.
 * The slot traits (`param_val_or_ref_t`, `val_or_ref_t`, `val_or_ptr_t`,
 * `param_val_or_cref_t`) read it only for the families typesys lists in
 * `SWITCHED_FAMILIES`; the parity test pins that too.
 *
 * A type argument holding a Callable keeps the slot traits' own forms: a
 * Callable value read out of storage lends, where the twin copies it.
 */
namespace detail {
    // TPy's value-ness of a storage spelling: the runtime's `is_value_type`
    // answers for leaves; an Optional, a union, a pointer and `Any` answer
    // as typesys does (an Optional by its payload, a union by all members).
    template<typename S> struct twin_value : is_value_type<S> {};
    template<typename S> struct twin_value<const S> : twin_value<S> {};
    template<typename X> struct twin_value<std::optional<X>> : twin_value<X> {};
    template<typename... Ts> struct twin_value<Union<Ts...>>
        : std::conjunction<twin_value<Ts>...> {};
    template<typename X> struct twin_value<X*> : std::true_type {};
    template<> struct twin_value<Any> : std::true_type {};

    template<typename S> inline constexpr bool holds_callable_v = false;
    template<typename Sig> inline constexpr bool holds_callable_v<std::function<Sig>> = true;
    template<typename S> inline constexpr bool holds_callable_v<const S> = holds_callable_v<S>;
    template<typename X> inline constexpr bool holds_callable_v<std::optional<X>> = holds_callable_v<X>;
    template<typename... Ts> inline constexpr bool holds_callable_v<Union<Ts...>> = (holds_callable_v<Ts> || ...);
    template<typename... Ts> inline constexpr bool holds_callable_v<std::tuple<Ts...>> = (holds_callable_v<Ts> || ...);
    // Any other class template holds what its type arguments hold (a
    // `list[Callable[...]]` element), as typesys walks inner types.
    template<template<typename...> class C, typename... Ts>
    inline constexpr bool holds_callable_v<C<Ts...>> = (holds_callable_v<Ts> || ...);

    // Each form carries its read-only sibling (`cresult`, `celem`) besides
    // the four slots, because `const X` takes the read-only forms of X.
    template<typename P, typename CP, typename R, typename CR, typename E, typename CE>
    struct lent_forms {
        using param = P; using cparam = CP;
        using result = R; using cresult = CR;
        using elem = E; using celem = CE;
    };
    template<typename P> using const_ref_t = std::conditional_t<
        std::is_lvalue_reference_v<P> && !std::is_const_v<std::remove_reference_t<P>>,
        const std::remove_reference_t<P>&, P>;

    template<typename S> struct lent_form;

    // A leaf: a value takes its parameter row (`string_view` at `str`, a
    // const reference at `int` / `String`), a reference type lends itself.
    template<typename S, bool Value = is_value_type<S>::value>
    struct lent_leaf : lent_forms<param_val_or_ref_t<S>, const_ref_t<param_val_or_ref_t<S>>,
                                  S, S, S, S> {};
    template<typename S>
    struct lent_leaf<S, false> : lent_forms<S&, const S&, S&, const S&, S*, const S*> {};
    template<typename S> struct lent_shape : lent_leaf<S> {};

    template<typename X> struct lent_shape<X*> : lent_forms<X*, X*, X*, X*, X*, X*> {};
    template<> struct lent_shape<Any> : lent_forms<Any, Any, Any, Any, Any, Any> {};
    template<> struct lent_shape<std::monostate>
        : lent_forms<std::monostate, std::monostate, void, void, std::monostate, std::monostate> {};

    // `X | None`: a reference X lends `X*`; a value X passes the Optional by
    // value, over X's view where X's parameter is one (`str | None` takes
    // `optional<string_view>`).
    template<typename X, bool Value = twin_value<X>::value>
    struct lent_optional {
        using P = typename lent_form<X>::param;
        using OP = std::conditional_t<
            !std::is_reference_v<P> && !std::is_same_v<std::remove_cv_t<P>, X>,
            std::optional<P>, std::optional<X>>;
        // A value payload is held by value; a tuple's is its borrow tuple
        // (`std::optional<std::tuple<Rec*, int32_t>>`), as the twin's.
        using type = lent_forms<OP, OP,
                                std::optional<typename lent_form<X>::result>,
                                std::optional<typename lent_form<X>::cresult>,
                                std::optional<typename lent_form<X>::elem>,
                                std::optional<typename lent_form<X>::celem>>;
    };
    template<typename X> struct lent_optional<X, false> {
        using type = lent_forms<X*, const X*, X*, const X*, X*, const X*>;
    };
    template<typename X> struct lent_shape<std::optional<X>> : lent_optional<X>::type {};

    // A union of values passes by const reference; one holding a reference
    // lends the union of its member pointers (None kept), a tuple element
    // its read-only borrow.
    // A `Ptr` member is lent by its address too (`Ptr[Rec] | Other` lends
    // `Union<Other*, Rec**>`), as the twin's.
    template<typename M, bool Const> struct lent_member {
        using type = std::conditional_t<
            std::is_same_v<M, std::monostate>, M,
            std::conditional_t<Const, const M*, M*>>;
    };
    // The twin's read form of a `Ptr` member makes the pointee const
    // (`const Rec**`).
    template<typename X> struct lent_member<X*, true> { using type = const X**; };
    template<bool Values, typename... Ts> struct lent_union {
        using U = Union<Ts...>;
        using type = lent_forms<const U&, const U&, U, U, U, U>;
    };
    template<typename... Ts> struct lent_union<false, Ts...> {
        using B = Union<typename lent_member<Ts, false>::type...>;
        using CB = Union<typename lent_member<Ts, true>::type...>;
        using type = lent_forms<B, CB, B, CB, CB, CB>;
    };
    template<typename... Ts> struct lent_shape<Union<Ts...>>
        : lent_union<(twin_value<Ts>::value && ...), Ts...>::type {};

    // A tuple lends element by element; one owning an element is the
    // twin's owning parameter, taken by rvalue reference.
    template<typename... Ts> struct lent_shape<std::tuple<Ts...>> {
        using B = std::tuple<typename lent_form<Ts>::elem...>;
        using CB = std::tuple<typename lent_form<Ts>::celem...>;
        static constexpr bool owns = (is_own_arg<Ts> || ...);
        using param = std::conditional_t<owns, B&&, const B&>;
        using cparam = std::conditional_t<owns, CB&&, const CB&>;
        using result = B; using cresult = CB;
        using elem = B; using celem = CB;
    };

    // The slot traits' own forms: a Callable's (see above).
    template<typename S>
    struct lent_slot_traits : lent_forms<param_val_or_ref_t<S>, param_val_or_cref_t<S>,
                                         val_or_ref_t<S>, val_or_cref_t<S>,
                                         val_or_ptr_t<S>, val_or_cptr_t<S>> {};

    template<typename S> struct lent_form
        : std::conditional_t<holds_callable_v<S>, lent_slot_traits<S>, lent_shape<S>> {};
    template<> struct lent_form<void> : lent_shape<std::monostate> {};
    template<typename S> struct lent_form<const S> {
        using B = lent_form<S>;
        using param = typename B::cparam; using cparam = typename B::cparam;
        using result = typename B::cresult; using cresult = typename B::cresult;
        using elem = typename B::celem; using celem = typename B::celem;
    };
    template<typename X> struct lent_form<own_arg<X>> {
        using param = own_param_t<X>; using cparam = own_param_t<X>;
        using result = own_return_t<X>; using cresult = own_return_t<X>;
        using elem = own_return_t<X>; using celem = own_return_t<X>;
    };
    // `readonly[Own[X]]` is `Own[X]`: an owned value is its own.
    template<typename X> struct lent_form<const own_arg<X>> : lent_form<own_arg<X>> {};
    template<typename... Ts, int... M> struct lent_form<part_own_arg<std::tuple<Ts...>, M...>>
        : lent_form<std::tuple<std::conditional_t<M != 0, own_arg<Ts>, Ts>...>> {};
    // `readonly[tuple[Own[X], Y]]`: the read-only forms of its lent elements.
    template<typename Tup, int... M> struct lent_form<const part_own_arg<Tup, M...>> {
        using B = lent_form<part_own_arg<Tup, M...>>;
        using param = typename B::cparam; using cparam = typename B::cparam;
        using result = typename B::cresult; using cresult = typename B::cresult;
        using elem = typename B::celem; using celem = typename B::celem;
    };

    template<typename T> struct lent {
        using param = typename lent_form<T>::param;
        using cparam = typename lent_form<T>::cparam;
        using result = typename lent_form<T>::result;
        using elem = typename lent_form<T>::elem;
    };
}

/**
 * await_arg_capture_t<X> -- the type a forwarding-ref factory `f(T&& a)`
 * would deduce for `T` from an argument expression whose `decltype((arg))`
 * is X. Used to spell the sub-future field type of an inline await of a
 * coroutine with a static-protocol param, so the field type matches the
 * factory's deduction and the in-place `emplace(arg)` binds: an lvalue arg
 * (X = U&) is captured by reference (borrow); an rvalue (X = U or U&&) by
 * value (own the moved-in operand). Pass `decltype((arg))` -- the double
 * parens carry the value category.
 */
template<typename X>
using await_arg_capture_t = std::conditional_t<
    std::is_lvalue_reference_v<X>,
    X,
    std::remove_reference_t<X>
>;

/**
 * val_or_ref<T> - Wrapper for iterator __next__() returns.
 *
 * Stores value types (int, str, tuple, ...) by value, non-value types
 * (records, containers) by pointer. This lets __next__() return element
 * references through std::expected (which cannot hold T&).
 *
 * T may be const-qualified (e.g. from a const_iterator). val_or_ref<const T>
 * stores const T* and get() returns const T&.
 */
template<typename T>
struct val_or_ref {
    using is_val_or_ref_tag = void;
    // A pointer (`Ptr[X]`) is a value, as in `val_or_ref_t<X*>`.
    static constexpr bool is_val = is_value_type<std::remove_const_t<T>>::value
        || std::is_pointer_v<std::remove_const_t<T>>;
    using storage_t = std::conditional_t<is_val, std::remove_const_t<T>, T*>;
    storage_t data_;

    val_or_ref(const std::remove_const_t<T>& v) requires (is_val) : data_(v) {}
    val_or_ref(std::remove_const_t<T>&& v) requires (is_val) : data_(std::move(v)) {}
    val_or_ref(T& ref) requires (!is_val) : data_(&ref) {}
    // Borrow-pointer sources (tuple borrow slots are `T*`): same non-null
    // borrow contract as the T& ctor.
    val_or_ref(T* ptr) requires (!is_val) : data_(ptr) {}

    // (data_): return a reference to the stored copy, never a prvalue --
    // callers bind views (string_view/span) to the result, which would
    // dangle at end of statement if a temporary were returned.
    //
    // Two overloads: a mutable wrapper lends a MUTABLE element -- the pointee
    // at a reference payload, the wrapper's OWN copy at a value one -- which
    // is what a for-loop variable over the slot binds
    // (`T* x = &unwrap_ref(...)`). With only the const one, a value `T` came
    // back `const T&` while a reference `T` came back `T&` -- an asymmetry
    // invisible until a generic yield slot put both instantiations through the
    // same `val_or_ref<T>`. The non-const overload is gated on a non-const `T`:
    // the value storage drops the const (`storage_t` is `remove_const_t<T>`),
    // so without the gate a `val_or_ref<const V>` would hand out a mutable
    // `V&`.
    decltype(auto) get() requires (!std::is_const_v<T>) {
        if constexpr (is_val) return (data_);
        else return (*data_);
    }

    decltype(auto) get() const {
        if constexpr (is_val) return (data_);
        else return (*data_);
    }
};

// The iterator/yield SLOT form of T -- `val_or_ref<T>`, except where T is
// ALREADY a slot. A generic callee's type argument arrives pre-wrapped when
// sema infers it as a borrow (`Ref[X]`, from a callable parameter's declared
// return: `my_map<Point, val_or_ref<Point>>`), so a frame spelling the slot
// over its open `T` would nest one wrapper inside another. Idempotent, so the
// frame need not know which of the two forms its instantiation supplies.
namespace detail {
    template<typename T> struct yield_slot_impl { using type = val_or_ref<T>; };
    template<typename T> struct yield_slot_impl<val_or_ref<T>> { using type = val_or_ref<T>; };
    template<typename T> struct yield_slot_impl<const val_or_ref<T>> { using type = val_or_ref<const T>; };
    // An owned step (`Iterator[Own[X]]`'s slot) at `T = Own[X]`.
    template<typename X> struct yield_slot_impl<own_arg<X>> { using type = own_return_t<X>; };
    // A `readonly[T]` step at `T = Own[X]`: the step is the caller's own.
    template<typename X> struct yield_slot_impl<const own_arg<X>> { using type = own_return_t<X>; };
}
template<typename T> using yield_slot_t = typename detail::yield_slot_impl<T>::type;

// A generator's frame-resident local at its last use, handed to an open-`T`
// yield slot: a value instantiation moves it into the slot, a reference one
// lends it -- the frame outlives the step. Taking the local by lvalue
// reference keeps a temporary out at either instantiation. A local that is
// already a slot (`T = val_or_ref<P>`, a borrow the call site deduced) lends
// its referent, so a const slot (`yield_slot_t<const T>`) takes it too; a
// const value local copies, as a const local's return does.
template<typename T, typename Src>
yield_slot_t<T> yield_from_local(Src& y) {
    if constexpr (is_own_arg_v<std::remove_const_t<T>>) {
        // An owned step hands the frame local over, as `Iterator[Own[X]]`.
        return yield_slot_t<T>(std::move(y));
    } else if constexpr (requires { typename std::remove_const_t<Src>::is_val_or_ref_tag; }) {
        if constexpr (yield_slot_t<T>::is_val) {
            return yield_slot_t<T>(unwrap_ref_move(y));
        } else {
            return yield_slot_t<T>(y.get());
        }
    } else if constexpr (yield_slot_t<T>::is_val) {
        return yield_slot_t<T>(std::move(y));
    } else {
        return yield_slot_t<T>(y);
    }
}

} // namespace tpy
