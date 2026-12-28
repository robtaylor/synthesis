# synth-import, the SystemVerilog importer.
cmake_minimum_required(VERSION 3.28)
project(synth-import CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

include(FetchContent)

# Uses an installed slang 12.3 if CMAKE_PREFIX_PATH names one.
find_package(slang 12.3 EXACT CONFIG QUIET)
if(NOT slang_FOUND)
  set(SLANG_INCLUDE_TOOLS OFF)
  set(SLANG_INCLUDE_TESTS OFF)
  FetchContent_Declare(slang
    GIT_REPOSITORY https://github.com/MikePopoloski/slang.git
    GIT_TAG 2613558e280b54f35094461a69e60a885be4e2fe) # v12.3
  FetchContent_MakeAvailable(slang)
endif()

# sv-elab turns SystemVerilog into operations. We supply its backend, so it's
# built from source files here. Its submodules are slang and fmt, which we have.
FetchContent_Declare(sv_elab
  GIT_REPOSITORY https://github.com/povik/sv-elab.git
  GIT_TAG 906dd8b
  GIT_SUBMODULES ""
  PATCH_COMMAND git apply ${CMAKE_CURRENT_SOURCE_DIR}/patches/sv-elab.patch
  UPDATE_DISCONNECTED ON
  SOURCE_SUBDIR none) # don't run its own build
FetchContent_MakeAvailable(sv_elab)

file(GLOB SV_ELAB_SOURCES ${sv_elab_SOURCE_DIR}/src/*.cc)

add_executable(synth-import
  src/builder.cc
  src/lower.cc
  src/main.cc
  ${SV_ELAB_SOURCES})
target_include_directories(synth-import PRIVATE
  src
  ${sv_elab_SOURCE_DIR}/src
  ${sv_elab_SOURCE_DIR}/third_party/hashlib)
target_compile_definitions(synth-import PRIVATE SLANG_NO_YOSYS SLANG_MUX_LOWERING)
target_link_libraries(synth-import PRIVATE slang::slang)
