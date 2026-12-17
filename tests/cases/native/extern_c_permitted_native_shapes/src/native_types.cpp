#include "native_types.hpp"

extern "C" {

struct Point g_pts[] = {{3, 4}, {5, 6}};

static struct Widget w0 = {7};

struct Widget *find_widget(int32_t k) {
    return k > 0 ? &w0 : nullptr;
}

int32_t peek_widget(const struct Widget *w) {
    return w != nullptr ? w->n : -2;
}

int32_t peek_widget_opt(const struct Widget *w) {
    return w != nullptr ? w->n : -3;
}

}
