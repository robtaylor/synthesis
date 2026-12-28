// Records what sv-elab builds. Nothing is interpreted here: lower.cc turns the
// recording into IR once every signal has its driver.
#pragma once

#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "slang/ast/expressions/Operator.h"
#include "slang/text/SourceLocation.h"
#include "slang_frontend.h"

namespace slang_frontend {

// RTL that version 0 of the IR can't express.
struct Unsupported : std::runtime_error {
    slang::SourceRange range;
    Unsupported(slang::SourceRange range, const std::string &message)
        : std::runtime_error(message), range(range) {}
};

struct Recorded {
    enum Kind { Constants, Signal, Register, Unary, Binary, Demux, Select, BitSelect, Shift } kind;
    uint32_t width;
    slang::SourceRange source;
    std::vector<ir::Value> in = {};
    ast::UnaryOperator unary = {};
    ast::BinaryOperator binary = {};
    bool a_signed = false, b_signed = false;

    // Signals only. A signal is a named variable or a temporary.
    std::string name = {};
    bool is_signed = false;
    bool is_array = false;
    bool is_input = false;
    ir::Value driver = {}; // one per bit; the op's own bit while undriven
    ir::Value init = {};   // constants, or empty

    // Registers only. `in` is {next}, or {next, async value} with a trigger.
    ir::Net clock = {}, enable = {}, trigger = {};
    bool posedge = true, enable_high = true, trigger_high = true;
    ir::Value target = {}; // the signal bits it drives
};

struct RecordedOutput {
    std::string name;
    ir::Value value;
    slang::SourceRange source;
};

class BackendGraphBuilder : public BackendGraphBuilderBase {
public:
    std::vector<Recorded> ops{{Recorded::Constants, 3, {}}};
    std::vector<RecordedOutput> outputs;
    std::string name;

    // What the frontend is working on, set by transfer_attrs and restored by AttributeGuard.
    slang::SourceRange source;
    bool symbol_is_signed = false;
    bool symbol_is_array = false;

    // Arrays of registers with more bits than this need a memory.
    uint32_t max_array_bits = 4096;

    std::unique_ptr<BackendGraphBuilder> start_new_graph(std::string_view graph_name);
    void finalize() {}
    std::string new_id(const std::string &base = {});

    ir::Value Unop(ast::UnaryOperator op, ir::Value a, bool a_signed, uint64_t width) override;
    ir::Value Biop(ast::BinaryOperator op, ir::Value a, ir::Value b, bool a_signed, bool b_signed,
                   uint64_t width) override;
    ir::Value Demux(ir::Value a, ir::Value s) override;
    ir::Value Bwmux(ir::Value a, ir::Value b, ir::Value s) override;
    ir::Value Bmux(ir::Value a, ir::Value s) override;
    ir::Value Shift(ir::Value a, ir::Value s, bool s_signed, uint64_t width) override;
    ir::Value Shiftx(ir::Value a, ir::Value s, bool s_signed, uint64_t width) override;
    ir::Value Mux(ir::Value a, ir::Value b, ir::Net s) override;

    ir::Value add_placeholder_signal(uint64_t width, std::string_view name, bool is_public) override;
    void connect(ir::Value target, ir::Value source) override;
    void set_initialization(ir::Value signal, TritVector init) override;
    void add_input(std::string_view name, ir::Value signal) override;
    void add_output(std::string_view name, ir::Value signal) override;

    void add_dff(std::string_view name, const ir::Net clk, const ir::Value &d, const ir::Value &q,
                 bool posedge) override;
    void add_dffe(std::string_view name, const ir::Net clk, const ir::Net en, const ir::Value &d,
                  const ir::Value &q, bool posedge, bool enable_high) override;
    void add_aldff(std::string_view name, const ir::Net clk, const ir::Net trigger, const ir::Value &d,
                   const ir::Value &q, const ir::Value &loaded, bool posedge, bool trigger_high) override;
    void add_aldffe(std::string_view name, const ir::Net clk, const ir::Net en, const ir::Net trigger,
                    const ir::Value &d, const ir::Value &q, const ir::Value &loaded, bool posedge,
                    bool enable_high, bool trigger_high) override;

    // Not in version 0.
    void add_dual_edge_aldff(const std::string &, ir::Net, ir::Net, const ir::Value &, const ir::Value &,
                             const ir::Value &, bool) override;
    void add_dffsre(std::string_view, const ir::Net, const ir::Net, const ir::Net, const ir::Net,
                    const ir::Value &, const ir::Value &, bool, bool, bool, bool) override;
    void add_instance(std::string_view cell_type, std::vector<PortConnection>) override;
    void instantiate_blackbox(std::string_view cell_type, std::string_view, std::span<PortConnection>,
                              std::span<ParameterValue>) override;
    ir::Memory *add_memory(std::string_view, uint64_t, slang::ConstantRange) override;
    void add_read_port(ir::Memory *, ir::Value, ir::Value) override;
    ir::WritePort *add_write_port(ir::Memory *, std::span<ir::WritePort *>, bool, bool, ir::Net,
                                  const ir::Value &, const ir::Value &, const ir::Value &) override;
    void add_memory_init(ir::Memory *, uint64_t, bool, TritVector) override;

private:
    unsigned next_id = 0;
    ir::Value record(Recorded op);
    Recorded make(Recorded::Kind kind, uint64_t width, std::vector<ir::Value> in) const;
    void add_register(std::string_view name, Recorded reg, const ir::Value &q);
    [[noreturn]] void unsupported(const std::string &what) const;
};

// sv-elab opens one of these around the work for each expression, statement or
// symbol, then calls transfer_attrs to say which.
class AttributeGuard {
public:
    AttributeGuard(GraphBuilder &graph)
        : builder(*graph.backend), source(builder.source), symbol_is_signed(builder.symbol_is_signed),
          symbol_is_array(builder.symbol_is_array) {}
    ~AttributeGuard() {
        builder.source = source;
        builder.symbol_is_signed = symbol_is_signed;
        builder.symbol_is_array = symbol_is_array;
    }
    template <typename Id, typename T> void set(Id, T) {}

    BackendGraphBuilder &builder;

private:
    slang::SourceRange source;
    bool symbol_is_signed, symbol_is_array;
};

// Whether `unique` and `priority` may be used to drop cases. Read by the
// patched sv-elab.
extern bool trust_unique;

} // namespace slang_frontend
