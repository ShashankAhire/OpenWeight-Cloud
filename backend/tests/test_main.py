import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
import workspace


def call(name, **args):
    return [{"id": "sample", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}]


class MiniTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "workspace"
        data = self.root.parent / "memory"
        for module in (workspace, main):
            mock = patch.multiple(module, ROOTS=[self.root], DATA=data)
            mock.start()
            self.addCleanup(mock.stop)
        prefs = patch.object(main, "PREFS", data / "preferences.json")
        prefs.start()
        self.addCleanup(prefs.stop)
        self.client = TestClient(main.app, headers={"x-mini": "1"})
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.outputs = []
        self.requests = []

        async def generate(messages, tools):
            self.requests.append(messages)
            if self.outputs:
                yield self.outputs.pop(0)
            else:
                yield "Done."
                yield []

        generator = patch.object(main, "generate", generate)
        generator.start()
        self.addCleanup(generator.stop)

    def turn(self, **body):
        response = self.client.post("/api/chat", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        events = [json.loads(line) for line in response.text.splitlines()]
        return events[-1]["chat"]

    def test_stop_preserves_partial_reply(self):
        async def interrupted(messages, tools):
            yield "Here is the first line."
            await main.stop_chat(next(iter(main.stops)))
            await asyncio.sleep(10)

        with patch.object(main, "generate", interrupted):
            chat = self.turn(text="Write a story")
        saved = self.client.get("/api/chats/" + chat["id"]).json()
        self.assertEqual(saved["messages"][-1], dict(role="assistant",
                         content="Here is the first line.", stopped=True))
        continued = self.turn(id=chat["id"], text="Continue")
        self.assertEqual(continued["messages"][-3], saved["messages"][-1])

    def test_fake_result_does_not_execute(self):
        async def fake(messages, tools):
            yield "Tool result: create_file ghost.txt"
            yield []
        with patch.object(main, "generate", fake):
            chat = self.turn(text="Create ghost.txt")
        self.assertIn("couldn't verify", chat["messages"][-1]["content"])
        self.assertFalse((self.root / "ghost.txt").exists())

    def test_history_preserves_real_calls(self):
        self.outputs = [call("create_file", path="test1.txt", content="first line")]
        chat = self.turn(text="Create a file")
        messages = main.context(chat)
        self.assertEqual(messages[2]["tool_calls"][0]["id"], messages[3]["tool_call_id"])
        self.assertEqual(messages[3]["role"], "tool")
        self.assertIn("test1.txt", self.client.get("/api/files").json()["entries"])

    def test_health(self):
        with patch.object(main.client, "with_options") as model:
            from unittest.mock import AsyncMock
            model.return_value.models.list = AsyncMock(return_value=SimpleNamespace(
                data=[SimpleNamespace(id=main.MODEL_NAME)]))
            self.assertTrue(self.client.get("/api/health").json()["ok"])

    def test_preferences_history_and_chat_management(self):
        self.client.put("/api/preferences", json={"text": "Prefer Python."})
        chat = self.turn(text="Hello")
        self.assertIn("Prefer Python.", self.requests[0][0]["content"])
        key = chat["id"]
        self.assertEqual(self.client.get("/api/chats/" + key).json(), chat)
        self.assertEqual(len(self.turn(id=key, text="Continue")["messages"]), 4)
        self.client.patch("/api/chats/" + key, json={"text": "Work"})
        self.assertEqual(self.client.get("/api/chats").json()["chats"][0]["title"], "Work")
        self.client.delete("/api/chats/" + key)
        self.assertEqual(self.client.get("/api/chats/" + key).status_code, 404)

    def test_create_edit_approve_once(self):
        self.outputs = [call("create_file", path="a", content="old"),
                        call("edit_file", path="a", content="new")]
        chat = self.turn(text="Create and edit")
        self.assertEqual((self.root / "a").read_text(), "old")
        self.assertIn("+new", chat["pending"]["preview"])
        body = dict(id=chat["id"], decision=chat["pending"]["token"], approve=True)
        self.assertEqual(self.client.post("/api/chat", json=dict(body, decision="fake")).status_code, 409)
        self.assertNotIn("pending", self.turn(**body))
        self.assertEqual((self.root / "a").read_text(), "new")
        self.assertEqual(self.client.post("/api/chat", json=body).status_code, 422)

    def test_changed_file_blocks_delete(self):
        path = self.root / "a"
        path.write_text("one")
        self.outputs = [call("delete_file", path="a")]
        chat = self.turn(text="Delete")
        path.write_text("two")
        result = self.turn(id=chat["id"], decision=chat["pending"]["token"], approve=True)
        self.assertIn("changed", result["messages"][-2]["content"])
        self.assertEqual(path.read_text(), "two")

    def test_command_needs_approval(self):
        for approved in (False, True):
            self.outputs = [call("run_command", command="echo mini")]
            with patch("workspace.terminal", return_value="mini") as shell:
                chat = self.turn(text="Run")
                shell.assert_not_called()
                self.turn(id=chat["id"], decision=chat["pending"]["token"], approve=approved)
                self.assertEqual(shell.call_count, int(approved))

    def test_shell_output(self):
        self.assertIn("mini", workspace.terminal(self.root, "echo mini"))

    def test_restricted_paths_and_overwrites(self):
        for path in ("../secret", "/etc/passwd", "C:/test", ".git/config", "file:stream", ".env"):
            with self.assertRaises(ValueError):
                workspace.target(self.root, path)
        (self.root / "a").write_text("old")
        with self.assertRaises(FileExistsError):
            workspace.operate(self.root, "create_file", {"path": "a", "content": "new"})
        self.assertEqual((self.root / "a").read_text(), "old")

    def test_file_lifecycle(self):
        def run(name, **args):
            action = workspace.operate(self.root, name, args)
            if isinstance(action, dict):
                return workspace.operate(self.root, name, args, action)
            return action

        run("create_directory", path="dir")
        run("create_file", path="dir/a", content="abc")
        self.assertEqual(run("search_files", query="a"), "dir/a")
        self.assertEqual(run("read_file", path="dir/a"), "abc")
        run("move_file", path="dir/a", destination="b")
        self.assertEqual(run("list_files", path="dir"), "Empty directory.")
        run("delete_file", path="b")
        self.assertFalse((self.root / "b").exists())

    def test_request_validation(self):
        for body in ({"text": " "}, {"text": "Hi", "command": "echo x"}):
            self.assertEqual(self.client.post("/api/chat", json=body).status_code, 422)
        self.assertEqual(self.client.get("/api/chats", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(self.client.get("/api/files?index=-1").status_code, 400)
