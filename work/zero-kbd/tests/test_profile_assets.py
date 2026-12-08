import configparser
import json
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class ProfileAssetsTests(TestCase):
    def setUp(self):
        path = ROOT / "src" / "zero-kvm-gadget"
        self.assertTrue(path.exists(), "zero-kvm-gadget 尚未实现")
        self.text = path.read_text(encoding="utf-8")

    def test_start_default_is_safe_and_profiles_are_fixed(self):
        self.assertIn('PROFILE="${1:-safe}"', self.text)
        self.assertIn(
            "safe|boot_windows|boot_ubuntu|runtime|net_driver|net_windows|net_linux",
            self.text,
        )
        self.assertIn("stop)", self.text)

    def test_profiles_have_fixed_function_matrix(self):
        for row in (
            'safe) HIDS="keyboard"',
            'boot_windows|boot_ubuntu) HIDS="keyboard"',
            'runtime) HIDS="keyboard relative absolute"',
            'net_driver|net_windows|net_linux) HIDS="keyboard relative"',
        ):
            self.assertIn(row, self.text)

    def test_mass_storage_uses_safe_media_mode_and_cdrom_size_bounds(self):
        self.assertIn("functions/mass_storage.usb0/lun.0/ro", self.text)
        self.assertIn("functions/mass_storage.usb0/lun.0/cdrom", self.text)
        self.assertIn("functions/mass_storage.usb0/lun.0/removable", self.text)
        self.assertIn("/usr/local/lib/zero-kbd/media_policy.py", self.text)
        self.assertIn(
            "printf '%s' \"$CDROM\" > "
            '"$GADGET/functions/mass_storage.usb0/lun.0/cdrom"',
            self.text,
        )

    def test_windows_media_mode_comes_only_from_managed_config(self):
        self.assertIn('.get("windows_media_type", "cdrom")', self.text)
        self.assertIn('"$PROFILE" "$IMAGE" "$WINDOWS_MEDIA_TYPE"', self.text)
        self.assertIn("WINDOWS_MEDIA_TYPE=$(configured_windows_media_type)", self.text)

    def test_udc_is_unbound_before_cleanup(self):
        unbind = self.text.index('> "$GADGET/UDC"')
        remove = self.text.index('remove_function_link "hid.usb2"')
        self.assertLess(unbind, remove)
        self.assertIn("failed to unbind UDC", self.text)

    def test_request_cannot_supply_iso_path(self):
        self.assertNotIn("$2", self.text)
        self.assertIn("/etc/zero-kvm/config.json", self.text)
        self.assertIn('["images"][sys.argv[1]]', self.text)

    def test_storage_source_is_fixed_by_profile(self):
        config = json.loads((ROOT / "config/zero-kvm.json.example").read_text())
        self.assertEqual(set(config["images"]), {"boot_windows", "boot_ubuntu", "net_driver"})

    def test_network_profiles_are_rndis_or_ecm_with_fixed_mac_source(self):
        self.assertIn("functions/rndis.usb0", self.text)
        self.assertIn("functions/ecm.usb0", self.text)
        self.assertIn("/etc/machine-id", self.text)
        self.assertIn("sha256sum", self.text)

    def test_rndis_uses_fresh_device_revision_for_windows_os_descriptors(self):
        self.assertIn(
            'net_windows) PID=0x0109; REV=0x0205; PRODUCT="Zero KVM Windows Net"',
            self.text,
        )
        self.assertIn('printf \'%s\' "$REV" > "$GADGET/bcdDevice"', self.text)

    def test_hid_only_profiles_use_interface_level_usb_class(self):
        self.assertIn(
            'net_windows|net_linux) DEVICE_CLASS=0xEF; DEVICE_SUBCLASS=0x02; DEVICE_PROTOCOL=0x01',
            self.text,
        )
        self.assertIn(
            '*) DEVICE_CLASS=0x00; DEVICE_SUBCLASS=0x00; DEVICE_PROTOCOL=0x00',
            self.text,
        )
        self.assertIn('printf \'%s\' "$DEVICE_CLASS" > "$GADGET/bDeviceClass"', self.text)
        self.assertIn('printf \'%s\' "$DEVICE_SUBCLASS" > "$GADGET/bDeviceSubClass"', self.text)
        self.assertIn('printf \'%s\' "$DEVICE_PROTOCOL" > "$GADGET/bDeviceProtocol"', self.text)

    def test_network_function_is_linked_before_hid_interfaces(self):
        build = self.text[
            self.text.index("build_profile() {") : self.text.index("fallback_on_failure()")
        ]
        self.assertLess(build.index("create_network"), build.index("create_hid_functions"))

    def test_failure_path_attempts_safe_profile(self):
        self.assertIn('if [ "$PROFILE" != safe ]', self.text)
        self.assertIn('"$0" safe', self.text)

    def test_only_one_udc_is_accepted(self):
        self.assertIn("UDC_COUNT", self.text)
        self.assertIn("exactly one USB Device Controller", self.text)

    def test_cleanup_rejects_unknown_non_symlink_entries(self):
        self.assertIn("unexpected non-symlink function entry", self.text)
        for name in ("mass_storage.usb0", "rndis.usb0", "ecm.usb0", "hid.usb2", "hid.usb1", "hid.usb0"):
            self.assertIn(f'remove_function_link "{name}"', self.text)

    def test_profile_service_uses_group_restricted_local_socket(self):
        text = (ROOT / "src" / "profile_service.py").read_text(encoding="utf-8")
        self.assertIn("socket.AF_UNIX", text)
        self.assertIn("os.chmod(socket_path, 0o660)", text)
        self.assertIn("grp.getgrnam(socket_group)", text)
        self.assertIn("connection.settimeout(REQUEST_TIMEOUT_SECONDS)", text)
        self.assertIn("stat.S_ISSOCK", text)
        self.assertLess(text.index("grp.getgrnam(socket_group)"), text.index("server.bind(socket_path)"))

    def test_profile_manager_unit_defaults_to_safe(self):
        text = (ROOT / "systemd" / "zero-kvm-gadget.service").read_text(encoding="utf-8")
        self.assertIn("RuntimeDirectory=zero-kvm", text)
        self.assertIn("RuntimeDirectoryMode=0750", text)
        self.assertIn("Group=zero-kvm-admin", text)
        self.assertIn("ExecStartPre=/usr/local/sbin/zero-kvm-gadget safe", text)
        self.assertIn("ExecStart=/usr/bin/python3 /usr/local/lib/zero-kbd/profile_service.py", text)
        self.assertIn("ExecStopPost=/usr/local/sbin/zero-kvm-service-stop ${SERVICE_RESULT}", text)
        self.assertIn(
            "Before=zero-kbd.service zero-mouse.service zero-kvm-panel.service zero-kvm-executor.service",
            text,
        )

    def test_mouse_service_is_profile_managed_only(self):
        text = (ROOT / "systemd" / "zero-mouse.service").read_text(encoding="utf-8")
        self.assertNotIn("[Install]", text)

    def test_profile_manager_yields_disk_io_to_capture(self):
        unit = configparser.ConfigParser(interpolation=None, strict=False)
        unit.read(ROOT / "systemd" / "zero-kvm-gadget.service", encoding="utf-8")
        self.assertEqual(unit.get("Service", "IOSchedulingClass", fallback=None), "idle")

    def test_executor_does_not_require_optional_mouse_service(self):
        text = (ROOT / "systemd" / "zero-kvm-executor.service").read_text(encoding="utf-8")
        self.assertIn(
            "After=zero-kvm-gadget.service zero-kbd.service time-sync.target",
            text,
        )
        self.assertIn("Requires=zero-kvm-gadget.service zero-kbd.service", text)
        self.assertNotIn("Requires=zero-kvm-gadget.service zero-kbd.service zero-mouse.service", text)

    def test_installer_disables_standalone_mouse_service(self):
        text = (ROOT / "install-secure-control.sh").read_text(encoding="utf-8")
        self.assertIn("systemctl disable zero-mouse.service", text)

    def test_new_profile_manager_stops_legacy_gadget_unit(self):
        text = (ROOT / "systemd" / "zero-kvm-gadget.service").read_text(encoding="utf-8")
        self.assertIn("Conflicts=zero-kbd-gadget.service", text)
        self.assertIn("After=zero-kbd-gadget.service", text)

    def test_panel_depends_on_profile_manager(self):
        text = (ROOT / "systemd" / "zero-kvm-panel.service").read_text(encoding="utf-8")
        self.assertIn("Requires=zero-kvm-gadget.service", text)
        self.assertIn("After=zero-kvm-gadget.service", text)

    def test_network_blocks_private_lan_destinations(self):
        text = (ROOT / "config" / "zero-kvm.nft").read_text(encoding="utf-8")
        self.assertIn("10.0.0.0/8", text)
        self.assertIn("172.16.0.0/12", text)
        self.assertIn("192.168.0.0/16", text)
        self.assertIn('iifname "usb0" drop', text)
        self.assertIn("masquerade", text)
        self.assertIn('iifname "usb0" ip saddr 10.55.0.0/24 oifname "wlan0" masquerade', text)

    def test_dhcp_binds_only_usb_interface(self):
        text = (ROOT / "config" / "zero-kvm-dnsmasq.conf").read_text(encoding="utf-8")
        self.assertIn("interface=usb0", text)
        self.assertIn("bind-interfaces", text)
        self.assertIn("listen-address=10.55.0.1", text)
        self.assertIn("dhcp-range=10.55.0.10,10.55.0.50,255.255.255.0,12h", text)

    def test_network_process_is_fixed_and_disables_usb_ipv6(self):
        text = (ROOT / "src" / "zero-kvm-network").read_text(encoding="utf-8")
        self.assertIn('case "${1:-}"', text)
        self.assertNotIn("--pid-file", text)
        self.assertIn("net.ipv6.conf.usb0.disable_ipv6=1", text)
        self.assertIn("/usr/sbin/nft -f /etc/zero-kvm/zero-kvm.nft", text)
        self.assertIn("ip_forward.previous", text)
        self.assertIn("disable_ipv6.previous", text)
        self.assertLess(text.index("ip link set usb0 down"), text.index("nft delete table"))

    def test_network_service_is_not_enabled_standalone(self):
        text = (ROOT / "systemd" / "zero-kvm-network.service").read_text(encoding="utf-8")
        self.assertIn("After=network-online.target zero-kvm-gadget.service", text)
        self.assertIn("PartOf=zero-kvm-gadget.service", text)
        self.assertIn("OnFailure=zero-kvm-safe.service", text)
        self.assertIn("ExecStartPre=/usr/local/sbin/zero-kvm-network up", text)
        self.assertIn("ExecStart=/usr/sbin/dnsmasq --keep-in-foreground", text)
        self.assertIn("ExecStartPost=/usr/local/sbin/zero-kvm-network check", text)
        self.assertIn("ExecStopPost=/usr/local/sbin/zero-kvm-network down", text)
        self.assertIn("Type=exec", text)
        self.assertNotIn("Restart=on-failure", text)
        self.assertNotIn("[Install]", text)

    def test_runtime_network_failure_requests_safe(self):
        text = (ROOT / "systemd" / "zero-kvm-safe.service").read_text(encoding="utf-8")
        self.assertIn("Type=oneshot", text)
        self.assertIn("ExecStart=/usr/local/bin/profilectl safe", text)
        self.assertIn("TimeoutStartSec=75", text)
        self.assertNotIn("[Install]", text)

    def test_example_config_contains_only_effective_fields(self):
        text = (ROOT / "config" / "zero-kvm.json.example").read_text(encoding="utf-8")
        self.assertNotIn("usb_address", text)
        self.assertNotIn("dhcp_start", text)
        self.assertNotIn("wifi_interface", text)

    def test_background_verifier_hashes_one_open_file_descriptor(self):
        text = (ROOT / "src" / "profile_service.py").read_text(encoding="utf-8")
        self.assertIn("os.fstat(stream.fileno())", text)

    def test_service_stop_helper_distinguishes_failure_from_clean_stop(self):
        text = (ROOT / "src" / "zero-kvm-service-stop").read_text(encoding="utf-8")
        self.assertIn("success)", text)
        self.assertIn("zero-kvm-gadget stop", text)
        self.assertIn("zero-kvm-gadget safe", text)
