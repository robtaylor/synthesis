// Turns a recording into IR text.
#pragma once

#include <functional>
#include <string>

#include "backend_builder.h"
#include "slang/text/SourceManager.h"

namespace importer {

using Warn = std::function<void(slang::SourceRange, const std::string &)>;

// Throws slang_frontend::Unsupported for RTL that the IR can't express.
std::string lower(const slang_frontend::BackendGraphBuilder &recording, const slang::SourceManager &sources,
                  const Warn &warn);

} // namespace importer
