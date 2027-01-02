{ ... }:
{
  type = "kvm";
  name = "efi-firmware-features";
  memory = {
    unit = "KiB";
    count = 1048576;
  };
  vcpu.count = 2;
  os = {
    type = "hvm";
    arch = "x86_64";
    machine = "q35";
    firmware = {
      type = "efi";
      feature = [
        {
          enabled = false;
          name = "secure-boot";
        }
        {
          enabled = false;
          name = "enrolled-keys";
        }
      ];
    };
  };
}
