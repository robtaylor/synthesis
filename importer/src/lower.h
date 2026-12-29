// Turns recordings into IR text.
#pragma once

#include <functional>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include "backend_builder.h"
#include "graph.h"
#include "slang/text/SourceManager.h"

namespace importer {

using Warn = std::function<void(slang::SourceRange, const std::string &)>;

// The file's tables of sources. Sources are numbered in the order they're first used.
class SourceTable {
public:
    explicit SourceTable(const slang::SourceManager &manager) : manager(manager) {}
    uint32_t find(slang::SourceRange range);
    std::string text() const;

private:
    const slang::SourceManager &manager;
    std::vector<std::string> files, source_text;
    std::map<std::string, uint32_t> file_ids, source_ids;
    std::map<std::pair<slang::SourceLocation, slang::SourceLocation>, uint32_t> known_ranges;
};

struct LoweredModule {
    std::string name;
    std::vector<Port> inputs, outputs;
    std::string body;
};

// An IR file that's being put together, one module at a time.
class Design {
public:
    Design(const slang::SourceManager &manager, Warn warn) : sources(manager), warn(std::move(warn)) {}

    // Adds a module after the ones it uses. `key` is what instances call it, and `name` is what to call it in the file.
    // If a module of that name has the same content already, the two become one. If the content differs, this one gets
    // another name. Throws slang_frontend::Unsupported for RTL that the IR can't express.
    // The top module can have clocks and resets as outputs.
    void add(const slang_frontend::BackendGraphBuilder &recording, const std::string &key, const std::string &name, bool is_top);
    std::string text() const;

private:
    SourceTable sources;
    Warn warn;
    std::map<std::string, LoweredModule> modules; // by name
    std::map<std::string, const LoweredModule *> by_key;
};

} // namespace importer
