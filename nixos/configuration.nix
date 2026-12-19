# Edit this configuration file to define what should be installed on
# your system. Help is available in the configuration.nix(5) man page, on
# https://search.nixos.org/options and in the NixOS manual (`nixos-help`).

{ config, lib, pkgs, inputs, meta, ... }:

let
  kubeVipManifest = pkgs.writeText "kube-vip.yaml" ''
    apiVersion: v1
    kind: Pod
    metadata:
      name: kube-vip
      namespace: kube-system
    spec:
      priorityClassName: system-node-critical
      containers:
      - name: kube-vip
        image: ghcr.io/kube-vip/kube-vip:v1.3.2
        imagePullPolicy: IfNotPresent
        args:
        - manager
        env:
        - name: vip_arp
          value: "true"
        - name: port
          value: "6443"
        - name: vip_nodename
          valueFrom:
            fieldRef:
              fieldPath: spec.nodeName
        - name: vip_interface
          value: "enp2s0"
        - name: vip_subnet
          value: "32"
        - name: cp_enable
          value: "true"
        - name: cp_namespace
          value: "kube-system"
        - name: address
          value: "192.168.1.121"
        - name: vip_leaderelection
          value: "true"
        - name: vip_leaseduration
          value: "15"
        - name: vip_renewdeadline
          value: "10"
        - name: vip_retryperiod
          value: "2"
        - name: lb_enable
          value: "true"
        - name: lb_port
          value: "6443"
        - name: lb_fwdmethod
          value: "local"
        resources:
          requests:
            cpu: 25m
            memory: 32Mi
          limits:
            memory: 128Mi
        securityContext:
          capabilities:
            add:
            - NET_ADMIN
            - NET_RAW
            drop:
            - ALL
        volumeMounts:
        - mountPath: /etc/kubernetes/admin.conf
          name: kubeconfig
      hostAliases:
      - hostnames:
        - kubernetes
        ip: 127.0.0.1
      hostNetwork: true
      volumes:
      - hostPath:
          path: /etc/rancher/k3s/k3s.yaml
        name: kubeconfig
  '';
in
{
  imports =
    [ # Include the results of the hardware scan.
        inputs.sops-nix.nixosModules.sops
    ];

  nix = {
    package = pkgs.nixVersions.stable;
    extraOptions = ''
      experimental-features = nix-command flakes
    '';

    settings = {
      download-buffer-size = 524288000;
      auto-optimise-store = true;
    };

    gc = {
      automatic = true;
      # dates = "daily";
      dates = "weekly";
      options = "--delete-older-than 14d";
    };
  };
  
  sops = {
    defaultSopsFile = ./secrets/secrets.yaml;
    defaultSopsFormat = "yaml";

    #If this execution is running for the first time this file has to be created manually
    age.keyFile ="/home/naguiar/.config/sops/age/keys.txt";

    secrets = {
      "k3s/tokenFile" = { };
    };
  };

  # Use the systemd-boot EFI boot loader.
  boot.loader.systemd-boot.enable = true;
  # Limit boot entries so /boot doesn't fill up (homelab-0 has a 1GB ESP; homelab-1/2 have 128MB ESPs)
  boot.loader.systemd-boot.configurationLimit = if meta.hostname == "homelab-0" then 2 else 1;
  boot.loader.efi.canTouchEfiVariables = true;

  boot.kernelModules = [ 
    "br_netfilter" 
    "ip_conntrack" 
    "ip_vs" 
    "ip_vs_rr" 
    "ip_vs_wrr" 
    "ip_vs_sh" 
    "overlay" 
  ];

  boot.kernel.sysctl."fs.inotify.max_user_watches" = 524288;
  boot.kernel.sysctl."fs.file-max" = 2097152;
  boot.kernel.sysctl."net.bridge.bridge-nf-call-iptables" = 1;
  boot.kernel.sysctl."net.bridge.bridge-nf-call-ip6tables" = 1;
  boot.kernel.sysctl."net.ipv4.ip_forward" = 1;
  # Prevent stateful firewall conntrack from expiring Matter/Thread UDP
  # subscriptions (kernel defaults 30s/120s cause periodic liveness timeouts).
  boot.kernel.sysctl."net.netfilter.nf_conntrack_udp_timeout" = 300;
  boot.kernel.sysctl."net.netfilter.nf_conntrack_udp_timeout_stream" = 1800;

  networking.hostName = meta.hostname; # Define your hostname.
  # Static cluster node entries so k3s server joins (--server https://homelab-0/1:6443)
  # never depend on LAN or in-cluster DNS.
  networking.hosts = {
    "192.168.1.100" = [ "homelab-0" "homelab-0.home" ];
    "192.168.1.101" = [ "homelab-1" "homelab-1.home" ];
    "192.168.1.102" = [ "homelab-2" "homelab-2.home" ];
  };
  # Avoid circular DNS dependency (nodes & CoreDNS -> in-cluster Pi-hole -> cluster)
  # by pinning static public upstream resolvers instead of DHCP-provided Pi-hole.
  networking.nameservers = [ "1.1.1.1" "9.9.9.9" ];
  # Pick only one of the below networking options.
  # networking.wireless.enable = true;  # Enables wireless support via wpa_supplicant.
  networking.networkmanager = {
    enable = true;  # Easiest to use and most distros use this by default.
    dns = "none";
  };
  # Ensure openresolv immediately drops any pre-existing NetworkManager interface
  # entry on nixos-rebuild switch without requiring a reboot.
  networking.resolvconf.extraConfig = ''
    deny_interfaces="NetworkManager"
  '';

  # Set your time zone.
  time.timeZone = "Europe/Amsterdam";

  # Configure network proxy if necessary
  # networking.proxy.default = "http://user:password@proxy:port/";
  # networking.proxy.noProxy = "127.0.0.1,localhost,internal.domain";

  # Select internationalisation properties.
  i18n.defaultLocale = "en_US.UTF-8";
  console = {
    font = "Lat2-Terminus16";
    keyMap = "us";
    #useXkbConfig = true; # use xkb.options in tty.
  };

  # Fixes for longhorn, static pods, and etcd Btrfs NOCOW
  systemd.tmpfiles.rules = [
    "L+ /usr/local/bin - - - - /run/current-system/sw/bin/"
    "d /var/lib/rancher/k3s/agent/pod-manifests 0755 root root -"
    "C+ /var/lib/rancher/k3s/agent/pod-manifests/kube-vip.yaml 0644 root root - ${kubeVipManifest}"
    # Disable Btrfs CoW (+C) for etcd data directory to reduce write amplification
    # and commit/fsync latency on DRAM-less QLC NVMe SSDs.
    # Non-recursive 'h' (same pattern as systemd's journal-nocow.conf) avoids EINVAL
    # on existing non-empty files and avoids pre-creating member/ on fresh nodes.
    "d /var/lib/rancher/k3s/server/db/etcd 0700 root root -"
    "h /var/lib/rancher/k3s/server/db/etcd - - - - +C"
    "h /var/lib/rancher/k3s/server/db/etcd/member - - - - +C"
    "h /var/lib/rancher/k3s/server/db/etcd/member/snap - - - - +C"
    "h /var/lib/rancher/k3s/server/db/etcd/member/wal - - - - +C"
  ];

  # Ensure kube-vip static pod is updated on every nixos-rebuild switch
  system.activationScripts.kubeVipStaticPod = {
    deps = [ "etc" ];
    text = ''
      mkdir -p /var/lib/rancher/k3s/agent/pod-manifests
      cp -f ${kubeVipManifest} /var/lib/rancher/k3s/agent/pod-manifests/kube-vip.yaml
    '';
  };
  virtualisation.docker.logDriver = "json-file";

  # Enable the X11 windowing system.
  # services.xserver.enable = true;

  # Configure keymap in X11
  # services.xserver.xkb.layout = "us";
  # services.xserver.xkb.options = "eurosign:e,caps:escape";
  services.k3s = {
    enable = true;
    role = "server";
    tokenFile = config.sops.secrets."k3s/tokenFile".path;
    extraFlags = toString ([
	    "--write-kubeconfig-mode \"0600\""
	    "--disable servicelb"
	    "--disable traefik"
	    "--disable local-storage"
	    "--tls-san 192.168.1.121"
	    "--tls-san k8s-api.local.naguiar.dev"
	    "--kubelet-arg=kube-reserved=cpu=200m,memory=500Mi"
	    "--kubelet-arg=system-reserved=cpu=200m,memory=500Mi"
	    "--kubelet-arg=eviction-hard=memory.available<200Mi,nodefs.available<10%"
	    "--etcd-expose-metrics=true"
	    "--kube-controller-manager-arg=bind-address=0.0.0.0"
	    "--kube-scheduler-arg=bind-address=0.0.0.0"
	    "--kube-proxy-arg=metrics-bind-address=0.0.0.0"
    ] ++ (if meta.hostname == "homelab-0" then [
        "--server https://homelab-1:6443" 
    ] else [
	      "--server https://homelab-0:6443"
    ]));
    # Used when initializing the cluster only, then use the if above
    # clusterInit = (meta.hostname == "homelab-0");
  };

  systemd.services.k3s.serviceConfig.Delegate = "yes";

  services.openiscsi = {
    enable = true;
    name = "iqn.2016-04.com.open-iscsi:${meta.hostname}";
  };

  # Btrfs filesystems (/ and /data) already mount with discard=async by default on modern kernels.
  # Weekly synchronous fstrim saturates the DRAM-less QLC NVMe (Crucial P3 Plus) for 30-80 min,
  # causing etcd fdatasync/commit spikes, k3s leader-election loss, and Longhorn rebuild storms.
  services.fstrim.enable = false;

  # Reclaim empty and lightly-used Btrfs data chunks monthly so unallocated space remains available
  # for DUP metadata chunks without triggering full-disk QLC NVMe rewrites.
  systemd.services.btrfs-balance-light = {
    description = "Light capped Btrfs data chunk balance (reclaim unallocated space)";
    serviceConfig = {
      Type = "oneshot";
      Nice = 19;
      IOSchedulingClass = "idle";
      CPUSchedulingPolicy = "idle";
    };
    path = [ pkgs.btrfs-progs pkgs.util-linux ];
    script = ''
      for mp in / /data; do
        if mountpoint -q "$mp"; then
          btrfs balance start -dusage=0 "$mp" || true
          btrfs balance start -dusage=25 -dlimit=15 "$mp"
        fi
      done
    '';
  };

  systemd.timers.btrfs-balance-light = {
    description = "Monthly staggered light Btrfs balance";
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar =
        if meta.hostname == "homelab-0" then "*-*-15 11:00:00"
        else if meta.hostname == "homelab-1" then "*-*-16 11:00:00"
        else "*-*-17 11:00:00";
      Persistent = true;
    };
  };

  # Enable CUPS to print documents.
  # services.printing.enable = true;

  # Enable sound.
  # sound.enable = true;
  # hardware.pulseaudio.enable = true;

  # Enable touchpad support (enabled default in most desktopManager).
  # services.xserver.libinput.enable = true;

  # Define a user account. Don't forget to set a password with ‘passwd’.
  users.users.naguiar = {
    isNormalUser = true;
    extraGroups = [ "wheel" ]; # Enable ‘sudo’ for the user.
    packages = with pkgs; [
      tree
    ];
    # Created using mkpasswd
    hashedPassword = "$y$j9T$IFtoovbNSijwmdPlKKTOi.$0GAmL7I.KoZcZcB8HuGfR4I09nXz6AVLM9ZjOSHLNVA";
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILqGauw0wf8t7ThqgqDi7sJTBOPcm0egwuMPJV230j82 work"
      "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQC4mwQ+Bh0GitBnPeEY44A5eZr4hRKqrvmfenEsW05h12Xtbl5SL5ucWr3ZP04yN1f2NjmLjUow4SK+LaKfL3JTMkiEFyQ14pkGgc5UNXDZ7PDaAWZ6RUo4SfY+veFn9rWs3kV1cSv5W9izbOB9qyYXeDARcbf+0AzdD1/WWNx7GcfiBJ6QDWccOb+YP2YrdPRffFoRtBeS2gIjVn2KP++H7wgsUvaCVwk024f/cZEyDjntlLnfI3WVmsrp7TdQLuP2Sk2cEYTJkKzC4CpAjEf2RNgJL4Zk1I//tikHKrpXOXo7EQAU9/mck2iOks2Npx4jwHKJC96kmGxZOW+nxFxVGEabnHArxHsWhN3xsd802YD93VX2fqTnJ3TpAOPyRyMP7T5rmJ44S/kKMogQisUjgF1aca4+WhiiGm5Rek31Qst7G6HEOcQzgkz47HhyUKCZBJsacCxMmcs0wjLwf/lPJ0CEUhSFO2VKhQ5Nzkfk/70/1fgi97ircIjaGI+Vdl3NplTkeMM7BXgM4yB0ShHs9vBZa7/TwN22gJi2IQUHk4Rb+Y2SJsl6tXTmS9azsGDVme+ECSZGANka4Xs3/C5ANA5N+eW3ijfnRZbKCaDoFZc0dzDGlFWN8IKDcCLUxq6qCXvI5ji3mjPD2eHdB2Z0V0vQpBTX27bSuS1jcKVX9Q== home"
    ];
  };

  security.pam.loginLimits = [
    { domain = "*"; type = "soft"; item = "nofile"; value = "65536"; }
    { domain = "*"; type = "hard"; item = "nofile"; value = "65536"; }
  ];

  systemd.settings.Manager = {
    DefaultLimitNOFILE = "65536:524288";
  };

  # List packages installed in system profile. To search, run:
  # $ nix search wget
  environment.systemPackages = with pkgs; [
     neovim
     k3s
     cifs-utils
     nfs-utils
     git
     sops
     age
     intel-gpu-tools
     e2fsprogs
  ];

  environment.etc = {
      "cni" = {
        source = "/var/lib/rancher/k3s/agent/etc/cni";
      };
    };

  environment.shellAliases = {
    k = "kubectl";
    vim = "nvim";
  };

  # Install terminfo definitions for modern terminal emulators (Ghostty, Kitty,
  # Alacritty, WezTerm, Foot, tmux, etc.) system-wide for SSH sessions.
  environment.enableAllTerminfo = true;


  # Some programs need SUID wrappers, can be configured further or are
  # started in user sessions.
  # programs.mtr.enable = true;
  # programs.gnupg.agent = {
  #   enable = true;
  #   enableSSHSupport = true;
  # };

  # List services that you want to enable:

  # Enable and harden the OpenSSH daemon (key-only auth, no root login).
  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
    };
  };

  # Host firewall enabled across all cluster nodes (canary validated on homelab-0).
  networking.firewall = {
    enable = true;
    # Keep loose RPF so MetalLB L2 and Flannel asymmetric traffic is not dropped.
    checkReversePath = "loose";
    logReversePathDrops = true;
    # Trust CNI pod bridge and Flannel VXLAN overlay interfaces.
    trustedInterfaces = [ "cni0" "flannel.1" ];
    # LAN-accessible host ports (SSH 22/tcp is auto-opened by services.openssh).
    allowedTCPPorts = [
      6443 # k3s API server / kube-vip VIP
    ];
    allowedUDPPorts = [
      5353 # mDNS (Matter/Thread discovery)
      5540 # Matter operational protocol
    ];
    # Trust inter-node traffic strictly between the 3 cluster nodes (covers etcd
    # 2379-2381, Flannel VXLAN 8472/udp, MetalLB speaker 7946+9120, kubelet/k3s
    # metrics 10249/10250/10257/10259, node-exporter 9100, kube-vip 2112,
    # Matter WS 5580, and NetAlertX 20211 without exposing them to the rest of the LAN).
    # Note: extraCommands runs right before `nixos-fw-log-refuse` in NixOS's iptables
    # firewall, and `nixos-fw` is automatically flushed on reload/stop.
    extraCommands = ''
      for node_ip in 192.168.1.100 192.168.1.101 192.168.1.102; do
        iptables -A nixos-fw -s "$node_ip/32" -j nixos-fw-accept
      done
      # Allow Matter/Thread UDP device reports from local LAN/ULA/link-local subnets
      # (python-matter-server binds ephemeral UDP ports while devices originate on 5540).
      iptables -A nixos-fw -s 192.168.1.0/24 -p udp --sport 5540 -j nixos-fw-accept
      ip6tables -A nixos-fw -s fd00::/8 -p udp --sport 5540 -j nixos-fw-accept
      ip6tables -A nixos-fw -s fe80::/10 -p udp --sport 5540 -j nixos-fw-accept
      # Skip conntrack for stateless IGMP (proto 2): rapid multicast joins/leaves across
      # interfaces/CPUs collide in nf_conntrack_confirm() (insert_failed/drop) because
      # generic L4 tracking has no ports and IGMP never receives symmetric replies.
      iptables -w -t raw -C OUTPUT -p igmp -j CT --notrack 2>/dev/null || iptables -w -t raw -A OUTPUT -p igmp -j CT --notrack
      iptables -w -t raw -C PREROUTING -p igmp -j CT --notrack 2>/dev/null || iptables -w -t raw -A PREROUTING -p igmp -j CT --notrack
    '';
    extraStopCommands = ''
      iptables -w -t raw -D OUTPUT -p igmp -j CT --notrack 2>/dev/null || true
      iptables -w -t raw -D PREROUTING -p igmp -j CT --notrack 2>/dev/null || true
    '';
  };
  hardware.bluetooth.enable = true;
  

  # Copy the NixOS configuration file and link it from the resulting system
  # (/run/current-system/configuration.nix). This is useful in case you
  # accidentally delete configuration.nix.
  # system.copySystemConfiguration = true;

  # This option defines the first version of NixOS you have installed on this particular machine,
  # and is used to maintain compatibility with application data (e.g. databases) created on older NixOS versions.
  #
  # Most users should NEVER change this value after the initial install, for any reason,
  # even if you've upgraded your system to a new NixOS release.
  #
  # This value does NOT affect the Nixpkgs version your packages and OS are pulled from,
  # so changing it will NOT upgrade your system.
  #
  # This value being lower than the current NixOS release does NOT mean your system is
  # out of date, out of support, or vulnerable.
  #
  # Do NOT change this value unless you have manually inspected all the changes it would make to your configuration,
  # and migrated your data accordingly.
  #
  # For more information, see `man configuration.nix` or https://nixos.org/manual/nixos/stable/options#opt-system.stateVersion .
  system.stateVersion = "24.05"; # Did you read the comment?

}
