// synth-import: SystemVerilog in, IR text out.
#include <algorithm>
#include <fstream>
#include <iostream>
#include <optional>
#include <set>

#include <pthread.h>

#include "backend_builder.h"
#include "diag.h"
#include "lower.h"
#include "slang/ast/Compilation.h"
#include "slang/ast/symbols/CompilationUnitSymbols.h"
#include "slang/ast/symbols/InstanceSymbols.h"
#include "slang/ast/symbols/ParameterSymbols.h"
#include "slang/diagnostics/DiagnosticEngine.h"
#include "slang/driver/Driver.h"

using namespace slang_frontend;

namespace {

const slang::DiagCode NotSupported(slang::DiagSubsystem::Netlist, 9000);
const slang::DiagCode Undriven(slang::DiagSubsystem::Netlist, 9001);


void issue(slang::DiagnosticEngine &engine, slang::DiagCode code, slang::SourceRange range, std::string message) {
    slang::Diagnostic d(code, range.start());
    d << std::move(message);
    if (range.start().valid())
        d << range;
    engine.issue(d);
}

// Passes on what sv-elab found, once.
void report_issued(slang::driver::Driver &driver, NetlistContext &netlist) {
    slang::Diagnostics issued;
    issued.append_range(std::exchange(netlist.issued_diagnostics, {}));
    issued.sort(driver.sourceManager);
    for (size_t i = 0; i < issued.size(); i++)
        if (i == 0 || !(issued[i] == issued[i - 1]))
            driver.diagEngine.issue(issued[i]);
}

// The definition's name, with the value of each parameter that was set if that isn't too long. Modules that differ
// but get the same name are numbered.
std::string module_name(const slang::ast::InstanceBodySymbol &body) {
    std::string out(body.name);
    for (auto *p : body.getParameters()) {
        if (p->symbol.kind != slang::ast::SymbolKind::Parameter)
            continue;
        auto &parameter = p->symbol.as<slang::ast::ParameterSymbol>();
        auto &value = parameter.getValue();
        if (parameter.isLocalParam() || !parameter.isOverridden() || !value.isInteger() || value.integer().hasUnknown())
            continue;
        std::string digits = value.integer().toString(slang::LiteralBase::Decimal, false);
        std::replace(digits.begin(), digits.end(), '-', 'm');
        out += "_" + std::string(parameter.name) + digits;
    }
    return out.size() > 60 ? std::string(body.name) : out;
}

int run(int argc, char **argv) {
    slang::driver::Driver driver;
    driver.addStandardArgs();
    SynthesisSettings settings;
    settings.addOptions(driver.cmdLine);
    std::optional<std::string> output;
    std::optional<bool> trust, help;
    std::optional<uint32_t> array_bits;
    driver.cmdLine.add("-h,--help", help, "Print this help");
    driver.cmdLine.add("--ir-output", output, "Write the IR to this file instead of standard output", "<file>");
    driver.cmdLine.add("--trust-unique", trust,
                       "Let `unique` and `priority` drop cases that aren't covered. If the claim is wrong, "
                       "the hardware won't match the RTL");
    driver.cmdLine.add("--max-array-bits", array_bits, "Largest array to build from registers and not as a memory (default 4096)",
                       "<bits>");
    diag::setup_messages(driver.diagEngine);
    driver.diagEngine.setMessage(diag::HighImpedanceUnsupported, "high-impedance values (Z) aren't supported yet");
    driver.diagEngine.setSeverity(diag::HighImpedanceUnsupported, slang::DiagnosticSeverity::Error);
    driver.diagEngine.setMessage(NotSupported, "{}");
    driver.diagEngine.setSeverity(NotSupported, slang::DiagnosticSeverity::Error);
    // It's built from registers instead, or rejected if it's too large for that.
    driver.diagEngine.setSeverity(diag::MemoryNotInferred, slang::DiagnosticSeverity::Warning);
    driver.diagEngine.setMessage(Undriven, "{}");
    driver.diagEngine.setSeverity(Undriven, slang::DiagnosticSeverity::Warning);
    if (!driver.parseCommandLine(argc, argv))
        return 2;
    if (help.value_or(false)) {
        std::cout << driver.cmdLine.getHelpText("synth-import: SystemVerilog in, IR text out");
        return 0;
    }
    trust_unique = trust.value_or(false);
    if (settings.allow_dual_edge_ff.value_or(false)) {
        std::cerr << "error: --allow-dual-edge-ff isn't supported, because the IR has no register with two edges\n";
        return 2;
    }
    fixup_options(settings, driver);
    settings.disable_instance_caching = true; // the names of modules rely on this
    if (!driver.processOptions())
        return 2;
    catch_forbidden_options(driver);
    if (!driver.parseAllSources())
        return 1;
    auto compilation = driver.createCompilation();
    driver.reportCompilation(*compilation, true);
    if (driver.diagEngine.getNumErrors()) {
        (void)driver.reportDiagnostics(true);
        return 1;
    }
    // A black box that nothing uses isn't a design. Libraries come with one for each of their RAMs.
    std::vector<const slang::ast::InstanceSymbol *> tops;
    for (auto *top : compilation->getRoot().topInstances) {
        NetlistContext context(std::make_unique<BackendGraphBuilder>(), settings, *compilation, *top);
        if (!context.is_blackbox(top->body.getDefinition()))
            tops.push_back(top);
    }
    if (tops.size() != 1) {
        (void)driver.reportDiagnostics(true);
        std::cerr << "error: expected one top-level module, found " << tops.size() << ". Choose one with --top\n";
        return 1;
    }
    auto &engine = driver.diagEngine;
    HierarchyQueue queue;
    NetlistContext top(std::make_unique<BackendGraphBuilder>(), settings, *compilation, *tops[0]);
    top.backend->max_array_bits = array_bits.value_or(top.backend->max_array_bits);
    std::string text;
    auto report_all = [&] {
        report_issued(driver, top);
        for (auto *netlist : queue.queue)
            report_issued(driver, *netlist);
    };
    auto populate = [&](NetlistContext &netlist) {
        // For anything that sv-elab builds without saying what it's for.
        auto &definition = netlist.realm.getDefinition();
        netlist.backend->source = {definition.location, definition.location + definition.name.size()};
        populate_netlist(queue, netlist);
    };
    try {
        populate(top);
        // Each module adds the instances that it keeps to the end of the queue.
        for (size_t i = 0; i < queue.queue.size(); i++)
            populate(*queue.queue[i]);
        report_all();
        if (!engine.getNumErrors()) {
            std::set<std::pair<slang::SourceLocation, std::string>> warned; // each bit and each instance warns
            importer::Design design(driver.sourceManager, [&](auto range, auto &message) {
                if (warned.emplace(range.start(), message).second)
                    issue(engine, Undriven, range, message);
            });
            for (size_t i = queue.queue.size(); i-- > 0;) {
                auto &netlist = *queue.queue[i];
                design.add(*netlist.backend, module_type_id(netlist.realm), module_name(netlist.realm), false);
                netlist.backend.reset(); // it can be large, and nothing reads it again
            }
            design.add(*top.backend, "", std::string(tops[0]->name), true);
            text = design.text();
        }
    } catch (const Unsupported &e) {
        report_all();
        issue(engine, NotSupported, e.range, e.what());
    } catch (const InternalError &e) {
        report_all();
        issue(engine, NotSupported, e.range, e.what());
    }
    if (!driver.reportDiagnostics(true))
        return 1;
    if (!output) {
        std::cout << text;
        return 0;
    }
    std::ofstream file(*output);
    file << text;
    file.close();
    if (!file) {
        std::cerr << "error: can't write " << *output << "\n";
        return 1;
    }
    return 0;
}

} // namespace

// Lowering recurses along paths through the logic, which can be long, so it gets a big stack.
int main(int argc, char **argv) {
    struct Job {
        int argc;
        char **argv;
        int result;
    } job{argc, argv, 1};
    pthread_attr_t attributes;
    pthread_attr_init(&attributes);
    pthread_attr_setstacksize(&attributes, size_t(1) << 30);
    pthread_t thread;
    auto body = [](void *p) -> void * {
        auto *job = static_cast<Job *>(p);
        job->result = run(job->argc, job->argv);
        return nullptr;
    };
    if (pthread_create(&thread, &attributes, body, &job)) {
        std::cerr << "error: can't start the main thread\n";
        return 1;
    }
    pthread_join(thread, nullptr);
    return job.result;
}
