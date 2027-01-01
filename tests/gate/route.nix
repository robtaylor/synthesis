# The tools for `route.py --flow`, which routes without Docker:
#     nix-shell tests/gate/route.nix --run 'python3 tests/gate/route.py DIRECTORY --flow $FLOW'
# They're prebuilt for Linux and macOS. The flow is from the week after OpenROAD 26Q3, so the two fit together. The
# image openroad/orfs:latest is newer, so compare only results that were made the same way.
let
  nixpkgs = builtins.fetchTarball "https://github.com/NixOS/nixpkgs/archive/32495c760d5d963a175b0048d9447612acc3574f.tar.gz";
  pkgs = import nixpkgs { };
  flow = builtins.fetchGit {
    url = "https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts";
    rev = "8fcaf0995c7fc8917eeac944afcaf1b3950ccd6e";
    shallow = true;
  };
in
pkgs.mkShellNoCC {
  packages = [
    pkgs.gnumake
    (pkgs.python3.withPackages (python: [ python.pyyaml ]))
  ];
  FLOW = "${flow}/flow";
  OPENROAD_EXE = "${pkgs.openroad}/bin/openroad";
  YOSYS_EXE = "${pkgs.yosys}/bin/yosys";
}
