#include "lower.h"

#include <algorithm>
#include <bit>
#include <regex>
#include <unordered_map>

#include "slang/util/String.h"

namespace importer {

using namespace slang_frontend;
using BinOp = slang::ast::BinaryOperator;
using UnOp = slang::ast::UnaryOperator;

namespace {

std::string quote(const std::string &text) {
    std::string out = "\"";
    for (char c : text) {
        if (c == '"' || c == '\\')
            out += '\\';
        out += c;
    }
    return out + "\"";
}

std::string decimal(const Int &value) {
    return value.toString(slang::LiteralBase::Decimal, false, slang::SVInt::MAX_BITS);
}

class Lowering {
public:
    // `find` gives the module that an instance is of, or null if it's a black box.
    using Find = std::function<const LoweredModule *(const std::string &)>;

    Lowering(const BackendGraphBuilder &recording, SourceTable &sources, const Warn &warn, Find find, bool is_top)
        : ops(recording.ops), recording(recording), sources(sources), warn(warn), find(std::move(find)), is_top(is_top),
          done(ops.size()), results(ops.size()), signal_state(ops.size()) {
        nodes.push_back({Node::Constants, {}});
    }

    // The module, without a name.
    LoweredModule run() {
        // Ports and registers come first, because everything else can refer to them.
        for (uint32_t i = 1; i < ops.size(); i++) {
            const Recorded &op = ops[i];
            at(op.source);
            if (op.kind == Recorded::Signal && op.is_input) {
                for (uint32_t b = 0; b < op.width; b++)
                    if (op.has_conflict || op.driver[b] != ir::Net(i, b))
                        throw Unsupported(op.source, "input '" + op.name + "' has more than one driver");
                Node n{Node::Input, {op.is_signed, op.width}};
                n.text = op.name;
                finish(i, whole(add(std::move(n))));
            } else if (op.kind == Recorded::Register && !is_loop_variable(op)) {
                // The declaration is the primary source, and the process contributes.
                const Recorded &signal = ops[op.target[0].op];
                SourceId process = here;
                at(signal.source);
                bool all = op.target.size() == signal.width;
                Node n{Node::Reg, {signal.is_signed && all, op.width}};
                n.text = op.name;
                n.others.insert(process);
                finish(i, whole(add(std::move(n))));
            } else if (op.kind == Recorded::Memory) {
                Node n{Node::Mem, {false, op.width}};
                n.text = op.name;
                n.words = op.words;
                n.low = op.first_address;
                finish(i, {{add(std::move(n)), 0}});
            } else if (op.kind == Recorded::Instance) {
                Node n{Node::Inst, {}};
                n.text = op.name;
                const LoweredModule *module = find(op.cell);
                n.cell = module ? module->name : op.cell;
                finish(i, {{add(std::move(n)), 0}});
            } else if (op.kind == Recorded::Pin) {
                Node n{Node::Pin, {false, op.width}};
                if (const LoweredModule *module = find(ops[op.instance].cell))
                    n.type.is_signed = port(module->outputs, op.name).is_signed;
                n.text = op.name;
                n.args = {results[op.instance][0].node}; // recorded just before its pins
                finish(i, whole(add(std::move(n))));
            }
        }
        for (uint32_t i = 0; i < ops.size(); i++)
            if (ops[i].kind == Recorded::Register && !is_loop_variable(ops[i]))
                lower_register(i);
            else if (ops[i].kind == Recorded::Memory)
                lower_memory(i);
            else if (ops[i].kind == Recorded::Instance)
                lower_instance(i);
        std::vector<uint32_t> roots;
        std::vector<SourceId> port_sources;
        for (auto &o : recording.outputs) {
            at(o.source);
            roots.push_back(typed(lower(o.value), ops[o.value[0].op].is_signed));
            port_sources.push_back(here);
        }
        for (Node &n : nodes) { // only needed to recover enables and resets
            n.choices = {};
            n.selector = {};
        }
        convert_controls(roots);
        fold_sums(roots);
        drop_empty_wraps(roots);

        LoweredModule out;
        std::vector<bool> live = reachable(roots);
        for (uint32_t i = 1; i < nodes.size(); i++)
            if (live[i])
                out.body += name(i) + " = " + text(i) + provenance(nodes[i].source, nodes[i].others);
        for (size_t i = 0; i < roots.size(); i++) {
            const std::string &port = recording.outputs[i].name;
            out.body += "output " + quote(port) + " " + name(roots[i]) + provenance(port_sources[i], {});
            const Type &type = nodes[roots[i]].type;
            out.outputs.push_back({Port::Data, port, type.is_signed, type.width});
        }
        for (uint32_t i = 1; i < nodes.size(); i++)
            if (nodes[i].kind == Node::Input)
                out.inputs.push_back({kind(i), nodes[i].text, nodes[i].type.is_signed, nodes[i].type.width});
        return out;
    }

private:
    const std::vector<Recorded> &ops;
    const BackendGraphBuilder &recording;
    SourceTable &sources;
    const Warn &warn;
    Find find;
    bool is_top;

    std::vector<Node> nodes;
    enum State : uint8_t { Untouched, Active, Done };
    std::vector<State> done;
    std::vector<Bits> results;
    std::vector<std::vector<State>> signal_state; // for each bit of each signal
    std::map<std::string, uint32_t> shared;

    // --- Sources

    SourceId here = 0;
    std::set<SourceId> also_here; // contributors, when a node replaces others
    slang::SourceRange here_range;

    void at(slang::SourceRange range) {
        here_range = range;
        if (!range.start().valid())
            throw Unsupported(range, "internal error: an object has no source location");
        here = sources.find(range);
    }

    // Records that `into` now does the work of `from`.
    void absorb(uint32_t into, uint32_t from) {
        auto &a = nodes[into].others, &b = nodes[from].others;
        b.insert(nodes[from].source);
        if (a.size() < b.size())
            std::swap(a, b);
        a.insert(b.begin(), b.end());
    }

    static std::string provenance(SourceId primary, const std::set<SourceId> &others) {
        std::string out = " !" + std::to_string(primary), sep = " (";
        for (SourceId s : others)
            if (s != primary) {
                out += sep + std::to_string(s);
                sep = ", ";
            }
        return out + (sep == ", " ? ")\n" : "\n");
    }

    // --- Building nodes

    uint32_t add(Node n) {
        n.source = here;
        n.others.insert(also_here.begin(), also_here.end());
        nodes.push_back(std::move(n));
        return uint32_t(nodes.size() - 1);
    }

    // Nodes that only rearrange or restate bits are shared. Everyone who asked is a source.
    uint32_t add_shared(Node n) {
        std::string key = std::to_string(n.kind) + n.text + n.type.text() + "," + std::to_string(n.low);
        for (uint32_t a : n.args)
            key += "," + std::to_string(a);
        if (n.kind == Node::Const)
            key += "=" + decimal(n.value);
        auto it = shared.find(key);
        if (it != shared.end()) {
            nodes[it->second].others.insert(here);
            nodes[it->second].others.insert(also_here.begin(), also_here.end());
            return it->second;
        }
        return shared[key] = add(std::move(n));
    }

    Bits whole(uint32_t node) const {
        Bits out;
        for (uint32_t i = 0; i < nodes[node].type.width; i++)
            out.push_back({node, i});
        return out;
    }

    static void extend(Bits &v, size_t width, bool is_signed) {
        v.resize(width, is_signed && !v.empty() ? v.back() : ZERO);
    }

    static bool is_known(const Bits &v) {
        return std::all_of(v.begin(), v.end(), [](Bit b) { return b.is(0) || b.is(1); });
    }

    // The value of constant bits, with room for a sign.
    static Int constant(const Bits &v, bool is_signed) {
        std::vector<std::byte> bytes(v.size() / 8 + 1);
        bool fill = is_signed && !v.empty() && v.back().is(1);
        for (size_t i = 0; i < bytes.size() * 8; i++)
            if (i < v.size() ? v[i].is(1) : fill)
                bytes[i / 8] |= std::byte(1 << (i % 8));
        return Int(slang::bitwidth_t(bytes.size() * 8), bytes, true);
    }

    static Type smallest(const Range &r) {
        if (!r.low.isNegative())
            return {false, std::max<uint32_t>(1, r.high.getActiveBits())};
        return {true, std::max(r.low.getMinRepresentedBits(), r.high.getMinRepresentedBits())};
    }

    uint32_t constant_node(const Int &value) {
        Node n{Node::Const, smallest({value, value})};
        n.value = value;
        return add_shared(std::move(n));
    }

    // `v` as an unsigned node of the same width.
    uint32_t bits_node(const Bits &v) {
        struct Chunk {
            uint32_t node, low, width;
            bool known;
        };
        std::vector<Chunk> chunks;
        for (size_t i = 0; i < v.size(); i++) {
            Chunk *c = chunks.empty() ? nullptr : &chunks.back();
            bool known = !v[i].is_x();
            bool joins = c && c->node == v[i].node &&
                         (v[i].is_const() ? c->known == known : c->low + c->width == v[i].bit);
            if (joins)
                c->width++;
            else
                chunks.push_back({v[i].node, v[i].is_const() ? uint32_t(i) : v[i].bit, 1, known});
        }
        std::vector<uint32_t> parts;
        for (auto &c : chunks) {
            if (c.node == 0 && !c.known) {
                parts.push_back(add({Node::Any, {false, c.width}}));
            } else if (c.node == 0) {
                Node n{Node::Const, {false, c.width}};
                n.value = constant(Bits(v.begin() + c.low, v.begin() + c.low + c.width), false);
                parts.push_back(add_shared(std::move(n)));
            } else if (c.width == nodes[c.node].type.width) {
                parts.push_back(c.node);
            } else if (c.low == 0 && is_arithmetic(c.node)) {
                parts.push_back(wrap(c.node, {false, c.width}));
            } else {
                Node n{Node::Slice, {false, c.width}};
                n.args = {c.node};
                n.low = c.low;
                parts.push_back(add_shared(std::move(n)));
            }
        }
        if (parts.size() == 1)
            return retype(parts[0], false);
        Node n{Node::Concat, {false, uint32_t(v.size())}};
        n.args.assign(parts.rbegin(), parts.rend());
        return add_shared(std::move(n));
    }

    // The low bits of `node`, read as `type`.
    uint32_t wrap(uint32_t node, Type type) {
        while (nodes[node].kind == Node::Wrap && nodes[node].type.width >= type.width)
            node = nodes[node].args[0];
        if (nodes[node].type == type)
            return node;
        Node n{Node::Wrap, type};
        n.args = {node};
        return add_shared(std::move(n));
    }

    uint32_t retype(uint32_t node, bool is_signed) {
        Type t = nodes[node].type;
        return t.is_signed == is_signed ? node : wrap(node, {is_signed, t.width});
    }

    bool is_arithmetic(uint32_t node) const {
        while (nodes[node].kind == Node::Wrap)
            node = nodes[node].args[0];
        return nodes[node].kind == Node::Sum;
    }

    bool is_whole(const Bits &v) const {
        if (v.empty() || v[0].is_const() || v.size() != nodes[v[0].node].type.width)
            return false;
        for (uint32_t i = 0; i < v.size(); i++)
            if (v[i] != Bit{v[0].node, i})
                return false;
        return true;
    }

    // `v` as a node of the given signedness and the same width.
    uint32_t typed(const Bits &v, bool is_signed) {
        return is_whole(v) ? retype(v[0].node, is_signed) : retype(bits_node(v), is_signed);
    }

    static bool has_sign_copies(const Bits &v) {
        return v.size() > 1 && !v.back().is_const() && v.back() == v[v.size() - 2];
    }

    // The integer that `v` stands for, without padding. SystemVerilog extends operands to the
    // width of the expression first, and this undoes it.
    Operand number(Bits v, bool is_signed) {
        if (v.empty())
            return {0, Int(8, 0, true)};
        if (is_known(v))
            return {0, constant(v, is_signed)};
        if (is_signed)
            while (has_sign_copies(v))
                v.pop_back();
        if (!is_signed || v.back().is(0)) {
            while (v.size() > 1 && v.back().is(0))
                v.pop_back();
            is_signed = false;
        }
        return {typed(v, is_signed), {}};
    }

    // An integer equal to `v` modulo 2^width. Either reading of the sign is right when `v` is at
    // least that wide, so sign copies decide.
    Operand modular(Bits v, bool is_signed, size_t width) {
        if (v.size() >= width) {
            v.resize(width);
            if (has_sign_copies(v))
                is_signed = true;
            else if (v.back().is(0))
                is_signed = false;
        }
        return number(std::move(v), is_signed);
    }

    uint32_t node_of(const Operand &o) { return o.node ? o.node : constant_node(o.value); }

    // --- Sums

    Range range_of(const Operand &o, slang::bitwidth_t width) const {
        auto resize = [&](Int x) {
            x.setSigned(true);
            return x.resize(width);
        };
        if (!o.node)
            return {resize(o.value), resize(o.value)};
        if (nodes[o.node].kind == Node::Const)
            return {resize(nodes[o.node].value), resize(nodes[o.node].value)};
        Type t = nodes[o.node].type;
        Int one(width, 1, true);
        if (!t.is_signed)
            return {Int(width, 0, true), one.shl(t.width) - one};
        Int half = one.shl(t.width - 1);
        return {-half, half - one};
    }

    Range range_of(const std::vector<Term> &terms) const {
        slang::bitwidth_t width = 64;
        auto widen = [&](const Operand &o) { return o.node ? nodes[o.node].type.width : o.value.getBitWidth(); };
        slang::bitwidth_t widest = 0;
        for (auto &t : terms)
            widest = std::max(widest, widen(t.left) + (t.right ? widen(*t.right) : 0));
        width += widest;
        Range total{Int(width, 0, true), Int(width, 0, true)};
        for (auto &t : terms) {
            Range r = range_of(t.left, width);
            if (t.right) {
                Range q = range_of(*t.right, width);
                std::vector<Int> corners{r.low * q.low, r.low * q.high, r.high * q.low, r.high * q.high};
                r = {corners[0], corners[0]};
                for (auto &c : corners) {
                    if (bool(c < r.low))
                        r.low = c;
                    if (bool(c > r.high))
                        r.high = c;
                }
            }
            total.low += t.negative ? -r.high : r.low;
            total.high += t.negative ? -r.low : r.high;
        }
        return total;
    }

    static void set_terms(Node &n, std::vector<Term> terms) {
        n.terms = std::move(terms);
        n.args.clear();
        for (auto &t : n.terms) {
            if (t.left.node)
                n.args.push_back(t.left.node);
            if (t.right && t.right->node)
                n.args.push_back(t.right->node);
        }
    }

    // The low `width` bits of an exact sum.
    Bits sum(std::vector<Term> terms, size_t width, bool is_signed) {
        std::erase_if(terms, [](const Term &t) { return !t.right && !t.left.node && !bool(t.left.value != Int(8, 0, true)); });
        if (terms.empty())
            return Bits(width, ZERO);
        Node n{Node::Sum, smallest(range_of(terms))};
        set_terms(n, std::move(terms));
        Type exact = n.type;
        uint32_t node = add(std::move(n));
        if (exact.width > width)
            node = wrap(node, {is_signed, uint32_t(width)});
        Bits out = whole(node);
        extend(out, width, exact.is_signed);
        return out;
    }

    // --- Logic

    Bit negate(Bit b) {
        if (b.is_const())
            return b.is_x() ? X : b.is(0) ? ONE : ZERO;
        if (auto inner = negated(b))
            return *inner;
        Node n{Node::Plain, {}};
        n.text = "not";
        n.args = {bits_node({b})};
        return {add_shared(std::move(n)), 0};
    }

    // What `b` is the inverse of, if it comes from an inverter.
    std::optional<Bit> negated(Bit b) const {
        const Node &n = nodes[b.node];
        if (n.kind == Node::Plain && n.text == "not" && n.type.width == 1 && nodes[n.args[0]].type.width == 1)
            return Bit{n.args[0], 0};
        return {};
    }

    Bits inverted(const Bits &v) {
        if (v.size() == 1)
            return {negate(v[0])};
        return per_bit({v}, [&](const std::vector<Bits> &in) {
            Node n{Node::Plain, {false, uint32_t(in[0].size())}};
            n.text = "not";
            n.args = {bits_node(in[0])};
            return whole(add(std::move(n)));
        }, [&](const std::vector<Bit> &b) -> std::optional<Bit> {
            return b[0].is_const() ? std::optional(negate(b[0])) : std::nullopt;
        });
    }

    // Builds a bitwise operation for the bits that need it. `fold` answers for bits that don't,
    // and repeated bits, such as sign copies, are only computed once.
    template <typename Build, typename Fold> Bits per_bit(const std::vector<Bits> &in, Build build, Fold fold) {
        std::map<std::vector<Bit>, size_t> seen;
        std::vector<Bits> needed(in.size());
        std::vector<std::pair<bool, size_t>> where; // needs building, position
        Bits folded, out;
        std::vector<Bit> column(in.size()), previous;
        for (size_t i = 0; i < in[0].size(); i++) {
            for (size_t k = 0; k < in.size(); k++)
                column[k] = in[k][i];
            if (column == previous) {
                where.push_back(where.back());
                continue;
            }
            previous = column;
            if (auto known = fold(column)) {
                where.push_back({false, folded.size()});
                folded.push_back(*known);
                continue;
            }
            auto [it, fresh] = seen.try_emplace(column, needed[0].size());
            if (fresh)
                for (size_t k = 0; k < in.size(); k++)
                    needed[k].push_back(column[k]);
            where.push_back({true, it->second});
        }
        Bits built;
        if (!needed[0].empty())
            built = build(needed);
        for (auto [is_built, k] : where)
            out.push_back(is_built ? built[k] : folded[k]);
        return out;
    }

    Bits bitwise(const std::string &op, const Bits &a, const Bits &b) {
        return per_bit({a, b}, [&](const std::vector<Bits> &in) {
            Node n{Node::Plain, {false, uint32_t(in[0].size())}};
            n.text = op;
            n.args = {bits_node(in[0]), bits_node(in[1])};
            return whole(add(std::move(n)));
        }, [&](const std::vector<Bit> &c) -> std::optional<Bit> {
            for (int k = 0; k < 2; k++) {
                Bit x = c[k], y = c[1 - k];
                if (op == "and" && x.is(0)) return ZERO;
                if (op == "and" && x.is(1)) return y;
                if (op == "or" && x.is(1)) return ONE;
                if (op == "or" && x.is(0)) return y;
                if (op == "xor" && x.is(0)) return y;
            }
            if (op != "xor" && c[0] == c[1]) return c[0];
            return {};
        });
    }

    Bit both(Bit a, Bit b) { return bitwise("and", {a}, {b})[0]; }
    Bit either(Bit a, Bit b) { return bitwise("or", {a}, {b})[0]; }

    // The smallest and largest values that the known bits of `v` allow.
    static Range bounds(const Bits &v, bool is_signed) {
        Bits low = v, high = v;
        for (size_t i = 0; i < v.size(); i++) {
            if (v[i].is(0) || v[i].is(1))
                continue;
            bool is_sign = is_signed && i + 1 == v.size();
            low[i] = is_sign ? ONE : ZERO;
            high[i] = is_sign ? ZERO : ONE;
        }
        return {constant(low, is_signed), constant(high, is_signed)};
    }

    // Array accesses compare the index with limits that its width often can't exceed.
    Bit less(const Bits &a, const Bits &b, bool is_signed, bool or_equal) {
        Range x = bounds(a, is_signed), y = bounds(b, is_signed);
        if (bool(or_equal ? x.high <= y.low : x.high < y.low))
            return ONE;
        if (bool(or_equal ? x.low > y.high : x.low >= y.high))
            return ZERO;
        return compare(or_equal ? "le" : "lt", number(a, is_signed), number(b, is_signed));
    }

    Bit compare(const std::string &op, const Operand &a, const Operand &b) {
        Node n{Node::Plain, {}};
        n.text = op;
        n.args = {node_of(a), node_of(b)};
        return {add(std::move(n)), 0};
    }

    Bit equal(Bits a, Bits b, bool a_signed, bool b_signed) {
        size_t width = std::max(a.size(), b.size());
        extend(a, width, a_signed);
        extend(b, width, b_signed);
        bool as_signed = has_sign_copies(a) || has_sign_copies(b);
        Operand x = number(a, as_signed), y = number(b, as_signed);
        if (!x.node)
            std::swap(x, y);
        // Comparing one bit with a constant needs no comparator.
        if (x.node && !y.node && nodes[x.node].type == Type{false, 1} && y.value.getActiveBits() <= 1)
            return y.value.getActiveBits() ? Bit{x.node, 0} : negate({x.node, 0});
        return compare("eq", x, y);
    }

    Bit any_set(Bits v) {
        std::sort(v.begin(), v.end());
        v.erase(std::unique(v.begin(), v.end()), v.end());
        std::erase_if(v, [](Bit b) { return b.is(0); });
        if (v.empty())
            return ZERO;
        if (std::find(v.begin(), v.end(), ONE) != v.end())
            return ONE;
        if (v.size() == 1)
            return v[0];
        Node n{Node::Plain, {}};
        n.text = "ne";
        n.args = {bits_node(v), constant_node(Int(8, 0, true))};
        return {add(std::move(n)), 0};
    }

    // Selects `choices[selector]`. With one selector bit that's {if 0, if 1}.
    Bits select(const Bits &selector, const std::vector<Bits> &choices) {
        if (is_known(selector))
            return choices[size_t(*constant(selector, false).as<uint64_t>())];
        return per_bit(choices, [&](const std::vector<Bits> &in) {
            Node n{Node::Select, {false, uint32_t(in[0].size())}};
            n.choices = in;
            n.selector = selector;
            // Keep the sign if every choice agrees on it.
            bool is_signed = std::all_of(in.begin(), in.end(), [&](const Bits &c) {
                return is_whole(c) && nodes[c[0].node].type.is_signed;
            });
            n.type.is_signed = is_signed;
            n.args = {bits_node(selector)};
            for (auto &c : in)
                n.args.push_back(typed(c, is_signed));
            return whole(add(std::move(n)));
        }, [&](const std::vector<Bit> &c) -> std::optional<Bit> {
            if (std::all_of(c.begin(), c.end(), [&](Bit b) { return b == c[0]; }))
                return c[0];
            if (c.size() == 2 && c[0].is(0) && c[1].is(1))
                return selector[0];
            if (c.size() == 2 && c[0].is(1) && c[1].is(0))
                return negate(selector[0]);
            return {};
        });
    }

    // --- Recorded operations

    void finish(uint32_t op, Bits bits) {
        results[op] = std::move(bits);
        done[op] = Done;
    }

    [[noreturn]] void loop(const std::string &name) {
        throw Unsupported(here_range, "'" + name + "' feeds back into itself without a register. This is a latch " +
                                          "or a combinational loop, and neither is supported");
    }

    Bit lower(ir::Net net) {
        if (net.is_const())
            return {0, net.bit};
        const Recorded &op = ops[net.op];
        if (op.kind != Recorded::Signal) {
            if (done[net.op] != Done)
                lower_op(net.op);
            return results[net.op][net.bit];
        }
        if (op.is_input)
            return results[net.op][net.bit];
        if (op.has_conflict)
            throw Unsupported(op.source, "'" + op.name + "' has more than one driver");
        if (signal_state[net.op].empty()) {
            signal_state[net.op].resize(op.width);
            results[net.op].resize(op.width);
        }
        if (signal_state[net.op][net.bit] == Done)
            return results[net.op][net.bit];
        ir::Net driver = op.driver[net.bit];
        if (driver == net) {
            warn(op.source, "nothing drives '" + op.name + "', or part of it, so its value is up to the synthesizer");
            return X;
        }
        if (signal_state[net.op][net.bit] == Active) {
            at(op.source);
            loop(op.name);
        }
        signal_state[net.op][net.bit] = Active;
        Bit out = lower(driver);
        signal_state[net.op][net.bit] = Done;
        return results[net.op][net.bit] = out;
    }

    Bits lower(const ir::Value &v) {
        Bits out;
        for (ir::Net n : v)
            out.push_back(lower(n));
        return out;
    }

    void lower_op(uint32_t i) {
        const Recorded &op = ops[i];
        if (done[i] == Active) {
            at(op.source);
            loop("this expression");
        }
        done[i] = Active;
        std::vector<Bits> in;
        for (auto &v : op.in)
            in.push_back(lower(v));
        auto saved = std::pair(here, here_range);
        at(op.source);
        Bits out;
        switch (op.kind) {
        case Recorded::Unary: out = unary(op, in[0]); break;
        case Recorded::Binary: out = binary(op, in[0], in[1]); break;
        case Recorded::Shift: out = shift_right(in[0], in[1], op.b_signed, op.width); break;
        case Recorded::Read: {
            Node n{Node::Plain, {false, op.width}};
            n.text = "read";
            n.args = {results[op.memory][0].node, address(in[0])};
            out = whole(add_shared(std::move(n)));
            break;
        }
        case Recorded::Demux:
            for (uint32_t k = 0; k < (1u << in[1].size()); k++) {
                Bits index;
                for (uint32_t b = 0; b < in[1].size(); b++)
                    index.push_back({0, (k >> b) & 1});
                Bit chosen = equal(in[1], index, false, false);
                for (Bit b : select({chosen}, {Bits(in[0].size(), ZERO), in[0]}))
                    out.push_back(b);
            }
            break;
        case Recorded::Select: {
            std::vector<Bits> choices;
            for (size_t k = 0; k < in[0].size(); k += op.width)
                choices.emplace_back(in[0].begin() + k, in[0].begin() + k + op.width);
            out = select(in[1], choices);
            break;
        }
        case Recorded::BitSelect: {
            // Bits that share a select bit go together.
            std::map<Bit, std::vector<size_t>> groups;
            for (size_t k = 0; k < in[2].size(); k++)
                groups[in[2][k]].push_back(k);
            out.assign(op.width, X);
            for (auto &[s, positions] : groups) {
                Bits a, b;
                for (size_t k : positions) {
                    a.push_back(in[0][k]);
                    b.push_back(in[1][k]);
                }
                Bits r = s.is_x() ? Bits(a.size(), X) : select({s}, {a, b});
                for (size_t k = 0; k < positions.size(); k++)
                    out[positions[k]] = r[k];
            }
            break;
        }
        default: throw Unsupported(op.source, "internal error: unexpected operation");
        }
        assert_invariant(out.size() == op.width);
        finish(i, std::move(out));
        std::tie(here, here_range) = saved;
    }

    Bits unary(const Recorded &op, Bits a) {
        size_t width = op.width;
        Bit bit;
        switch (op.unary) {
        case UnOp::Plus: extend(a, width, op.a_signed); return a;
        case UnOp::Minus: return sum({{true, modular(a, op.a_signed, width), {}}}, width, op.a_signed);
        case UnOp::BitwiseNot: extend(a, width, op.a_signed); return inverted(a);
        case UnOp::BitwiseOr: bit = any_set(a); break;
        case UnOp::BitwiseNor:
        case UnOp::LogicalNot: bit = negate(any_set(a)); break;
        case UnOp::BitwiseAnd: bit = all_set(a); break;
        case UnOp::BitwiseNand: bit = negate(all_set(a)); break;
        case UnOp::BitwiseXor: bit = parity(a); break;
        case UnOp::BitwiseXnor: bit = negate(parity(a)); break;
        default: throw Unsupported(op.source, "this operator isn't supported");
        }
        Bits out{bit};
        extend(out, width, false);
        return out;
    }

    Bit all_set(const Bits &a) {
        if (a.size() == 1)
            return a[0];
        return equal(a, Bits(a.size(), ONE), false, false);
    }

    Bit parity(const Bits &a) {
        Node n{Node::Plain, {}};
        n.text = "xor";
        bool flip = false;
        for (Bit b : a) {
            if (b.is(1))
                flip = !flip;
            else if (!b.is(0))
                n.args.push_back(bits_node({b}));
        }
        Bit out = n.args.empty() ? ZERO : n.args.size() == 1 ? Bit{n.args[0], 0} : Bit{add(std::move(n)), 0};
        return flip ? negate(out) : out;
    }

    Bits binary(const Recorded &op, Bits a, Bits b) {
        size_t width = op.width;
        bool is_signed = op.a_signed && op.b_signed;
        auto as_bit = [&](Bit bit) {
            Bits out{bit};
            extend(out, width, false);
            return out;
        };
        auto logic = [&](const std::string &name) {
            extend(a, width, op.a_signed);
            extend(b, width, op.b_signed);
            return bitwise(name, a, b);
        };
        switch (op.binary) {
        case BinOp::Add:
        case BinOp::Subtract: {
            bool negative = op.binary == BinOp::Subtract;
            Operand left = modular(a, op.a_signed, width);
            return sum({{false, left, {}}, {negative, modular(b, op.b_signed, width), {}}}, width, is_signed);
        }
        case BinOp::Multiply: {
            Operand left = modular(a, op.a_signed, width);
            return sum({{false, left, modular(b, op.b_signed, width)}}, width, is_signed);
        }
        case BinOp::BinaryAnd: return logic("and");
        case BinOp::BinaryOr: return logic("or");
        case BinOp::BinaryXor: return logic("xor");
        case BinOp::BinaryXnor: return inverted(logic("xor"));
        case BinOp::Equality:
        case BinOp::CaseEquality: return as_bit(equal(a, b, op.a_signed, op.b_signed));
        case BinOp::Inequality:
        case BinOp::CaseInequality: return as_bit(negate(equal(a, b, op.a_signed, op.b_signed)));
        case BinOp::LessThan: return as_bit(less(a, b, is_signed, false));
        case BinOp::LessThanEqual: return as_bit(less(a, b, is_signed, true));
        case BinOp::GreaterThan: return as_bit(less(b, a, is_signed, false));
        case BinOp::GreaterThanEqual: return as_bit(less(b, a, is_signed, true));
        case BinOp::LogicalAnd: return as_bit(both(any_set(a), any_set(b)));
        case BinOp::LogicalOr: return as_bit(either(any_set(a), any_set(b)));
        case BinOp::LogicalShiftLeft:
        case BinOp::ArithmeticShiftLeft:
            extend(a, width, op.a_signed);
            return shift_left(a, b);
        case BinOp::LogicalShiftRight:
            extend(a, width, false);
            return shift_right(a, b, false, width);
        case BinOp::ArithmeticShiftRight: {
            extend(a, width, op.a_signed);
            if (!op.a_signed)
                return shift_right(a, b, false, width);
            return shift("shr", number(a, true), true, b, width);
        }
        case BinOp::Divide:
        case BinOp::Mod: {
            // Rounding down is only right without a sign, because division rounds towards zero.
            size_t ones = std::count_if(b.begin(), b.end(), [](Bit x) { return x.is(1); });
            if (is_signed || !is_known(b) || ones != 1)
                throw Unsupported(op.source, "division is only supported without a sign, by a constant power of two");
            size_t low = std::find_if(b.begin(), b.end(), [](Bit x) { return x.is(1); }) - b.begin();
            // The high bits count for a quotient, even if the result is narrower.
            extend(a, std::max(a.size(), width), op.a_signed);
            low = std::min(low, a.size());
            Bits out = op.binary == BinOp::Mod ? Bits(a.begin(), a.begin() + low) : Bits(a.begin() + low, a.end());
            extend(out, width, false);
            return out;
        }
        case BinOp::Power: throw Unsupported(op.source, "powers of a variable aren't supported");
        default: throw Unsupported(op.source, "this operator isn't supported");
        }
    }

    // An exact shift, cut or extended to `width`.
    Bits shift(const std::string &op, const Operand &x, bool is_signed, const Bits &amount, size_t width) {
        uint32_t from = node_of(x);
        Operand by = number(amount, false);
        uint32_t by_node = node_of(by);
        Node n{Node::Shift, nodes[from].type};
        n.text = op;
        if (op == "shl")
            n.type.width += by.node ? (1u << nodes[by_node].type.width) - 1 : uint32_t(*by.value.as<uint32_t>());
        n.args = {from, by_node};
        Type t = n.type;
        Bits out = whole(add(std::move(n)));
        if (t.width > width)
            return whole(wrap(out[0].node, {is_signed, uint32_t(width)}));
        extend(out, width, t.is_signed);
        return out;
    }

    // An exact left shift by a wide amount would be enormous, so the high bits of the amount
    // are handled apart: any of them being set shifts everything out.
    Bits shift_left(const Bits &a, const Bits &amount) {
        size_t width = a.size();
        if (is_known(amount)) {
            Int n = constant(amount, false);
            Bits out(width, ZERO);
            if (n.getActiveBits() <= 32)
                for (size_t i = *n.as<uint64_t>(); i < width; i++)
                    out[i] = a[i - *n.as<uint64_t>()];
            return out;
        }
        size_t low_bits = std::min(std::max<size_t>(1, std::bit_width(width - 1)), amount.size());
        Bits low(amount.begin(), amount.begin() + low_bits), high(amount.begin() + low_bits, amount.end());
        Bits out = is_known(low) ? shift_left(a, low) : shift("shl", modular(a, false, width), false, low, width);
        return select({any_set(high)}, {out, Bits(width, ZERO)});
    }

    // Shifts in zeros. A negative amount shifts left.
    Bits shift_right(Bits a, const Bits &amount, bool amount_signed, size_t width) {
        extend(a, std::max(a.size(), width), false);
        if (is_known(amount)) {
            Int n = constant(amount, amount_signed);
            Bits out(width, ZERO);
            auto by = n.as<int64_t>();
            if (by)
                for (int64_t i = 0; i < int64_t(width); i++)
                    if (i + *by >= 0 && i + *by < int64_t(a.size()))
                        out[i] = a[i + *by];
            return out;
        }
        Bits out = shift("shr", number(a, false), false, amount, a.size());
        if (amount_signed && !amount.back().is(0)) {
            Bits opposite = sum({{true, number(amount, true), {}}}, amount.size() + 1, false);
            out = select({amount.back()}, {out, shift_left(a, opposite)});
        }
        out.resize(width);
        return out;
    }

    // --- Registers

    // When each bit of a register loads, and what. `data` doesn't matter while `load` is 0.
    struct Loading {
        Bits load, data;
    };

    // The register whose enable is being recovered, and what has been worked out for it.
    // The second part of each key is the register bit that bit 0 of the select feeds.
    struct Recovery {
        uint32_t q;
        std::map<std::pair<uint32_t, int64_t>, Loading> selects = {};
        std::map<uint32_t, bool> can_hold = {};
        std::map<std::pair<Bits, Bits>, Bit> conditions = {};
    };

    // Whether this select reads an array of registers. Looking through one for a register to hold
    // its value would copy the select for every register in the array.
    bool reads_array(const Node &n) const {
        return n.choices.size() > 2 && std::all_of(n.choices.begin(), n.choices.end(), [&](const Bits &c) {
            return std::all_of(c.begin(), c.end(), [&](Bit b) { return nodes[b.node].kind == Node::Reg; });
        });
    }

    // Whether the register can reach this node through selects alone.
    bool can_hold(uint32_t node, Recovery &r) {
        if (node == r.q)
            return true;
        if (nodes[node].kind != Node::Select)
            return false;
        auto [it, fresh] = r.can_hold.try_emplace(node, false);
        if (!fresh || reads_array(nodes[node]))
            return it->second;
        bool found = false;
        uint32_t last = 0;
        for (auto &c : nodes[node].choices)
            for (Bit b : c)
                if (b.node != last && !found)
                    found = can_hold(last = b.node, r);
        return r.can_hold[node] = found;
    }

    // Splits `v`, which feeds the register from bit `position` up, into when and what it loads.
    Loading loading(const Bits &v, int64_t position, Recovery &r) {
        Loading out;
        for (size_t i = 0; i < v.size(); i++) {
            int64_t target = position + int64_t(i);
            if (v[i].node == r.q && v[i].bit == target) {
                out.load.push_back(ZERO);
                out.data.push_back(X);
            } else if (nodes[v[i].node].kind == Node::Select && can_hold(v[i].node, r)) {
                const Loading &from = loading(v[i].node, target - v[i].bit, r);
                out.load.push_back(from.load[v[i].bit]);
                out.data.push_back(from.data[v[i].bit]);
            } else {
                out.load.push_back(ONE);
                out.data.push_back(v[i]);
            }
        }
        return out;
    }

    const Loading &loading(uint32_t node, int64_t position, Recovery &r) {
        auto found = r.selects.find({node, position});
        if (found != r.selects.end())
            return found->second;
        Bits selector = nodes[node].selector;
        std::vector<Bits> choices = nodes[node].choices;
        std::vector<Loading> branches;
        for (auto &c : choices)
            branches.push_back(loading(c, position, r));
        auto saved = std::pair(here, also_here);
        here = nodes[node].source;
        also_here = nodes[node].others;
        Loading out;
        std::vector<Bits> data(choices.size());
        for (size_t i = 0; i < choices[0].size(); i++) {
            Bits loads;
            Bit any = X;
            for (auto &b : branches) {
                loads.push_back(b.load[i]);
                if (any.is_x() && !b.load[i].is(0))
                    any = b.data[i];
            }
            for (size_t k = 0; k < branches.size(); k++)
                data[k].push_back(loads[k].is(0) ? any : branches[k].data[i]);
            auto [it, fresh] = r.conditions.try_emplace({selector, loads}, X);
            if (fresh)
                it->second = select_bit(selector, loads);
            out.load.push_back(it->second);
        }
        out.data = data == choices ? whole(node) : select(selector, data);
        std::tie(here, also_here) = saved;
        return r.selects[{node, position}] = std::move(out);
    }

    // A one-bit select, as simple logic where that's possible.
    Bit select_bit(const Bits &selector, const Bits &choices) {
        if (choices.size() == 2) {
            Bit s = selector[0], no = choices[0], yes = choices[1];
            if (no.is(0))
                return both(s, yes);
            if (yes.is(0))
                return both(negate(s), no);
            if (yes.is(1))
                return either(s, no);
            if (no.is(1))
                return either(negate(s), yes);
        }
        std::vector<Bits> all;
        for (Bit b : choices)
            all.push_back({b});
        return select(selector, all)[0];
    }

    // `v` with the outputs of a select replaced by one of its choices.
    Bits assume(const Bits &v, uint32_t node, size_t choice) const {
        Bits out = v;
        for (Bit &b : out)
            if (b.node == node)
                b = nodes[node].choices[choice][b.bit];
        return out;
    }

    // Whether a word in the name says reset, as in `rst_ni`, `sys_reset` or `rst_q`, not `first`.
    static bool names_reset(std::string name) {
        static const std::regex reset("(^|[^a-z])(a|s|n|sync|async|sys|por)?(rst|reset)(n|b|ni|i|q)?([^a-z]|$)");
        slang::strToLower(name);
        return std::regex_search(name, reset);
    }

    // A synchronous reset is a choice of a constant that wins over everything else. Any clear
    // looks the same, so only a port or register whose name says reset counts.
    void split_sync_reset(Bits &next, Node &reg) {
        uint32_t top = 0;
        for (Bit b : next)
            if (nodes[b.node].kind == Node::Select)
                top = std::max(top, b.node);
        if (!top || nodes[top].choices.size() != 2)
            return;
        Bit condition = nodes[top].selector[0];
        bool high = true;
        if (auto inner = negated(condition)) {
            condition = *inner;
            high = false;
        }
        const Node &from = nodes[condition.node];
        if ((from.kind != Node::Input && from.kind != Node::Reg) || !names_reset(from.text))
            return;
        for (int side : {1, 0}) {
            Bits value = assume(next, top, side);
            if (!is_known(value))
                continue;
            reg.has_reset = true;
            reg.reset = condition;
            reg.reset_high = high == (side == 1);
            reg.reset_value = constant(value, reg.type.is_signed);
            next = assume(next, top, 1 - side);
            reg.others.insert(nodes[top].source);
            reg.others.insert(nodes[top].others.begin(), nodes[top].others.end());
            return;
        }
    }

    // Verilog often shares one `integer i` between the loops of several processes, and each of them
    // drives it. Nothing outside those processes reads it, or `lower` reports the conflict.
    bool is_loop_variable(const Recorded &reg) const { return ops[reg.target[0].op].has_conflict; }

    void lower_register(uint32_t i) {
        const Recorded &op = ops[i];
        uint32_t q = results[i][0].node;
        at(op.source);
        Bits next = lower(op.in[0]);
        Bit clock = lower(op.clock);
        Bit enable = lower(op.enable);
        if (!op.enable_high)
            enable = negate(enable);
        Node reg = nodes[q];
        if (clock.is_const())
            throw Unsupported(op.source, "'" + op.name + "' has a constant clock");
        reg.clocks = {{clock, op.posedge}};
        if (op.in.size() == 2) {
            Bits value = lower(op.in[1]);
            for (Bit &b : value) {
                if (!b.is_const())
                    throw Unsupported(op.source, "'" + op.name + "' loads a value that isn't constant when it's reset");
                if (b.is_x())
                    b = ZERO;
            }
            reg.has_reset = reg.async_reset = true;
            reg.reset = lower(op.trigger);
            reg.reset_high = op.trigger_high;
            reg.reset_value = constant(value, reg.type.is_signed);
        } else if (enable.is(1)) {
            split_sync_reset(next, reg);
        }
        Recovery r{q};
        Loading l = loading(next, 0, r);
        for (auto &[select, _] : r.selects) {
            reg.others.insert(nodes[select.first].source);
            reg.others.insert(nodes[select.first].others.begin(), nodes[select.first].others.end());
        }
        Bits loads = l.load;
        std::sort(loads.begin(), loads.end());
        loads.erase(std::unique(loads.begin(), loads.end()), loads.end());
        // Parts that load at different times keep their selects, and share an enable.
        if (loads.size() == 1)
            next = l.data;
        enable = both(enable, any_set(loads));
        if (enable.is(0))
            next = whole(q);
        reg.args = {typed(next, reg.type.is_signed)};
        if (!enable.is_const())
            reg.args.push_back(bits_node({enable}));
        Bits init;
        for (ir::Net n : op.target) {
            const ir::Value &from = ops[n.op].init;
            init.push_back(from.empty() ? X : Bit{0, from[n.bit].bit});
        }
        if (!std::all_of(init.begin(), init.end(), [](Bit b) { return b.is_x(); })) {
            std::replace(init.begin(), init.end(), X, ZERO);
            reg.init = constant(init, reg.type.is_signed);
        }
        nodes[q] = std::move(reg);
    }

    // --- Memories

    uint32_t address(const Bits &v) { return node_of(number(v, false)); }

    // A write with every bit lowered. Data is X where the enable is 0.
    struct Write {
        SourceId source;
        ClockEdge edge;
        Bits enable, address, data;
    };

    // One enable for each part of the word, with as few equal parts as possible.
    static Bits shared_enables(const Bits &enable) {
        for (size_t parts = 1;; parts++) {
            if (enable.size() % parts)
                continue;
            size_t size = enable.size() / parts;
            bool same = true;
            for (size_t i = 0; i < enable.size() && same; i++)
                same = enable[i] == enable[i / size * size];
            if (!same)
                continue;
            Bits out;
            for (size_t k = 0; k < parts; k++)
                out.push_back(enable[k * size]);
            return out;
        }
    }

    void lower_memory(uint32_t i) {
        const Recorded &op = ops[i];
        uint32_t node = results[i][0].node;
        std::vector<Write> writes;
        for (const Recorded::Write &w : op.writes) {
            at(w.source);
            ClockEdge edge{lower(w.clock), w.posedge};
            if (edge.clock.is_const())
                throw Unsupported(w.source, "'" + op.name + "' has a constant clock");
            Bits enable = lower(w.enable), target = lower(w.address);
            nodes[node].others.insert(here);
            std::vector<uint32_t> written;
            for (uint32_t b = 0; b < op.width; b++)
                if (!enable[b].is(0))
                    written.push_back(b);
            // Writes to one address that change different bits are joined, such as those of a loop over bytes.
            bool joins = !writes.empty() && writes.back().edge == edge && writes.back().address == target &&
                         std::all_of(written.begin(), written.end(),
                                     [&](uint32_t b) { return writes.back().enable[b].is(0); });
            if (!joins)
                writes.push_back({here, edge, Bits(op.width, ZERO), target, Bits(op.width, X)});
            for (uint32_t b : written) {
                writes.back().enable[b] = enable[b];
                writes.back().data[b] = lower(w.data[b]);
            }
        }
        // Building an operand can move the nodes, so the memory is filled in at the end.
        std::vector<uint32_t> args;
        std::vector<ClockEdge> clocks;
        for (const Write &w : writes) {
            here = w.source;
            Bits enable = shared_enables(w.enable);
            if (enable.size() == 1 && enable[0].is(0))
                continue;
            clocks.push_back(w.edge);
            args.push_back(address(w.address));
            args.push_back(bits_node(w.data));
            args.push_back(bits_node(enable));
        }
        nodes[node].args = std::move(args);
        nodes[node].clocks = std::move(clocks);
        if (std::all_of(op.init.begin(), op.init.end(), [](ir::Net n) { return n == ir::Net(); }))
            return;
        for (size_t w = 0; w < op.words; w++) {
            Bits word;
            for (size_t b = 0; b < op.width; b++)
                word.push_back({0, op.init[w * op.width + b].bit}); // `constant` reads X as 0
            nodes[node].contents.push_back(constant(word, false));
        }
    }

    void lower_instance(uint32_t i) {
        const Recorded &op = ops[i];
        at(op.source);
        std::vector<uint32_t> args;
        std::vector<ClockEdge> clocks;
        std::vector<std::string> ports, clock_names;
        std::vector<Port::Kind> kinds;
        if (const LoweredModule *module = find(op.cell)) {
            for (const Port &p : module->inputs) {
                auto given = std::find(op.ports.begin(), op.ports.end(), p.name);
                Bits v = given == op.ports.end() ? Bits(p.width, X) : lower(op.in[size_t(given - op.ports.begin())]);
                if (v.size() != p.width)
                    throw Unsupported(op.source, "'" + op.name + "' needs " + std::to_string(p.width) + " bits for '" + p.name + "'");
                if (p.kind == Port::Clock) {
                    clocks.push_back({v[0]});
                    clock_names.push_back(p.name);
                } else {
                    args.push_back(p.kind == Port::Data ? typed(v, p.is_signed) : bits_node(v));
                    ports.push_back(p.name);
                    kinds.push_back(p.kind);
                }
            }
        } else {
            for (size_t k = 0; k < op.in.size(); k++) {
                Bits v = lower(op.in[k]);
                // A clock that's tied off is how an unused port is switched off.
                if (!op.is_clock[k] || (v.size() == 1 && v[0].is_const())) {
                    args.push_back(bits_node(v));
                    ports.push_back(op.ports[k]);
                    continue;
                }
                if (v.size() != 1)
                    throw Unsupported(op.source, "'" + op.name + "' needs one bit for its clock '" + op.ports[k] + "'");
                clocks.push_back({v[0]});
                clock_names.push_back(op.ports[k]);
            }
        }
        ports.insert(ports.end(), clock_names.begin(), clock_names.end());
        Node &n = nodes[results[i][0].node];
        n.args = std::move(args);
        n.clocks = std::move(clocks);
        n.ports = std::move(ports);
        n.kinds = std::move(kinds);
    }

    // --- Clocks and resets

    // Ports used as clocks, and as resets with their active level.
    std::set<uint32_t> clock_ports;
    std::map<uint32_t, bool> reset_ports;

    bool is_port_bit(Bit b) const { return nodes[b.node].kind == Node::Input && nodes[b.node].type.width == 1; }

    // Gives clock and reset ports their types, and converts wherever data is used as a clock or
    // reset, or the other way round. A port that's used as both is a clock.
    //
    // Only the top module has clocks and resets for outputs. Others give their level, because a `pin` is always data.
    void convert_controls(std::vector<uint32_t> &roots) {
        for (const Node &n : nodes)
            for (const ClockEdge &e : n.clocks)
                if (is_port_bit(e.clock))
                    clock_ports.insert(e.clock.node);
        for (const Node &n : nodes)
            if (n.kind == Node::Reg && n.has_reset && is_port_bit(n.reset) && !clock_ports.count(n.reset.node))
                reset_ports.try_emplace(n.reset.node, n.reset_high);
        for (const Node &n : nodes)
            for (size_t k = 0; k < n.kinds.size(); k++)
                if (n.kinds[k] != Port::Data && is_port_bit({n.args[k], 0}) && !clock_ports.count(n.args[k]))
                    reset_ports.try_emplace(n.args[k], n.kinds[k] == Port::ResetHigh);
        auto convert = [&](Bit from, const std::string &op) -> Bit {
            Node n{Node::Plain, {}};
            n.text = op;
            n.args = {bits_node({from})};
            return {add_shared(std::move(n)), 0};
        };
        for (uint32_t i = 1, end = uint32_t(nodes.size()); i < end; i++) {
            here = nodes[i].source;
            for (size_t k = 0; k < nodes[i].clocks.size(); k++)
                if (!clock_ports.count(nodes[i].clocks[k].clock.node)) {
                    Bit clock = convert(nodes[i].clocks[k].clock, "as_clock");
                    nodes[i].clocks[k].clock = clock;
                }
            auto as_reset = [&](Bit from, bool high) {
                return kind(from.node) == (high ? Port::ResetHigh : Port::ResetLow) ? from : convert(from, high ? "as_reset high" : "as_reset low");
            };
            for (size_t k = 0; k < nodes[i].kinds.size(); k++)
                if (nodes[i].kinds[k] != Port::Data) {
                    Bit reset = as_reset({nodes[i].args[k], 0}, nodes[i].kinds[k] == Port::ResetHigh);
                    nodes[i].args[k] = reset.node;
                }
            if (nodes[i].kind == Node::Reg && nodes[i].has_reset) {
                Bit reset = as_reset(nodes[i].reset, nodes[i].reset_high);
                nodes[i].reset = reset;
            }
        }
        auto level = [&](uint32_t &node) {
            Port::Kind from = kind(node);
            if (from != Port::Data)
                node = convert({node, 0}, from == Port::Clock ? "clock_level" : "reset_level").node;
        };
        for (uint32_t i = 1, end = uint32_t(nodes.size()); i < end; i++) {
            // A black box takes any kind of signal as it is.
            if (nodes[i].kind == Node::Inst && nodes[i].kinds.empty())
                continue;
            here = nodes[i].source;
            // Adding a node can move the others, so work on copies.
            auto args = nodes[i].args;
            auto terms = nodes[i].terms;
            for (size_t k = 0; k < args.size(); k++)
                if (nodes[i].kinds.empty() || nodes[i].kinds[k] == Port::Data)
                    level(args[k]);
            for (Term &t : terms) {
                level(t.left.node);
                if (t.right)
                    level(t.right->node);
            }
            nodes[i].args = std::move(args);
            nodes[i].terms = std::move(terms);
        }
        if (!is_top)
            std::for_each(roots.begin(), roots.end(), level);
    }

    // What kind of port an input is.
    Port::Kind kind(uint32_t node) const {
        if (clock_ports.count(node))
            return Port::Clock;
        auto reset = reset_ports.find(node);
        return reset == reset_ports.end() ? Port::Data : reset->second ? Port::ResetHigh : Port::ResetLow;
    }

    static const Port &port(const std::vector<Port> &ports, const std::string &name) {
        auto found = std::find_if(ports.begin(), ports.end(), [&](const Port &p) { return p.name == name; });
        assert_invariant(found != ports.end());
        return *found;
    }

    // --- Finishing

    std::vector<uint32_t> operands(const Node &n) const {
        std::vector<uint32_t> out = n.args;
        for (const ClockEdge &e : n.clocks)
            out.push_back(e.clock.node);
        if (n.has_reset)
            out.push_back(n.reset.node);
        return out;
    }

    std::vector<bool> reachable(const std::vector<uint32_t> &roots) const {
        std::vector<bool> live(nodes.size());
        std::vector<uint32_t> work = roots;
        for (uint32_t i = 1; i < nodes.size(); i++)
            if (nodes[i].kind == Node::Reg || nodes[i].kind == Node::Mem || nodes[i].kind == Node::Inst ||
                nodes[i].kind == Node::Input)
                work.push_back(i);
        while (!work.empty()) {
            uint32_t i = work.back();
            work.pop_back();
            if (live[i])
                continue;
            live[i] = true;
            for (uint32_t a : operands(nodes[i]))
                work.push_back(a);
        }
        return live;
    }

    // Merges a sum into the sum that uses it, if nothing else does. A sum that was cut to fewer
    // bits can only merge into one that's cut at least as much.
    void fold_sums(const std::vector<uint32_t> &roots) {
        std::vector<bool> live = reachable(roots);
        std::vector<std::vector<uint32_t>> users(nodes.size());
        for (uint32_t i = 1; i < nodes.size(); i++)
            if (live[i])
                for (uint32_t a : operands(nodes[i]))
                    users[a].push_back(i);
        for (uint32_t r : roots)
            users[r].push_back(0); // a port, which is never a sum or a wrap
        std::vector<uint32_t> folded;
        for (uint32_t i = 1; i < nodes.size(); i++) {
            if (!live[i] || nodes[i].kind != Node::Sum)
                continue;
            bool only_cut = true;
            uint32_t kept = 0;
            for (uint32_t u : users[i]) {
                only_cut &= nodes[u].kind == Node::Wrap;
                kept = std::max(kept, nodes[u].type.width);
            }
            std::vector<Term> terms;
            bool changed = false;
            for (auto &t : std::exchange(nodes[i].terms, {})) {
                uint32_t inner = t.right ? 0 : t.left.node, cut = 0;
                if (inner && nodes[inner].kind == Node::Wrap && only_cut && kept <= nodes[inner].type.width) {
                    cut = inner;
                    inner = nodes[inner].args[0];
                }
                if (!inner || nodes[inner].kind != Node::Sum || users[inner].size() != 1 ||
                    (cut && users[cut].size() != 1)) {
                    terms.push_back(std::move(t));
                    continue;
                }
                // Nothing else uses the inner sum, so its terms can move. Long chains rely on that.
                auto moved = std::exchange(nodes[inner].terms, {});
                if (t.negative)
                    for (Term &m : moved)
                        m.negative = !m.negative;
                if (terms.empty())
                    terms = std::move(moved);
                else
                    std::move(moved.begin(), moved.end(), std::back_inserter(terms));
                absorb(i, inner);
                if (cut)
                    absorb(i, cut);
                changed = true;
            }
            nodes[i].terms = std::move(terms);
            if (changed)
                folded.push_back(i);
        }
        for (uint32_t i : folded) {
            if (nodes[i].terms.empty())
                continue; // folded into another sum in turn
            set_terms(nodes[i], std::move(nodes[i].terms));
            // Users that take the exact value rely on its type.
            if (std::all_of(users[i].begin(), users[i].end(), [&](uint32_t u) { return nodes[u].kind == Node::Wrap; }))
                nodes[i].type = smallest(range_of(nodes[i].terms));
        }
    }

    // Folding can shrink a sum until the wrap around it cuts nothing.
    void drop_empty_wraps(std::vector<uint32_t> &roots) {
        auto skip = [&](uint32_t &node) {
            while (nodes[node].kind == Node::Wrap && nodes[node].type == nodes[nodes[node].args[0]].type) {
                uint32_t inner = nodes[node].args[0];
                nodes[inner].others.insert(nodes[node].source);
                nodes[inner].others.insert(nodes[node].others.begin(), nodes[node].others.end());
                node = inner;
            }
        };
        for (Node &n : nodes) {
            for (uint32_t &a : n.args)
                skip(a);
            for (Term &t : n.terms) {
                skip(t.left.node);
                if (t.right)
                    skip(t.right->node);
            }
        }
        for (uint32_t &r : roots)
            skip(r);
    }

    static std::string name(uint32_t node) { return "%" + std::to_string(node); }

    static std::string text(const Operand &o) { return o.node ? name(o.node) : decimal(o.value); }

    static std::string text(const ClockEdge &e) { return (e.posedge ? "posedge " : "negedge ") + name(e.clock.node); }

    static std::string list(const Node &n, size_t from, size_t to) {
        std::string out;
        for (size_t k = from; k < to; k++)
            out += (k > from ? ", " : "") + name(n.args[k]);
        return out;
    }

    std::string text(uint32_t i) const {
        const Node &n = nodes[i];
        switch (n.kind) {
        case Node::Input: {
            std::string type = n.type.text();
            switch (kind(i)) {
            case Port::Data: break;
            case Port::Clock: type = "clock"; break;
            case Port::ResetLow: type = "reset low"; break;
            case Port::ResetHigh: type = "reset high"; break;
            }
            return "input " + quote(n.text) + " " + type;
        }
        case Node::Const: return "const " + n.type.text() + " " + decimal(n.value);
        case Node::Any: return "any " + n.type.text();
        case Node::Sum: {
            std::string out = "sum " + n.type.text() + " [";
            for (size_t k = 0; k < n.terms.size(); k++) {
                auto &t = n.terms[k];
                out += (k ? ", " : "") + std::string(t.negative ? "- " : "+ ") + text(t.left);
                if (t.right)
                    out += " * " + text(*t.right);
            }
            return out + "]";
        }
        case Node::Wrap: return "wrap " + n.type.text() + " " + list(n, 0, 1);
        case Node::Slice: return "slice " + n.type.text() + " " + list(n, 0, 1) + ", " + std::to_string(n.low);
        case Node::Concat: return "concat " + list(n, 0, n.args.size());
        case Node::Shift: return n.text + " " + n.type.text() + " " + list(n, 0, 2);
        case Node::Plain: return n.text + " " + list(n, 0, n.args.size());
        case Node::Select:
            if (n.args.size() == 3)
                return "mux " + name(n.args[0]) + ", " + name(n.args[2]) + ", " + name(n.args[1]);
            return "index " + name(n.args[0]) + " [" + list(n, 1, n.args.size() - 1) + "] else " + name(n.args.back());
        case Node::Reg: {
            std::string out = "reg " + quote(n.text) + " " + n.type.text() + " clock " +
                              text(n.clocks[0]) + " next " + name(n.args[0]);
            if (n.args.size() == 2)
                out += " enable " + name(n.args[1]);
            if (n.has_reset)
                out += std::string(" reset ") + (n.async_reset ? "async " : "sync ") + name(n.reset.node) + " to " +
                       decimal(n.reset_value);
            return out + " init " + (n.init ? decimal(*n.init) : "any");
        }
        case Node::Mem: {
            std::string out = "mem " + quote(n.text) + " " + n.type.text() + " words " + std::to_string(n.low) + " to " +
                              std::to_string(n.low + n.words - 1);
            for (size_t k = 0; k < n.clocks.size(); k++)
                out += " write " + text(n.clocks[k]) +
                       " at " + name(n.args[3 * k]) + " data " + name(n.args[3 * k + 1]) + " enable " +
                       name(n.args[3 * k + 2]);
            if (n.contents.empty())
                return out + " init any";
            std::string sep = " init [";
            for (const Int &word : n.contents) {
                out += sep + decimal(word);
                sep = ", ";
            }
            return out + "]";
        }
        case Node::Inst: {
            std::string out = "inst " + quote(n.text) + " of " + quote(n.cell) + " [";
            for (size_t k = 0; k < n.ports.size(); k++)
                out += (k ? ", " : "") + quote(n.ports[k]) + ": " +
                       name(k < n.args.size() ? n.args[k] : n.clocks[k - n.args.size()].clock.node);
            return out + "]";
        }
        case Node::Pin: return "pin " + n.type.text() + " " + list(n, 0, 1) + " " + quote(n.text);
        case Node::Constants: break;
        }
        return "";
    }
};

} // namespace

uint32_t SourceTable::find(slang::SourceRange range) {
    auto [known, is_new_range] = known_ranges.try_emplace({range.start(), range.end()}, 0);
    if (!is_new_range)
        return known->second;
    // Code from a macro counts as coming from where the macro is used.
    auto start = manager.getFullyExpandedLoc(range.start());
    auto end = manager.getFullyExpandedLoc(range.end());
    uint64_t from = start.offset(), to = end.offset();
    if (end.buffer() != start.buffer() || to <= from)
        to = from + 1;
    slang::SourceLocation last(start.buffer(), to - 1);
    std::string file(manager.getFileName(start));
    auto [f, is_new] = file_ids.try_emplace(file, uint32_t(files.size()));
    if (is_new)
        files.push_back(file);
    auto point = [&](slang::SourceLocation l) {
        return std::to_string(manager.getLineNumber(l)) + "." + std::to_string(manager.getColumnNumber(l));
    };
    std::string text = std::to_string(f->second) + ":" + point(start) + "-" + point(last);
    auto [s, fresh] = source_ids.try_emplace(text, uint32_t(source_text.size()));
    if (fresh)
        source_text.push_back(text);
    return known->second = s->second;
}

std::string SourceTable::text() const {
    std::string out;
    for (size_t i = 0; i < files.size(); i++)
        out += "file " + std::to_string(i) + " " + quote(files[i]) + "\n";
    for (size_t i = 0; i < source_text.size(); i++)
        out += "src " + std::to_string(i) + " = " + source_text[i] + "\n";
    return out;
}

void Design::add(const BackendGraphBuilder &recording, const std::string &key, const std::string &name, bool is_top) {
    auto find = [&](const std::string &cell) -> const LoweredModule * {
        auto known = by_key.find(cell);
        return known == by_key.end() ? nullptr : known->second;
    };
    LoweredModule module = Lowering(recording, sources, warn, find, is_top).run();
    module.name = name;
    for (int k = 2; modules.count(module.name) && modules.at(module.name).body != module.body; k++)
        module.name = name + "_" + std::to_string(k);
    std::string chosen = module.name;
    by_key[key] = &modules.try_emplace(chosen, std::move(module)).first->second;
}

std::string Design::text() const {
    std::string out = "ir 0\n" + sources.text();
    for (auto &[name, module] : modules)
        out += "module " + quote(name) + " {\n" + module.body + "}\n";
    return out;
}

} // namespace importer
