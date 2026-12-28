// Signals as sv-elab sees them. sv-elab includes this header by name and
// expects this interface; see src/yosys_plugin/ir.h in its source.
#pragma once

#include <cassert>
#include <compare>
#include <cstdint>
#include <initializer_list>
#include <vector>

namespace slang_frontend {
enum Trit : uint8_t;
class TritVector;
} // namespace slang_frontend

namespace ir {

struct Value;

// One bit of an operation's result. Operation 0 holds the constants, where
// `bit` is 0, 1 or 2 for X.
struct Net {
    uint32_t op = 0;
    uint32_t bit = 2;

    Net() = default;
    Net(uint32_t op, uint32_t bit) : op(op), bit(bit) {}
    Net(slang_frontend::Trit t) : op(0), bit(t) {}

    bool is_const() const { return op == 0; }
    bool is(int value) const { return op == 0 && bit == uint32_t(value); }
    Value repeat(uint64_t width) const;
    slang_frontend::Trit as_trit() const {
        assert(is_const());
        return slang_frontend::Trit(bit);
    }
    auto operator<=>(const Net &) const = default;
};

inline bool operator==(const Net &n, slang_frontend::Trit t) { return n == Net(t); }
inline bool operator!=(const Net &n, slang_frontend::Trit t) { return !(n == Net(t)); }

// Several bits, least significant first.
struct Value {
    std::vector<Net> nets;

    Value() = default;
    Value(Net bit) : nets{bit} {}
    Value(const slang_frontend::TritVector &c);
    explicit Value(std::vector<Net> nets) : nets(std::move(nets)) {}
    // Most significant first, as in Verilog.
    Value(std::initializer_list<Net> parts) : nets(std::rbegin(parts), std::rend(parts)) {}
    Value(std::initializer_list<Value> parts) {
        for (auto it = std::rbegin(parts); it != std::rend(parts); ++it)
            append(*it);
    }

    uint64_t size() const { return nets.size(); }
    uint64_t width() const { return nets.size(); }
    bool empty() const { return nets.empty(); }
    Net operator[](uint64_t i) const { return nets[i]; }
    Net &operator[](uint64_t i) { return nets[i]; }
    Net msb() const { return nets.back(); }
    Net as_net() const {
        assert(size() == 1);
        return nets[0];
    }

    Value extract(uint64_t offset, uint64_t width) const {
        assert(offset + width <= size());
        return Value(std::vector<Net>(nets.begin() + offset, nets.begin() + offset + width));
    }
    Value extract_end(uint64_t offset) const { return extract(offset, size() - offset); }
    void append(Net bit) { nets.push_back(bit); }
    void append(slang_frontend::Trit t) { nets.push_back(Net(t)); }
    void append(const Value &v) { nets.insert(nets.end(), v.nets.begin(), v.nets.end()); }
    void remove(uint64_t index, uint64_t width = 1) {
        nets.erase(nets.begin() + index, nets.begin() + index + width);
    }
    Value repeat(uint64_t count) const {
        Value out;
        for (uint64_t i = 0; i < count; i++)
            out.append(*this);
        return out;
    }
    void extend_u0(uint64_t width, bool is_signed = false) {
        nets.resize(width, is_signed && !empty() ? msb() : Net(0, 0));
    }
    void reserve(uint64_t n) { nets.reserve(n); }

    bool is_fully_const() const { return all([](Net n) { return n.is_const(); }); }
    bool is_fully_def() const { return all([](Net n) { return n.is(0) || n.is(1); }); }
    bool is_fully_zero() const { return all([](Net n) { return n.is(0); }); }
    bool is_fully_ones() const { return all([](Net n) { return n.is(1); }); }
    bool as_bool() const {
        for (Net n : nets)
            if (n.is(1))
                return true;
        return false;
    }
    slang_frontend::TritVector as_const() const;

    auto begin() const { return nets.begin(); }
    auto end() const { return nets.end(); }
    bool operator==(const Value &) const = default;

private:
    template <typename F> bool all(F f) const {
        for (Net n : nets)
            if (!f(n))
                return false;
        return true;
    }
};

inline Value Net::repeat(uint64_t width) const { return Value(std::vector<Net>(width, *this)); }

} // namespace ir
