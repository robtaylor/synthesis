# The tools for `route.py --flow`, which routes without Docker:
#     nix-shell tests/gate/route.nix --run 'python3 tests/gate/route.py DIRECTORY --flow $FLOW'
# OpenROAD and the flow are from the commits that the image openroad/orfs:latest had on 2026-12-28, so the results of
# both are comparable. The first use compiles OpenROAD.
let
  pkgs = import (builtins.fetchTarball "https://github.com/NixOS/nixpkgs/archive/2996381a2e5e795cb45c4fa0d24255d4684a71f1.tar.gz") { };
  openroad = pkgs.openroad.overrideAttrs (old: {
    version = "26Q4-4490-g51b519df38";
    src = builtins.fetchGit {
      url = "https://github.com/The-OpenROAD-Project/OpenROAD";
      rev = "51b519df387b40584a970e11160b1fbb3f869a05";
      submodules = true;
      shallow = true;
    };
  });
  flow = builtins.fetchGit {
    url = "https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts";
    rev = "511b116c6820eda13c7af5971b774710f8a7ff1a";
    shallow = true;
  };
in
pkgs.mkShellNoCC {
  packages = [
    pkgs.gnumake
    (pkgs.python3.withPackages (python: [ python.pyyaml ]))
  ];
  FLOW = "${flow}/flow";
  OPENROAD_EXE = "${openroad}/bin/openroad";
  YOSYS_EXE = "${pkgs.yosys}/bin/yosys";
}
