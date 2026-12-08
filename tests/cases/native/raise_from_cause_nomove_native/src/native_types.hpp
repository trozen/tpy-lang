#pragma once
#include <tpy/tpy.hpp>

// Copyable but not movable: a held raise must throw it by copy.
struct PinnedErr : ::tpy::Exception {
    PinnedErr() : ::tpy::Exception("pinned") {}
    PinnedErr(const PinnedErr&) = default;
    PinnedErr(PinnedErr&&) = delete;
};
