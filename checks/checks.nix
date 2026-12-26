stuff: mklib:
let
  lib = mklib stuff;
  teststuff =
    {
      packages =
        {
          writeTextFile = stuff.packages.writeTextFile;
          runCommand = name: args: script: "BUILD " + name;
          qemu = "QEMU_PATH";
          OVMFFull.fd = "OVMFFull_FD_PATH";
        };
    };
  testlib = mklib teststuff;
  test = xlib: dirpath:
    let
      found = xlib.writeXML (import "${dirpath}/input.nix" testlib);
      expected = "${dirpath}/expected.xml";
    in
    stuff.packages.runCommand "check" { }
      ''
        diff -u ${expected} ${found}
        echo "pass" > $out
      '';
  validate = schema: xlib: dirpath:
    let
      found = xlib.writeXML (import "${dirpath}/input.nix" testlib);
    in
    stuff.packages.runCommand "validate-${schema}" { }
      ''
        ${stuff.packages.libvirt}/bin/virt-xml-validate ${found} ${schema}
        echo "pass" > $out
      '';
in
{
  network-empty = test testlib.network network/empty;
  network-bridge = test testlib.network network/bridge;
  network-dnsmasq-options = test testlib.network network/dnsmasq-options;
  network-dnsmasq-options-validate = validate "network" testlib.network network/dnsmasq-options;

  domain-empty = test testlib.domain domain/empty;
  domain-linux-1 = test testlib.domain domain/template-linux-1;
  domain-linux-2 = test testlib.domain domain/template-linux-2;
  domain-lxc = test testlib.domain domain/template-lxc;
  domain-windows-1 = test testlib.domain domain/template-windows-1;
  domain-windows-2 = test testlib.domain domain/template-windows-2;
  domain-windows-3 = test testlib.domain domain/template-windows-3;
  domain-win11 = test testlib.domain domain/win11;
  domain-issues = test testlib.domain domain/issues;
  domain-schema-valid = test testlib.domain domain/schema-valid;
  domain-schema-valid-validate = validate "domain" testlib.domain domain/schema-valid;

  pool-empty = test testlib.pool pool/empty;

  volume-typical = test testlib.volume volume/typical;

  virtio-iso = lib.guest-install.virtio-win.iso;
} // stuff.packages.lib.optionalAttrs stuff.packages.stdenv.hostPlatform.isx86_64
  {
    # The Windows template is x86_64 only and names these files, which are
    # AAVMF_*.ms.fd on aarch64
    ovmf-secboot =
      stuff.packages.runCommand "ovmf-secboot" { }
        ''
          test -f ${stuff.packages.OVMFFull.fd}/FV/OVMF_CODE.ms.fd
          test -f ${stuff.packages.OVMFFull.fd}/FV/OVMF_VARS.ms.fd
          echo "pass" > $out
        '';
  }
