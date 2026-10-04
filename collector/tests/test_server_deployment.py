import importlib.util
from pathlib import Path
import shlex
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("deploy_server", ROOT / "scripts/deploy-server.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class ServerDeploymentTests(unittest.TestCase):
    def test_safe_ssh_command(self):
        cmd = deploy.ssh_command("server.example.com", "ubuntu", "2222")
        self.assertEqual(cmd[:9], ["ssh", "-t", "-o", "StrictHostKeyChecking=ask",
                                 "-p", "2222", "-l", "ubuntu", "server.example.com"])
        self.assertEqual(shlex.split(cmd[-1]), ["bash", "-lc", deploy.REMOTE_SCRIPT])
        self.assertNotIn("password", " ".join(cmd).lower())

    def test_ipv6(self):
        self.assertEqual(deploy.ssh_command("2001:db8::1", "root", 22)[8], "2001:db8::1")

    def test_invalid_inputs(self):
        for host, user, port in [
            ("-oProxyCommand=evil", "root", 22), ("host;evil", "root", 22),
            ("host", "root;evil", 22), ("host", "root", "22;evil"),
            ("host", "root", 0), ("host", "root", 65536), ("", "root", 22),
        ]:
            with self.subTest(host=host, user=user, port=port):
                with self.assertRaises(ValueError):
                    deploy.ssh_command(host, user, port)

    def test_cancel_never_connects(self):
        with patch.object(deploy.sys.stdin, "isatty", return_value=True), \
             patch.object(deploy.shutil, "which", return_value="/usr/bin/ssh"), \
             patch("builtins.input", side_effect=["server.example.com", "", "", "NO"]), \
             patch.object(deploy.subprocess, "call") as call:
            self.assertEqual(deploy.main(), 1)
        call.assert_not_called()

    def test_confirm_uses_terminal_not_password_capture(self):
        with patch.object(deploy.sys.stdin, "isatty", return_value=True), \
             patch.object(deploy.shutil, "which", return_value="/usr/bin/ssh"), \
             patch("builtins.input", side_effect=["server.example.com", "ubuntu", "22", "YES"]), \
             patch.object(deploy.subprocess, "call", return_value=0) as call:
            self.assertEqual(deploy.main(), 0)
        call.assert_called_once_with(deploy.ssh_command("server.example.com", "ubuntu", "22"))

    def test_noninteractive_rejected(self):
        with patch.object(deploy.sys.stdin, "isatty", return_value=False), \
             patch.object(deploy.subprocess, "call") as call:
            self.assertEqual(deploy.main(), 1)
        call.assert_not_called()

    def test_install_order_and_existing_service_guard(self):
        script = (ROOT / "scripts/install-server.sh").read_text()
        self.assertLess(script.index("systemctl cat"), script.index("apt-get update"))
        self.assertLess(script.index("apt-get install"), script.index('scripts/setup-local.sh'))
        self.assertLess(script.index("scripts/setup-local.sh"), script.index("scripts/configure.py"))
        self.assertLess(script.index("scripts/check-config.sh"), script.index("systemctl enable"))
