// The IR graph under construction. docs/spec/ir-text-format.md defines it.
#pragma once

#include <compare>
#include <cstdint>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "slang/numeric/SVInt.h"

namespace importer {

using Int = slang::SVInt;

// One bit of a node. Node 0 holds the constants, where `bit` is 0, 1 or 2 for X.
struct Bit {
    uint32_t node = 0;
    uint32_t bit = 2;
    bool is_const() const { return node == 0; }
    bool is_x() const { return node == 0 && bit == 2; }
    bool is(uint32_t value) const { return node == 0 && bit == value; }
    auto operator<=>(const Bit &) const = default;
};
constexpr Bit ZERO{0, 0}, ONE{0, 1}, X{0, 2};

// Least significant bit first.
using Bits = std::vector<Bit>;

struct Type {
    bool is_signed = false;
    uint32_t width = 1;
    std::string text() const { return (is_signed ? "s" : "u") + std::to_string(width); }
    auto operator<=>(const Type &) const = default;
};

struct Range {
    Int low, high;
};

// A node or a constant.
struct Operand {
    uint32_t node = 0; // 0 for a constant
    Int value;
};

struct Term {
    bool negative = false;
    Operand left;
    std::optional<Operand> right;
};

// Sources are numbered in the order they're first used.
using SourceId = uint32_t;

struct ClockEdge {
    Bit clock;
    bool posedge = true;
    bool operator==(const ClockEdge &) const = default;
};

// A port of a module that has been lowered.
struct Port {
    enum Kind { Data, Clock, ResetLow, ResetHigh } kind;
    std::string name;
    bool is_signed;
    uint32_t width;
};

struct Node {
    enum Kind { Constants, Input, Const, Any, Sum, Wrap, Slice, Concat, Plain, Shift, Select, Reg, Mem, Inst, Pin } kind;
    Type type;
    // Data operands. Clocks and resets are kept apart, in `clocks` and `reset`.
    std::vector<uint32_t> args = {};
    std::vector<ClockEdge> clocks = {}; // one for a Reg, one for each write of a Mem, and any number for an Inst
    std::string text = {}; // an operation or port name
    Int value = {};        // Const
    std::vector<Term> terms = {};
    uint32_t low = 0; // Slice, or the first address of a Mem
    // Select: what each value of the selector gives, and the selector.
    std::vector<Bits> choices = {};
    Bits selector = {};
    // Reg: args are {next, enable?}.
    Bit reset = {};
    bool has_reset = false, async_reset = false, reset_high = true;
    Int reset_value = {};
    std::optional<Int> init = {};
    // Mem: args are {address, data, enable} for each write, and `type` is that of a word.
    uint32_t words = 0;
    std::vector<Int> contents = {}; // empty if unknown

    // Inst: the name of its cell, and of each port in `args` and then in `clocks`.
    std::string cell = {};
    std::vector<std::string> ports = {};
    std::vector<Port::Kind> kinds = {}; // what each of `args` has to be, or empty for a black box

    SourceId source = 0;
    std::set<SourceId> others = {};
};

} // namespace importer
