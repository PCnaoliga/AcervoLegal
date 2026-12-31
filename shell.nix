{ pkgs ? import <nixpkgs> { } }:

let
  runtime = pkgs.stdenv.cc.cc.lib;
in
pkgs.mkShellNoCC {
  packages = [ runtime ];
  shellHook = ''
    export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [ runtime ]}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  '';
}
