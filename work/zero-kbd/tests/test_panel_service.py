import json
import inspect
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from panel_model import PanelModel
from panel_service import (
    ButtonTracker,
    LGPIOAdapter,
    PanelApp,
    ProfileCommandRunner,
    StatusErrorReporter,
    _font,
    close_resources,
    configure_spi,
    cpu_percent,
    emergency_stop,
    load_external_status,
    load_peer_status,
    parse_dnsmasq_leases,
    parse_cpu_stat,
    parse_meminfo,
    render,
    safe_external_status,
    signal_executor_cancel,
    status_lines,
)


class PanelServiceTests(TestCase):
    def test_display_close_failure_does_not_skip_spi_or_gpio_cleanup(self):
        calls = []

        class FailingDisplay:
            def close(self):
                calls.append("display")
                raise OSError("display disconnected")

        class Resource:
            def __init__(self, name):
                self.name = name

            def close(self):
                calls.append(self.name)

        with self.assertLogs(level="ERROR"):
            close_resources(FailingDisplay(), Resource("spi"), Resource("gpio"))

        self.assertEqual(calls, ["display", "spi", "gpio"])

    def test_status_lines_keep_required_fields_on_one_page(self):
        lines = status_lines(
            {
                "ip": "192.168.1.134",
                "cpu": 18.2,
                "memory": 42.4,
                "disk": 62.1,
                "temperature": 46.0,
            },
            {
                "usb_profile": "WINDOWS-ISO",
                "peer_status": {"pi3": True, "hermes": False, "internet": True},
            },
        )
        self.assertEqual(len(lines), 6)
        self.assertIn("192.168.1.134", lines[1])
        self.assertIn("CPU", lines[2])
        self.assertIn("MEM", lines[2])
        self.assertIn("DSK", lines[3])
        self.assertIn("TMP", lines[3])
        self.assertIn("WINDOWS-ISO", lines[4])
        self.assertIn("P3+", lines[5])
        self.assertIn("H-", lines[5])
        self.assertIn("NET+", lines[5])

    def test_status_lines_show_usb_target_and_cumulative_flow(self):
        lines = status_lines(
            {
                "ip": "192.168.1.134",
                "cpu": 1.0,
                "memory": 2.0,
                "disk": 3.0,
                "temperature": 4.0,
                "usb_target": "10.55.0.48",
                "usb_rx_bytes": 1536,
                "usb_tx_bytes": 2048,
            },
            {"usb_profile": "OS LINK"},
        )
        self.assertIn("10.55.0.48", lines[4])
        self.assertIn("R1K", lines[4])
        self.assertIn("T2K", lines[4])

    def test_render_is_128_by_64_monochrome_for_every_page(self):
        local = {
            "ip": "192.0.2.1",
            "cpu": 1.0,
            "memory": 2.0,
            "disk": 3.0,
            "temperature": 4.0,
        }
        external = {"usb_profile": "SAFE"}
        for model in (
            PanelModel(page="status"),
            PanelModel(page="menu", index=8),
            PanelModel(page="confirm", pending_action="boot-windows"),
        ):
            image = render(model, local, external, 0.0)
            self.assertEqual(image.size, (128, 64))
            self.assertEqual(image.mode, "1")

    def test_configure_spi_uses_proven_oled_settings(self):
        class FakeSPI:
            def __init__(self):
                self.opened = None
                self.max_speed_hz = None
                self.mode = None

            def open(self, bus, device):
                self.opened = (bus, device)

        spi = FakeSPI()
        configure_spi(spi)
        self.assertEqual((spi.opened, spi.max_speed_hz, spi.mode), ((0, 0), 1_000_000, 3))

    def test_status_change_redraws_before_five_seconds(self):
        class FakeDisplay:
            def __init__(self):
                self.frames = 0

            def initialize(self):
                pass

            def display(self, _image):
                self.frames += 1

        class FakeGPIO:
            def setup_input(self, _pin):
                pass

            def read(self, _pin):
                return 1

        class ChangingReader:
            def __init__(self):
                self.values = iter((1.0, 2.0, 2.0))

            def read(self):
                return {
                    "ip": "192.0.2.1",
                    "cpu": next(self.values),
                    "temperature": 4.0,
                    "memory": 2.0,
                    "disk": 3.0,
                }

        display = FakeDisplay()
        app = PanelApp(display, FakeGPIO())
        app.reader = ChangingReader()
        iterations = 0

        def stop_after_three(_seconds):
            nonlocal iterations
            iterations += 1
            if iterations == 3:
                app.running = False

        with (
            patch("panel_service.time.monotonic", side_effect=(0.0, 1.0, 2.0)),
            patch("panel_service.time.sleep", side_effect=stop_after_three),
        ):
            app.run()

        self.assertEqual(display.frames, 2)

    def test_profile_commands_are_fixed_and_non_blocking(self):
        calls = []

        class FakeProcess:
            def poll(self):
                return None

        def fake_popen(argv, **kwargs):
            calls.append((argv, kwargs))
            return FakeProcess()

        runner = ProfileCommandRunner(popen=fake_popen)
        self.assertEqual(
            runner.COMMANDS,
            {
                "safe",
                "boot-windows",
                "boot-ubuntu",
                "runtime",
                "net-driver",
                "net-windows",
                "net-linux",
            },
        )
        self.assertTrue(runner.start("boot-windows"))
        self.assertFalse(runner.start("boot-ubuntu"))
        self.assertEqual(calls[0][0], ["/usr/local/bin/profilectl", "boot-windows"])

    def test_unknown_profile_command_is_rejected(self):
        runner = ProfileCommandRunner(popen=lambda *_args, **_kwargs: None)
        with self.assertRaisesRegex(ValueError, "未知"):
            runner.start("power")

    def test_font_is_cached_between_renders(self):
        self.assertIs(_font(18), _font(18))

    def test_panel_redraws_at_five_seconds_but_not_before(self):
        class FakeDisplay:
            def __init__(self):
                self.frames = 0

            def initialize(self):
                pass

            def display(self, _image):
                self.frames += 1

        class FakeGPIO:
            def setup_input(self, _pin):
                pass

            def read(self, _pin):
                return 1

        class FakeReader:
            def read(self):
                return {"ip": "192.0.2.1", "cpu": 0.0, "temperature": 0.0, "memory": 0.0, "disk": 0.0}

        display = FakeDisplay()
        app = PanelApp(display, FakeGPIO())
        app.reader = FakeReader()
        sleeps = 0

        def stop_after_three_iterations(_seconds):
            nonlocal sleeps
            sleeps += 1
            if sleeps == 3:
                app.running = False

        with (
            patch("panel_service.time.monotonic", side_effect=(0.0, 4.9, 5.0)),
            patch("panel_service.time.sleep", side_effect=stop_after_three_iterations),
        ):
            app.run()

        self.assertEqual(display.frames, 2)

    def test_button_release_redraws_before_five_seconds(self):
        class FakeDisplay:
            def __init__(self):
                self.frames = 0

            def initialize(self):
                pass

            def display(self, _image):
                self.frames += 1

        iteration = 0

        class FakeGPIO:
            def setup_input(self, _pin):
                pass

            def read(self, pin):
                return 0 if iteration == 1 and pin == 21 else 1

        class FakeReader:
            def read(self):
                return {"ip": "192.0.2.1", "cpu": 0.0, "temperature": 0.0, "memory": 0.0, "disk": 0.0}

        display = FakeDisplay()
        app = PanelApp(display, FakeGPIO())
        app.reader = FakeReader()

        def advance_iteration(_seconds):
            nonlocal iteration
            iteration += 1
            if iteration == 3:
                app.running = False

        with (
            patch("panel_service.time.monotonic", side_effect=(0.0, 1.0, 2.0)),
            patch("panel_service.time.sleep", side_effect=advance_iteration),
        ):
            app.run()

        self.assertEqual(display.frames, 2)

    def test_lgpio_adapter_uses_documented_argument_order(self):
        class FakeLGPIO:
            SET_PULL_UP = 32

            def __init__(self):
                self.calls = []

            def gpiochip_open(self, chip):
                self.calls.append(("open", chip))
                return 9

            def gpio_claim_output(self, handle, pin, level):
                self.calls.append(("output", handle, pin, level))

            def gpio_claim_input(self, handle, pin, flags):
                self.calls.append(("input", handle, pin, flags))

        module = FakeLGPIO()
        gpio = LGPIOAdapter(module)
        gpio.setup_output(25, 1)
        gpio.setup_input(21)
        self.assertEqual(module.calls, [("open", 0), ("output", 9, 25, 1), ("input", 9, 21, 32)])

    def test_cpu_percent_uses_interval_delta(self):
        previous = parse_cpu_stat("cpu  100 0 50 850 0 0 0 0 0 0")
        current = parse_cpu_stat("cpu  130 0 70 900 0 0 0 0 0 0")
        self.assertEqual(cpu_percent(previous, current), 50.0)

    def test_meminfo_uses_mem_available(self):
        text = "MemTotal:       1000 kB\nMemAvailable:    250 kB\n"
        self.assertEqual(parse_meminfo(text), 75.0)

    def test_missing_external_status_defaults_to_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            status = load_external_status(Path(directory) / "missing.json")
        self.assertEqual(status, {"usb_profile": "SAFE"})

    def test_external_status_must_be_an_object(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "status.json"
            path.write_text(json.dumps(["bad"]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "JSON 对象"):
                load_external_status(path)

    def test_invalid_external_status_does_not_reuse_stale_value(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "status.json"
            path.write_text("{broken", encoding="utf-8")
            status = safe_external_status(path)
        self.assertEqual(status["usb_profile"], "--")
        self.assertEqual(status["status_error"], "INVALID")

    def test_peer_status_is_offline_after_fifteen_seconds(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "peer-status.json"
            path.write_text(
                json.dumps(
                    {
                        "pi3": True,
                        "hermes": True,
                        "internet": True,
                        "timestamp": 1100,
                    }
                ),
                encoding="utf-8",
            )

            self.assertEqual(
                load_peer_status(path, now=lambda: 1115),
                {"pi3": True, "hermes": True, "internet": True},
            )
            self.assertEqual(
                load_peer_status(path, now=lambda: 1116),
                {"pi3": False, "hermes": False, "internet": False},
            )

    def test_dnsmasq_lease_parser_returns_target_usb_address(self):
        leases = "\n".join(
            (
                "123 00:11:22:33:44:55 10.55.0.48 desktop *",
                "124 00:11:22:33:44:66 not-an-ip bad *",
            )
        )
        self.assertEqual(
            parse_dnsmasq_leases(leases, now=lambda: 100), "10.55.0.48"
        )

    def test_dnsmasq_lease_parser_ignores_expired_address(self):
        leases = "\n".join(
            (
                "99 00:11:22:33:44:55 10.55.0.48 old *",
                "120 00:11:22:33:44:66 10.55.0.49 current *",
            )
        )
        self.assertEqual(
            parse_dnsmasq_leases(leases, now=lambda: 100), "10.55.0.49"
        )

    def test_panel_long_key2_executes_only_the_locally_confirmed_profile(self):
        runner = Mock()
        runner.start.return_value = True
        app = PanelApp(Mock(), Mock(), profile_runner=runner)
        app.model = PanelModel(page="confirm", pending_action="net-windows")

        app._handle("key2", 1600)

        runner.start.assert_called_once_with("net-windows")

    def test_panel_service_has_no_remote_plan_approval_path(self):
        source = inspect.getsource(__import__("panel_service"))
        self.assertNotIn("pending_plan", source)
        self.assertNotIn("write_local_approval", source)
        self.assertNotIn("approve:", source)

    def test_long_key3_fires_while_still_held_and_only_once(self):
        tracker = ButtonTracker()
        self.assertIsNone(tracker.update("key3", True, 0))
        self.assertEqual(tracker.update("key3", True, 1600), ("key3", 1600))
        self.assertIsNone(tracker.update("key3", True, 1700))
        self.assertIsNone(tracker.update("key3", False, 1800))

    def test_short_press_fires_on_release(self):
        tracker = ButtonTracker()
        self.assertIsNone(tracker.update("press", True, 100))
        self.assertEqual(tracker.update("press", False, 220), ("press", 120))

    def test_executor_cancel_signal_uses_fixed_socket_and_request(self):
        calls = []

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                calls.append("close")

            def settimeout(self, timeout):
                calls.append(("timeout", timeout))

            def connect(self, path):
                calls.append(("connect", path))

            def sendall(self, request):
                calls.append(("send", request))

        with patch("panel_service.socket.socket", return_value=Connection()) as factory:
            signal_executor_cancel(timeout_seconds=0.25)

        socket_module = __import__("socket")
        factory.assert_called_once_with(
            getattr(socket_module, "AF_UNIX", 1), socket_module.SOCK_STREAM
        )
        self.assertEqual(
            calls,
            [
                ("timeout", 0.25),
                ("connect", "/run/zero-kvm-executor/executor.sock"),
                ("send", b'{"operation":"emergency_release"}\n'),
                "close",
            ],
        )

    def test_emergency_stop_is_fixed_local_command(self):
        calls = []
        emergency_stop(
            lambda command, check, timeout: calls.append(
                (command, check, timeout)
            ),
            timeout_seconds=3.0,
            signal_cancel=lambda: calls.append("cancel"),
        )
        self.assertEqual(
            calls,
            [
                "cancel",
                (["/usr/local/sbin/kvm-release-all"], False, 3.0),
                (["/usr/local/bin/profilectl", "safe"], False, 3.0),
            ],
        )

    def test_emergency_stop_timeout_does_not_block_panel(self):
        calls = []

        def timed_out(command, check, timeout):
            calls.append(command)
            if command == ["/usr/local/sbin/kvm-release-all"]:
                raise __import__("subprocess").TimeoutExpired(command, timeout)

        with self.assertLogs(level="ERROR"):
            emergency_stop(
                timed_out,
                timeout_seconds=0.01,
                signal_cancel=lambda: calls.append("cancel"),
            )
        self.assertEqual(calls[0], "cancel")
        self.assertEqual(calls[-1], ["/usr/local/bin/profilectl", "safe"])

    def test_emergency_stop_os_error_does_not_stop_panel(self):
        def missing(_command, check, timeout):
            raise FileNotFoundError("missing release script")

        with self.assertLogs(level="ERROR"):
            emergency_stop(missing, signal_cancel=lambda: None)

    def test_emergency_stop_cancel_failure_still_runs_local_fallback(self):
        calls = []

        def cancel_fails():
            calls.append("cancel")
            raise ConnectionRefusedError("executor unavailable")

        def run(command, check, timeout):
            calls.append(command)

        with self.assertLogs(level="ERROR"):
            emergency_stop(run, signal_cancel=cancel_fails)

        self.assertEqual(
            calls,
            [
                "cancel",
                ["/usr/local/sbin/kvm-release-all"],
                ["/usr/local/bin/profilectl", "safe"],
            ],
        )

    def test_status_error_is_logged_only_on_transition(self):
        class FakeLog:
            def __init__(self):
                self.warnings = []
                self.infos = []

            def warning(self, message, value):
                self.warnings.append((message, value))

            def info(self, message):
                self.infos.append(message)

        log = FakeLog()
        reporter = StatusErrorReporter(log)
        invalid = {"usb_profile": "--", "status_error": "INVALID"}
        reporter.report(invalid)
        reporter.report(invalid)
        reporter.report({"usb_profile": "SAFE"})
        self.assertEqual(len(log.warnings), 1)
        self.assertEqual(len(log.infos), 1)
