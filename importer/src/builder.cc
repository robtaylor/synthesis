#include "backend_builder.h"

#include "slang/ast/Statement.h"
#include "slang/ast/symbols/ValueSymbol.h"
#include "slang/ast/types/Type.h"

namespace ir {

Value::Value(const slang_frontend::TritVector &c) {
    for (auto t : c)
        nets.push_back(Net(t));
}

slang_frontend::TritVector Value::as_const() const {
    std::vector<slang_frontend::Trit> bits;
    for (Net n : nets)
        bits.push_back(n.as_trit());
    return slang_frontend::TritVector(bits);
}

} // namespace ir

namespace slang_frontend {

bool trust_unique = false;

std::unique_ptr<BackendGraphBuilder> BackendGraphBuilder::start_new_graph(std::string_view) {
    unsupported("module instances");
}

std::string BackendGraphBuilder::new_id(const std::string &base) {
    return "$" + base + "$" + std::to_string(next_id++);
}

void BackendGraphBuilder::unsupported(const std::string &what) const {
    throw Unsupported(source, what + " aren't supported yet");
}

Recorded BackendGraphBuilder::make(Recorded::Kind kind, uint64_t width, std::vector<ir::Value> in) const {
    Recorded op{kind, uint32_t(width), source};
    op.in = std::move(in);
    return op;
}

ir::Value BackendGraphBuilder::record(Recorded op) {
    ir::Value out;
    for (uint32_t i = 0; i < op.width; i++)
        out.append(ir::Net(uint32_t(ops.size()), i));
    ops.push_back(std::move(op));
    return out;
}

ir::Value BackendGraphBuilder::Unop(ast::UnaryOperator op, ir::Value a, bool a_signed, uint64_t width) {
    auto r = make(Recorded::Unary, width, {a});
    r.unary = op;
    r.a_signed = a_signed;
    return record(std::move(r));
}

ir::Value BackendGraphBuilder::Biop(ast::BinaryOperator op, ir::Value a, ir::Value b, bool a_signed,
                                    bool b_signed, uint64_t width) {
    auto r = make(Recorded::Binary, width, {a, b});
    r.binary = op;
    r.a_signed = a_signed;
    r.b_signed = b_signed;
    return record(std::move(r));
}

ir::Value BackendGraphBuilder::Demux(ir::Value a, ir::Value s) {
    return record(make(Recorded::Demux, a.width() << s.width(), {a, s}));
}

ir::Value BackendGraphBuilder::Bwmux(ir::Value a, ir::Value b, ir::Value s) {
    return record(make(Recorded::BitSelect, a.width(), {a, b, s}));
}

ir::Value BackendGraphBuilder::Bmux(ir::Value a, ir::Value s) {
    return record(make(Recorded::Select, a.width() >> s.width(), {a, s}));
}

ir::Value BackendGraphBuilder::Mux(ir::Value a, ir::Value b, ir::Net s) {
    return record(make(Recorded::Select, a.width(), {ir::Value{b, a}, s}));
}

ir::Value BackendGraphBuilder::Shift(ir::Value a, ir::Value s, bool s_signed, uint64_t width) {
    auto r = make(Recorded::Shift, width, {a, s});
    r.b_signed = s_signed;
    return record(std::move(r));
}

// Bits from outside `a` are X here. Zero is one of the values X allows.
ir::Value BackendGraphBuilder::Shiftx(ir::Value a, ir::Value s, bool s_signed, uint64_t width) {
    return Shift(a, s, s_signed, width);
}

ir::Value BackendGraphBuilder::add_placeholder_signal(uint64_t width, std::string_view name, bool) {
    auto r = make(Recorded::Signal, width, {});
    r.name = name;
    r.is_signed = symbol_is_signed;
    r.is_array = symbol_is_array;
    ir::Value out = record(std::move(r));
    if (!out.empty())
        ops.back().driver = out;
    return out;
}

void BackendGraphBuilder::connect(ir::Value target, ir::Value source) {
    assert_invariant(target.size() == source.size());
    for (uint64_t i = 0; i < target.size(); i++) {
        ir::Net t = target[i];
        Recorded &signal = ops[t.op];
        assert_invariant(signal.kind == Recorded::Signal);
        if (signal.driver[t.bit] != t)
            throw Unsupported(signal.source, "'" + signal.name + "' has more than one driver");
        signal.driver[t.bit] = source[i];
    }
}

void BackendGraphBuilder::set_initialization(ir::Value signal, TritVector init) {
    for (uint64_t i = 0; i < signal.size(); i++) {
        Recorded &op = ops[signal[i].op];
        if (op.init.empty())
            op.init = ir::Net().repeat(op.width);
        op.init[signal[i].bit] = ir::Net(init[int(i)]);
    }
}

void BackendGraphBuilder::add_input(std::string_view name, ir::Value signal) {
    Recorded &op = ops[signal[0].op];
    op.is_input = true;
    op.name = name;
}

void BackendGraphBuilder::add_output(std::string_view name, ir::Value signal) {
    if (ops[signal[0].op].is_input)
        throw Unsupported(ops[signal[0].op].source, "inout ports aren't supported yet");
    outputs.push_back({std::string(name), signal, ops[signal[0].op].source});
}

void BackendGraphBuilder::add_register(std::string_view name, Recorded reg, const ir::Value &q) {
    const Recorded &signal = ops[q[0].op];
    if (signal.is_array && signal.width > max_array_bits)
        throw Unsupported(signal.source, "'" + signal.name + "' has " + std::to_string(signal.width) +
                                             " bits, and memories aren't supported yet. Use --max-array-bits to "
                                             "build larger arrays from registers");
    constexpr std::string_view prefix = "$driver$";
    reg.name = name.starts_with(prefix) ? name.substr(prefix.size()) : name;
    reg.target = q;
    connect(q, record(std::move(reg)));
}

void BackendGraphBuilder::add_dff(std::string_view name, const ir::Net clk, const ir::Value &d,
                                  const ir::Value &q, bool posedge) {
    add_dffe(name, clk, Trit::S1, d, q, posedge, true);
}

void BackendGraphBuilder::add_dffe(std::string_view name, const ir::Net clk, const ir::Net en,
                                   const ir::Value &d, const ir::Value &q, bool posedge, bool enable_high) {
    auto r = make(Recorded::Register, q.size(), {d});
    r.clock = clk;
    r.enable = en;
    r.posedge = posedge;
    r.enable_high = enable_high;
    add_register(name, std::move(r), q);
}

void BackendGraphBuilder::add_aldff(std::string_view name, const ir::Net clk, const ir::Net trigger,
                                    const ir::Value &d, const ir::Value &q, const ir::Value &loaded,
                                    bool posedge, bool trigger_high) {
    add_aldffe(name, clk, Trit::S1, trigger, d, q, loaded, posedge, true, trigger_high);
}

void BackendGraphBuilder::add_aldffe(std::string_view name, const ir::Net clk, const ir::Net en,
                                     const ir::Net trigger, const ir::Value &d, const ir::Value &q,
                                     const ir::Value &loaded, bool posedge, bool enable_high,
                                     bool trigger_high) {
    auto r = make(Recorded::Register, q.size(), {d, loaded});
    r.clock = clk;
    r.enable = en;
    r.trigger = trigger;
    r.posedge = posedge;
    r.enable_high = enable_high;
    r.trigger_high = trigger_high;
    add_register(name, std::move(r), q);
}

void BackendGraphBuilder::add_dual_edge_aldff(const std::string &, ir::Net, ir::Net, const ir::Value &,
                                              const ir::Value &, const ir::Value &, bool) {
    unsupported("registers clocked on both edges");
}

void BackendGraphBuilder::add_dffsre(std::string_view, const ir::Net, const ir::Net, const ir::Net,
                                     const ir::Net, const ir::Value &, const ir::Value &, bool, bool, bool,
                                     bool) {
    unsupported("registers with both an asynchronous set and reset");
}

void BackendGraphBuilder::add_instance(std::string_view, std::vector<PortConnection>) {
    unsupported("module instances");
}

void BackendGraphBuilder::instantiate_blackbox(std::string_view cell_type, std::string_view,
                                               std::span<PortConnection>, std::span<ParameterValue>) {
    unsupported("black boxes such as " + std::string(cell_type));
}

ir::Memory *BackendGraphBuilder::add_memory(std::string_view, uint64_t, slang::ConstantRange) {
    unsupported("memories");
}

void BackendGraphBuilder::add_read_port(ir::Memory *, ir::Value, ir::Value) { unsupported("memories"); }

ir::WritePort *BackendGraphBuilder::add_write_port(ir::Memory *, std::span<ir::WritePort *>, bool, bool,
                                                   ir::Net, const ir::Value &, const ir::Value &,
                                                   const ir::Value &) {
    unsupported("memories");
}

void BackendGraphBuilder::add_memory_init(ir::Memory *, uint64_t, bool, TritVector) { unsupported("memories"); }

// The functions below are ones that sv-elab expects its backend to define.

void transfer_attrs(NetlistContext &, const ast::Symbol &from, AttributeGuard &guard) {
    auto start = from.location;
    guard.builder.source = {start, start + from.name.size()};
    if (ast::ValueSymbol::isKind(from.kind)) {
        auto &type = from.as<ast::ValueSymbol>().getType();
        guard.builder.symbol_is_signed = type.isIntegral() && type.isSigned();
        guard.builder.symbol_is_array = type.isUnpackedArray();
    }
}

void transfer_attrs(NetlistContext &, const ast::Statement &from, AttributeGuard &guard) {
    guard.builder.source = from.sourceRange;
}

void transfer_attrs(NetlistContext &, const ast::Expression &from, AttributeGuard &guard) {
    guard.builder.source = from.sourceRange;
}

} // namespace slang_frontend
