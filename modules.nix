bySystem:
let
  concatStr = builtins.concatStringsSep "";
  concatStrMap = f: x: concatStr (builtins.map f x);

  commonModule = { lib, pkgs, ... }:
    let
      inherit (bySystem.${pkgs.stdenv.hostPlatform.system}) packages;
      mkObjectOption = with lib.types; { singular, plural, extraOptions ? { } }: lib.mkOption
        {
          type = nullOr (listOf (submodule
            {
              options = extraOptions //
                {
                  definition = lib.mkOption
                    {
                      type = path;
                      description = "path to " + singular + " definition XML";
                    };
                  active = lib.mkOption
                    {
                      type = nullOr bool;
                      default = null;
                      description = "state to put the " + singular + " in (or null for ignore)";
                    };
                  restart = lib.mkOption
                    {
                      type = nullOr bool;
                      default = null;
                      description = "whether to restart on activation (or null to only restart when changed)";
                    };
                };
            }));
          default = null;
          description = "libvirt " + plural;
        };
    in
    {
      options.virtualisation.libvirt = with lib.types;
        {
          enable = lib.mkOption
            {
              type = bool;
              default = false;
              description = "Enable management of libvirt objects";
            };
          package = lib.mkOption
            {
              type = package;
              default = packages.libvirt;
              description = "libvirt package to use";
            };
          verbose = lib.mkOption
            {
              type = bool;
              default = false;
              description = "Verbose output during module activation (for debugging)";
            };
          swtpm.enable = lib.mkOption
            {
              type = bool;
              default = false;
              description = "Make software TPM emulator available to libvirt";
            };
          connections = lib.mkOption
            {
              type = attrsOf
                (submodule
                  {
                    options =
                      {
                        domains = mkObjectOption
                          {
                            singular = "domain";
                            plural = "domains";
                          };
                        networks = mkObjectOption
                          {
                            singular = "network";
                            plural = "networks";
                          };
                        pools = mkObjectOption
                          {
                            singular = "pool";
                            plural = "pools";
                            extraOptions =
                              {
                                volumes = lib.mkOption
                                  {
                                    type = listOf
                                      (submodule
                                        {
                                          options =
                                            {
                                              present = lib.mkOption
                                                {
                                                  type = bool;
                                                  default = true;
                                                  description = "whether the volume should exist";
                                                };
                                              name = lib.mkOption
                                                {
                                                  type = nullOr str;
                                                  description = "name of the volume (for present=false)";
                                                  default = null;
                                                };
                                              definition = lib.mkOption
                                                {
                                                  type = nullOr path;
                                                  description = "path to volume definition XML";
                                                  default = null;
                                                };
                                            };
                                        });
                                    default = [ ];
                                    description = "volumes to create if missing";
                                  };
                              };
                          };
                      };
                  });
              default = { };
              description = "set of objects, keyed by hypervisor connection URI (e.g. \"qemu:///system\" or \"qemu:///session\")";
            };
        };
    };

  activationFor = { packages, moduleHelperFile, ... }: cfg:
    let
      scriptForConnection = with builtins; connection:
        let
          opts = getAttr connection cfg.connections;
          jsonFile = packages.writeText "nixvirt module script" (builtins.toJSON opts);
          verboseFlag = if cfg.verbose then "-v" else "";
        in
        "${moduleHelperFile cfg.package} ${verboseFlag} --connect ${connection} ${jsonFile}\n";

      extraPackages = [ packages.qemu-utils ] ++ (if cfg.swtpm.enable then [ packages.swtpm ] else [ ]);
      extraPaths = concatStrMap (p: "${p}/bin:") extraPackages;
      script = "PATH=${extraPaths}$PATH\n" + concatStrMap scriptForConnection (builtins.attrNames cfg.connections);
    in
    {
      inherit extraPackages script;
    };

  systemdModule = { config, lib, pkgs, ... }:
    let
      cfg = config.virtualisation.libvirt;
      activation = activationFor bySystem.${pkgs.stdenv.hostPlatform.system} cfg;
    in
    {
      imports = [ commonModule ];
      config = lib.mkIf cfg.enable
        {
          systemd.services.nixvirt =
            {
              enable = true;
              serviceConfig.Type = "oneshot";
              description = "Configure libvirt objects";
              requires = [ "libvirtd.service" ];
              after = [ "libvirtd.service" ];
              inherit (activation) script;
            };
        };
    };

  homeModule = { config, lib, pkgs, ... }:
    let
      cfg = config.virtualisation.libvirt;
      activation = activationFor bySystem.${pkgs.stdenv.hostPlatform.system} cfg;
    in
    {
      imports = [ commonModule ];
      config = lib.mkIf cfg.enable
        {
          home.packages = activation.extraPackages;
          home.activation.NixVirt = lib.hm.dag.entryAfter [ "installPackages" ] activation.script;
        };
    };

  systemManagerModule = { config, lib, ... }:
    {
      imports = [ systemdModule ];
      config = lib.mkIf config.virtualisation.libvirt.enable
        {
          systemd.services.nixvirt.wantedBy = [ "system-manager.target" ];
        };
    };

  nixosModule = { config, lib, pkgs, ... }:
    let
      systemPackages = bySystem.${pkgs.stdenv.hostPlatform.system};
      inherit (systemPackages) packages;
      cfg = config.virtualisation.libvirt;
    in
    {
      imports = [ systemdModule ];
      config = lib.mkIf cfg.enable
        {
          environment.systemPackages = (activationFor systemPackages cfg).extraPackages;
          systemd.services.nixvirt.wantedBy = [ "multi-user.target" ];
          virtualisation.libvirtd =
            {
              enable = true;
              package = lib.mkDefault cfg.package;
              qemu.swtpm =
                if cfg.swtpm.enable then
                  {
                    enable = true;
                    package = packages.swtpm;
                  }
                else { };
            };
        };
    };
in
{
  inherit nixosModule homeModule systemManagerModule;
}
