import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import deploy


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
                                 {"chatbot-api.service", "httpd-chatbot.conf"})
                self.assertFalse((cwd / "backend/.env").exists())

        with patch.object(deploy, "run_command", side_effect=inspect), patch.object(deploy.shutil, "copytree"):
            deploy.upload_app_files("server", Path("key"))
