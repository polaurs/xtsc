// Reference implementation. Match the XTS backend's optimization and FP flags.
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string_view>
#include <vector>

struct Vec3 {
    float x, y, z;
};
static_assert(sizeof(Vec3) == 12);

bool load(const char *path, void *dst, size_t bytes) {
    auto *f = std::fopen(path, "rb");
    if (!f) return false;
    bool ok = std::fread(dst, 1, bytes, f) == bytes && std::fgetc(f) == EOF && !std::ferror(f);
    return std::fclose(f) == 0 && ok;
}

Vec3 cross(Vec3 a, Vec3 b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}

Vec3 transform(Vec3 a) {
    return {a.x + 0.5f * a.y - 0.25f * a.z + 2.0f,
            -0.25f * a.x + a.y + 0.5f * a.z - 1.0f,
            0.5f * a.x - 0.25f * a.y + a.z + 0.25f};
}

void allocate(const Vec3 *a, Vec3 *out, size_t n) {
    Vec3 *slots[1000];
    for (size_t base = 0; base < n; base += 1000) {
        for (size_t j = 0; j < 1000; ++j) slots[j] = new Vec3(a[base + j]);
        for (size_t j = 0; j < 1000; ++j) {
            out[base + j] = *slots[j];
            delete slots[j];
        }
    }
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    const std::string_view kind(argv[1]);
    const size_t n = std::strtoul(argv[2], nullptr, 10);
    const int samples = std::atoi(argv[3]);
    if (!n || n > 1000000 || samples < 1 || (kind == "allocate" && n % 1000)) return 2;
    const bool collide = kind == "collide";
    const size_t bytes = n * (collide ? 1 : sizeof(Vec3));
    std::vector<Vec3> a(n), b(n), out(collide ? 0 : n);
    std::vector<unsigned char> flags(collide ? n : 0), expected(bytes);
    void *result = collide ? static_cast<void *>(flags.data()) : out.data();
    if (!load("a.bin", a.data(), n * sizeof(Vec3)) || !load("b.bin", b.data(), n * sizeof(Vec3))
        || !load("r.bin", expected.data(), bytes)) return 3;

    using Clock = std::chrono::steady_clock;
    for (int round = 0; round < samples; ++round) {
        std::memset(result, 255, bytes);
        const auto start = Clock::now();
        if (kind == "cross") {
            for (size_t i = 0; i < n; ++i) out[i] = cross(a[i], b[i]);
        } else if (kind == "transform") {
            for (size_t i = 0; i < n; ++i) out[i] = transform(a[i]);
        } else if (kind == "move") {
            for (size_t i = 0; i < n; ++i) {
                out[i] = {a[i].x + b[i].x / 64.0f, a[i].y + b[i].y / 64.0f, a[i].z + b[i].z / 64.0f};
            }
        } else if (collide) {
            for (size_t i = 0; i < n; ++i) {
                const Vec3 d{a[i].x - b[i].x, a[i].y - b[i].y, a[i].z - b[i].z};
                flags[i] = d.x * d.x + d.y * d.y + d.z * d.z <= 1.0f;
            }
        } else if (kind == "allocate") {
            allocate(a.data(), out.data(), n);
        } else {
            return 2;
        }
        const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start);
        if (std::memcmp(result, expected.data(), bytes)) return 5;
        std::printf("%lld\n", static_cast<long long>(elapsed.count()));
    }
}
