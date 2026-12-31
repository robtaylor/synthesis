#!/usr/bin/env bash
# Installs the tools and libraries that CI needs, on Linux x86-64: .github/tools.sh DIRECTORY
# Everything is pinned, because the results in tests/gate/results.json depend on it. What's there already stays, unless
# its version here changed.
set -euo pipefail
mkdir -p "$1"
cd "$1"

BLOOD=0.0.25
YOSYS=2026-12-28
ABC=f53b0162cdf382f6e504949431fb3a4b3503427e
FLOW_SCRIPTS=1c2948c95624a25774aedc459500cb53ee7d5f90
SV2V=0.0.13
IBEX=35c95d7a1324bcb6cd0a89c4276949301e8b4823

# missing DIRECTORY VERSION: whether that version still has to be installed. Removes another one.
missing() {
  [ "$(cat "$1/version" 2>/dev/null)" = "$2" ] && return 1
  rm -rf "./$1"
}

# fetch URL SHA256 FILE
fetch() {
  curl -fsSL --retry 3 -o "$3" "$1"
  echo "$2  $3" | sha256sum --check --quiet
}

# checkout URL COMMIT DIRECTORY
checkout() {
  git init -q "$3"
  git -C "$3" fetch -q --depth 1 "$1" "$2"
  git -C "$3" checkout -q FETCH_HEAD
}

if missing blood "$BLOOD"; then
  mkdir -p blood
  fetch "https://github.com/anomalyco/blood/releases/download/v$BLOOD/blood-$BLOOD-linux-x86_64.tar.gz" \
    0c5e90877eda2a174500dbe02f37b35b0c5e771a7e60919b3eb42cb517fd7e84 blood.tgz
  tar xzf blood.tgz -C blood
  rm blood.tgz
  echo "$BLOOD" > blood/version
fi

# Yosys and Icarus Verilog.
if missing oss-cad-suite "$YOSYS"; then
  fetch "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/$YOSYS/oss-cad-suite-linux-x64-${YOSYS//-/}.tgz" \
    a53bd7a7a214228a779a950a3f898351da4f3382627d38e610020d1ec5f5b4e1 yosys.tgz
  tar xzf yosys.tgz
  rm yosys.tgz
  echo "$YOSYS" > oss-cad-suite/version
fi

if missing abc "$ABC"; then
  checkout https://github.com/berkeley-abc/abc.git "$ABC" abc
  make -C abc -j "$(nproc)" ABC_USE_NO_READLINE=1 abc > abc/build.log 2>&1 || { tail -30 abc/build.log; exit 1; }
  echo "$ABC" > abc/version
fi

if missing asap7 "$FLOW_SCRIPTS"; then
  mkdir -p asap7
  while read -r sum name; do
    fetch "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/$FLOW_SCRIPTS/flow/platforms/asap7/lib/NLDM/$name" \
      "$sum" "asap7/$name"
  done <<'FILES'
fe9f1c18e88ab129d63ad82adc256f3a85c7e38e47dabbe0a96749b41087dea1 asap7sc7p5t_AO_RVT_TT_nldm_211120.lib.gz
49af1e15ef89df27505b522cc0c75801373aad8106a3cacb9017f9995ba0dc9d asap7sc7p5t_DFFHQNV4X_RVT_TT_nldm_FAKE.lib
8d6db2c2f83c3c162be54a5e102b2d379fcaaaef2db5f0b1d4152c395d01fea1 asap7sc7p5t_INVBUF_RVT_TT_nldm_220122.lib.gz
bbe6d904d58c7367de1ed7639e4eae386c65fa0a5af26ae62dc5e4e2ec52b08b asap7sc7p5t_OA_RVT_TT_nldm_211120.lib.gz
57a0b403485b99ebd676942af4673ac086b86c7c75fbdc3e5c0038501dd22ba3 asap7sc7p5t_SEQ_RVT_TT_nldm_220123.lib
073ac4b6b08f272b6953b0ad54d1d9743767a7d15a0e2964ed86cf44c3dbe00e asap7sc7p5t_SIMPLE_RVT_TT_nldm_211120.lib.gz
FILES
  echo "$FLOW_SCRIPTS" > asap7/version
fi

# How ABC maps for Yosys.
if missing scripts "$FLOW_SCRIPTS"; then
  mkdir -p scripts
  fetch "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/$FLOW_SCRIPTS/flow/scripts/abc_speed.script" \
    b9fdf10e71bed1207573261c5496df103d73aaee09d86d327cdfe6afbfa07114 scripts/abc_speed.script
  echo "$FLOW_SCRIPTS" > scripts/version
fi

# Makes Verilog that Yosys can read.
if missing sv2v "$SV2V"; then
  mkdir -p sv2v
  fetch "https://github.com/zachjs/sv2v/releases/download/v$SV2V/sv2v-Linux.zip" \
    552799a1d76cd177b9b4cc63a3e77823a3d2a6eb4ec006569288abeff28e1ff8 sv2v.zip
  unzip -q -j sv2v.zip sv2v-Linux/sv2v -d sv2v
  rm sv2v.zip
  echo "$SV2V" > sv2v/version
fi

if missing ibex "$IBEX"; then
  checkout https://github.com/lowRISC/ibex.git "$IBEX" ibex
  echo "$IBEX" > ibex/version
fi
