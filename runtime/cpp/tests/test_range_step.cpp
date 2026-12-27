/**
 * `::tpy::range_step`, by which a counting loop goes on.
 *
 * Pins: with it a loop runs over exactly Python's numbers, for every start, stop
 * and step of the 8-bit types, and at the limits of the 64-bit ones, where the
 * number after the last does not fit the type.
 *
 * Exits non-zero on failure; the harness treats output as the assertion.
 */
#include <cstdint>
#include <cstdio>
#include <limits>
#include <vector>

#include "tpy/tpy.hpp"

namespace {

template<typename T>
bool goes_like_python(int start, int stop, int step) {
    int due = start;
    for (T i = T(start); T(step) > 0 ? i < T(stop) : i > T(stop);
         i = ::tpy::range_step(i, T(step))) {
        if (int(i) != due || !(step > 0 ? due < stop : due > stop)) return false;
        due += step;
    }
    return !(step > 0 ? due < stop : due > stop);
}

template<typename T>
int failures() {
    constexpr int low = std::numeric_limits<T>::min(), high = std::numeric_limits<T>::max();
    int found = 0;
    for (int start = low; start <= high; ++start)
        for (int stop = low; stop <= high; ++stop)
            for (int step = low; step <= high; ++step)
                if (step != 0 && !goes_like_python<T>(start, stop, step)) ++found;
    return found;
}

template<typename T>
std::vector<T> numbers(T start, T stop, T step) {
    std::vector<T> found;
    for (T i = start; step > 0 ? i < stop : i > stop; i = ::tpy::range_step(i, step))
        found.push_back(i);
    return found;
}

} // namespace

int main() {
    constexpr int64_t low = std::numeric_limits<int64_t>::min();
    constexpr int64_t high = std::numeric_limits<int64_t>::max();
    constexpr uint64_t top = std::numeric_limits<uint64_t>::max();
    bool ok = failures<int8_t>() == 0 && failures<uint8_t>() == 0;
    ok = ok && numbers<int64_t>(low, high, high) == std::vector<int64_t>{low, -1, high - 1};
    ok = ok && numbers<int64_t>(high, low, low) == std::vector<int64_t>{high, -1};
    ok = ok && numbers<uint64_t>(top - 4, top, 3) == std::vector<uint64_t>{top - 4, top - 1};
    if (!ok) std::printf("FAIL: a loop does not run over the numbers of its range\n");
    return ok ? 0 : 1;
}
