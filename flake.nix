{
  description = "LibVirt domain management";

  inputs =
    {
      nixpkgs =
        {
          type = "github";
          owner = "NixOS";
          repo = "nixpkgs";
          ref = "nixos-24.11";
        };
    };

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];

      bySystem = nixpkgs.lib.genAttrs systems (system:
        let
          packages = import nixpkgs { inherit system; };

          python = packages.python3;

          nixvirtPythonModulePackage = packages.runCommand "nixvirtPythonModulePackage" { }
            ''
              mkdir  -p $out/${python.sitePackages}/
              ln -s ${tool/nixvirt.py} $out/${python.sitePackages}/nixvirt.py
            '' // { pythonModule = python; };

          pythonInterpreterPackage = libvirt: python.withPackages (ps:
            [
              (ps.libvirt.override { inherit libvirt; })
              ps.lxml
              ps.xmldiff
              nixvirtPythonModulePackage
            ]);

          setShebang = name: path: libvirt: packages.runCommand name { }
            ''
              sed -e "1s|.*|\#\!${pythonInterpreterPackage libvirt}/bin/python3|" ${path} > $out
              chmod 755 $out
            '';
        in
        {
          inherit packages pythonInterpreterPackage;
          virtdeclareFile = setShebang "virtdeclare" tool/virtdeclare;
          moduleHelperFile = setShebang "nixvirt-module-helper" tool/nixvirt-module-helper;
        });

      eachSystem = f: builtins.mapAttrs (system: f) bySystem;

      mklib = import ./lib.nix;

      modules = import ./modules.nix bySystem;
    in
    {
      lib = mklib { inherit (bySystem.x86_64-linux) packages; };

      apps = eachSystem ({ packages, virtdeclareFile, moduleHelperFile, ... }:
        {
          virtdeclare =
            {
              type = "app";
              program = "${virtdeclareFile packages.libvirt}";
            };

          # for debugging
          nixvirt-module-helper =
            {
              type = "app";
              program = "${moduleHelperFile packages.libvirt}";
            };
        });

      formatter = eachSystem ({ packages, ... }: packages.nixpkgs-fmt);

      packages = eachSystem ({ packages, virtdeclareFile, ... }:
        {
          default = packages.runCommand "NixVirt" { }
            ''
              mkdir -p $out/bin
              ln -s ${virtdeclareFile packages.libvirt} $out/bin/virtdeclare
            '';
        });

      homeModules.default = modules.homeModule;

      nixosModules.default = modules.nixosModule;

      checks = eachSystem ({ packages, pythonInterpreterPackage, ... }:
        import checks/checks.nix { inherit packages pythonInterpreterPackage; } mklib modules.nixosModule);

      devShells = eachSystem ({ packages, ... }:
        {
          default = packages.mkShell
            {
              buildInputs = with packages; [ bashInteractive just ];
            };
        });
    };
}
