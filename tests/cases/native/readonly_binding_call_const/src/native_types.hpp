#pragma once
#include <cstdint>
#include <tuple>
#include <type_traits>
#include <variant>

// The C++ behind the bindings. Each template states the const form its
// argument must arrive in, so a call that spreads or drops const fails to
// compile.
namespace rbc {
template <class T>
inline constexpr bool first_slot_const =
    std::is_const_v<std::remove_pointer_t<std::tuple_element_t<0, T>>>;

template <class> struct const_pointees : std::false_type {};
template <class... A>
struct const_pointees<::tpy::Union<A...>>
    : std::bool_constant<(std::is_const_v<std::remove_pointer_t<A>> && ...)> {};
}  // namespace rbc

// `@readonly`: const access to what it is handed.
struct Holder {
    int32_t k = 1;
    template <class T> int32_t tup(const T& t) const {
        static_assert(rbc::first_slot_const<T>, "a @readonly binding's tuple slot is const");
        return std::get<0>(t)->n + std::get<1>(t) + k;
    }
    template <class D> int32_t dyn(const D& d) const { return d.area() + k; }
};

// Not `@readonly`: writes through what it is handed, so its slots stay mutable.
struct Plain {
    int32_t k = 1;
    template <class T> int32_t tup(const T& t) {
        static_assert(!rbc::first_slot_const<T>, "a plain binding's tuple slot stays mutable");
        std::get<0>(t)->n += 1;
        return std::get<0>(t)->n + std::get<1>(t) + k;
    }
    // A mutable lvalue: a const or temporary adapter does not bind.
    template <class D> int32_t dyn(D& d) {
        static_assert(!std::is_const_v<D>, "a plain binding's adapter stays mutable");
        return d.area() + k;
    }
    template <class T> int32_t tup_ro(const T& t) {
        static_assert(rbc::first_slot_const<T>, "a readonly[...] parameter's tuple slot is const");
        return std::get<0>(t)->n + std::get<1>(t) + k;
    }
    // `self: readonly[Self]`: a const member whose parameters stay mutable.
    template <class T> int32_t tup_self(const T& t) const {
        static_assert(!rbc::first_slot_const<T>, "a readonly receiver leaves the tuple slot mutable");
        std::get<0>(t)->n += 1;
        return std::get<0>(t)->n + std::get<1>(t) + k;
    }
};

struct UHolder {
    int32_t k = 1;
    template <class U> int32_t pick(const U& u) const {
        static_assert(rbc::const_pointees<U>::value, "a @readonly binding's union pointees are const");
        if (u.index() == 0) return std::get<0>(u)->n + k;
        return std::get<1>(u)->n * 10 + k;
    }
};

// Not `@readonly`: writes through the alternative, so its pointees stay mutable.
struct UPlain {
    int32_t k = 1;
    template <class U> int32_t pick_mut(const U& u) {
        static_assert(!rbc::const_pointees<U>::value, "a plain binding's union pointees stay mutable");
        if (u.index() == 0) {
            std::get<0>(u)->n += 1;
            return std::get<0>(u)->n + k;
        }
        std::get<1>(u)->n += 2;
        return std::get<1>(u)->n * 10 + k;
    }
};

template <class T> struct G {
    bool empty(::tpy::opt_val_or_ptr_t<T> o) { return !o; }
};
