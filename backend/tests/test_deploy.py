import io
import sys
from contextlib import redirect_stdout, redirect_stderr
from urllib.error import HTTPError, URLError
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import deploy

sys.path.insert(0, str(deploy.ROOT / "deploy"))
import check_health


class DeploymentTests(unittest.TestCase):
    def test_model_selection_and_provisioning(self):
        args = ["deploy.py", "--config", "deploy/config.example.json", "--model", "demo:3b"]
        with patch.object(sys, "argv", args):
            options = deploy.resolve_options(deploy.parse_args())
        self.assertIn('MODEL_NAME="demo:3b"', deploy.make_env_file(options))
        self.assertEqual(options["bot_name"], "Mini")
        with patch.object(sys, "argv", args), patch.object(deploy, "read_config", return_value={"name": "old-name"}):
            self.assertEqual(deploy.resolve_options(deploy.parse_args())["name"], "OpenWeight Cloud")
        with patch.object(deploy, "run_command") as run:
            deploy.provision_ec2("server", Path("key"), options)
            script = run.call_args.args[0][-1]
            self.assertIn("ollama pull demo:3b", script)
            self.assertIn("127.0.0.1:80", script)
            self.assertIn("useradd --system", script)
            self.assertLess(script.index(".venv/bin/python -m pip install --upgrade pip"),
                            script.index(".venv/bin/python -m pip install -r"))
            deploy.verify_deployment("server", Path("key"), options["model"])
            self.assertEqual(run.call_args.args[0][-1],
                             "python3 ~/chatbot-upload/deploy/check_health.py demo:3b")

    def test_private_tunnel(self):
        ec2 = MagicMock()
        with patch.object(deploy, "save_state"):
            deploy.create_security_group(ec2, "vpc", "192.0.2.1/32", {})
        rules = ec2.authorize_security_group_ingress.call_args.kwargs["IpPermissions"]
        self.assertEqual([(rule["FromPort"], rule["ToPort"]) for rule in rules], [(22, 22)])
        with patch.object(deploy, "run_command") as run, patch("builtins.print"):
            deploy.connect({"public_ip": "server", "key_path": "key"})
            self.assertIn("127.0.0.1:8787:127.0.0.1:80", run.call_args.args[0])

    def test_only_runtime_files_staged(self):
        def inspect(command, cwd=None):
            if command[0] == "scp":
                self.assertTrue((cwd / "backend/workspace.py").exists())
                self.assertEqual({p.name for p in (cwd / "deploy").iterdir()},
                                 {"chatbot-api.service", "httpd-chatbot.conf", "check_health.py"})
                self.assertFalse((cwd / "backend/.env").exists())

        with patch.object(deploy, "run_command", side_effect=inspect), patch.object(deploy.shutil, "copytree"):
            deploy.upload_app_files("server", Path("key"))

    def test_denied_ssm_lookup_explains_fallback(self):
        from botocore.exceptions import ClientError

        ssm, ec2 = MagicMock(), MagicMock()
        ssm.get_parameter.side_effect = ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "private identity"}},
            "GetParameter",
        )
        ec2.get_paginator.return_value.paginate.return_value = [
            {"Images": [{"Name": "al2023-ami", "CreationDate": "2026", "ImageId": "ami-test"}]}
        ]
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(deploy.find_ami(ssm, ec2), "ami-test")
        self.assertIn("AccessDeniedException", output.getvalue())
        self.assertIn("ssm:GetParameter", output.getvalue())
        self.assertIn("EC2 fallback selected ami-test", output.getvalue())
        self.assertNotIn("private identity", output.getvalue())

    def test_startup_retries_until_expected_model_ready(self):
        responses = [
            URLError("connection refused"), HTTPError("local", 503, "starting", {}, None),
            io.BytesIO(b""), io.BytesIO(b"<html>starting</html>"), io.BytesIO(b"[]"),
            io.BytesIO(b'{"ok":true,"model":"other"}'),
            io.BytesIO(b'{"ok":false,"model":"demo"}'),
            io.BytesIO(b'{"ok":true,"model":"demo"}'),
        ]
        with patch("urllib.request.urlopen", side_effect=responses) as fetch, \
                patch("time.sleep"), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(check_health.wait_for_health("demo"), 0)
        self.assertEqual(fetch.call_count, len(responses))
        self.assertIn("API ready", output.getvalue())
        self.assertNotIn("Traceback", output.getvalue())

    def test_health_timeout_is_actionable(self):
        with patch("time.monotonic", side_effect=[0, 0, 3, 5]), patch("time.sleep") as sleep, \
                patch("urllib.request.urlopen", return_value=io.BytesIO(b"")), \
                redirect_stderr(io.StringIO()) as errors, redirect_stdout(io.StringIO()):
            self.assertEqual(check_health.wait_for_health("demo", timeout=5), 1)
        sleep.assert_called_once_with(2)
        self.assertIn("Empty or invalid JSON", errors.getvalue())
        self.assertIn("journalctl", errors.getvalue())

    def test_summary_excludes_tunnel_session(self):
        options = dict(name="OpenWeight Cloud", model="demo:3b", region="ap-south-1",
                       instance_type="t3.large", ssh_cidr="192.0.2.1/32")
        services = ["preflight", "build_frontend", "save_state", "get_default_vpc",
                    "get_default_subnet", "create_key_pair", "create_security_group", "find_ami",
                    "wait_for_public_ip", "wait_for_ssh", "upload_app_files", "provision_ec2",
                    "verify_deployment", "connect"]
        mocks = {name: MagicMock() for name in services}
        mocks["launch_instance"] = MagicMock(return_value="i-test")
        state_path = MagicMock()
        state_path.exists.return_value = False
        with patch.multiple(deploy, STATE_PATH=state_path, **mocks), \
                patch("boto3.Session") as session, patch("deploy.time") as clock, \
                redirect_stdout(io.StringIO()) as output:
            session.return_value.region_name = options["region"]
            clock.monotonic.side_effect = [10, 135]
            deploy.deploy(options)
        self.assertIn("OpenWeight Cloud deployed in 2m 05s", output.getvalue())
        self.assertIn("i-test (t3.large)", output.getvalue())
        self.assertIn("demo:3b", output.getvalue())
        mocks["verify_deployment"].assert_called_once()
        mocks["connect"].assert_called_once()
