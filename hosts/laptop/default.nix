# Host control panel: laptop (Intel + GNOME Catppuccin Mocha)
# Personal settings (username, full name, hostname, timezone) are loaded from `local/local.nix` (gitignored).

{ ... }:

{
  imports = [
    ./hardware-configuration.nix
    ./wifi-intel.nix
  ];

  # Hardware profile and enabled features for this machine
  my = {
    hardware.gpu = "intel"; # "intel" | "amd" | "nvidia" | "none"

    desktop = {
      gnome.enable = true;
      guake.enable = true;
      vicinae.enable = true;
    };

    apps = {
      browsers.enable = true;
      antigravity.enable = true;
      docker.enable = true;
      localsend.enable = true;
    };
  };

  # Intel thermal management
  services.thermald.enable = true;

  # Chrome extension policies for smoother video playback
  programs.chromium = {
    enable = true;
    extraOpts = {
      ExtensionSettings = {
        # enhanced-h264ify (prefer H.264 hardware decoding on YouTube)
        "omkfmpieigblcllmkgbflkikinpkodlk" = {
          installation_mode = "normal_installed";
          update_url = "https://clients2.google.com/service/update2/crx";
        };
        # Dark Reader (disable on YouTube, use native dark mode)
        "eimadpbcbfnmbkopoojfekhnkhdbieeh" = {
          runtime_blocked_hosts = [
            "*://*.youtube.com"
            "*://youtube.com"
          ];
        };
      };
    };
  };

  # Initial NixOS state version (do not change after installation)
  system.stateVersion = "26.05";
}
