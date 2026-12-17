import ast
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from aiohttp import web


class WorkflowFileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "workflows"
        self.file = self.root / "子目录" / "工作流.app.json"
        self.file.parent.mkdir(parents=True)
        self.file.write_text("{}")
        (self.root.parent / "other.json").write_text("{}")
        self.revealed = []

        def user_path(request, name, create_dir):
            self.assertEqual(name, "workflows")
            self.assertFalse(create_dir)
            return str(self.root)

        tree = ast.parse((Path(__file__).parents[1] / "backend/__init__.py").read_text(encoding="utf-8"))
        methods = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {"_safe_join", "_workflow_file", "api_workflow_file"}:
                node.decorator_list = []
                methods.append(node)
        server = SimpleNamespace(user_manager=SimpleNamespace(get_request_user_filepath=user_path))
        scope = dict(os=os, asyncio=asyncio, subprocess=subprocess, web=web, server=server, reveal_file=self.revealed.append,
                     t=lambda key, lang: key, resolve_lang=lambda request: "zh")
        exec(compile(ast.Module(body=methods, type_ignores=[]), "workflow_routes", "exec"), scope)
        self.handler = scope["api_workflow_file"]

    async def request(self, path, reveal=False, origin="http://localhost:8188"):
        async def body():
            return {"workflow_path": path, "reveal": reveal}
        return await self.handler(SimpleNamespace(json=body, content_type="application/json", scheme="http",
                                                  host="localhost:8188", headers={"Origin": origin}))

    async def test_resolve_and_reveal(self):
        result = await self.request(r"workflows\子目录\工作流.app.json")
        self.assertEqual(json.loads(result.body)["path"], str(self.file.resolve()))
        self.assertFalse(self.revealed)
        self.assertEqual((await self.request("子目录/工作流.app.json", True)).status, 200)
        self.assertEqual(self.revealed, [str(self.file.resolve())])

    async def test_reject_unsaved_and_out_of_scope_paths(self):
        for path in ["", "missing.json", "workflows/../other.json", str(self.file.resolve()), "/other.json", "file.txt"]:
            self.assertEqual((await self.request(path, True)).status, 404)
        self.assertEqual((await self.request("子目录/工作流.app.json", True, "https://other.example")).status, 403)
        self.assertFalse(self.revealed)
