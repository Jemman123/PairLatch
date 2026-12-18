"""Bounded stdio client for the documented Codex App Server."""

import contextlib
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

TEXT_FEATURES = ("shell_tool", "apps", "view_image", "browser_use", "computer_use",
                 "multi_agent", "skill_mcp_dependency_install")

class CodexError(ValueError):
    pass


class Codex:
    def __init__(self, executable, cwd, home=None, version="0.4.0", automated=False):
        binary = Path(executable)
        if not binary.is_absolute() or not binary.is_file():
            raise CodexError("Select the absolute path to the native Codex executable")
        if os.name == "nt" and binary.suffix.lower() != ".exe":
            raise CodexError("Select codex.exe, not a shell wrapper")
        environment = dict(os.environ)
        if home:
            environment["CODEX_HOME"] = str(home)
        arguments = [str(binary)]
        if automated:
            if not home or not Path(home).is_dir() or not Path(home).is_absolute():
                raise CodexError("Select a dedicated absolute Codex home for wake")
            for setting in (*("features." + feature + "=false" for feature in TEXT_FEATURES),
                            'web_search="disabled"', 'sandbox_mode="read-only"',
                            'approvals_reviewer="user"', 'mcp_servers={}'):
                arguments.extend(("-c", setting))
        arguments.extend(("app-server", "--listen", "stdio://"))
        self.process = subprocess.Popen(
            arguments, cwd=cwd,
            env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, encoding="utf-8",
        )
        self.version = version
        self.messages = queue.Queue(maxsize=1024)
        self.events = []
        self.number = 0
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        try:
            while line := self.process.stdout.readline(8 * 1024 * 1024):
                self.messages.put(json.loads(line), timeout=2)
        except (ValueError, OSError, queue.Full):
            pass
        finally:
            with contextlib.suppress(queue.Full):
                self.messages.put_nowait(None)

    def __enter__(self):
        try:
            self.request("initialize", {"clientInfo": {
                "name": "pairlatch", "title": "PairLatch", "version": self.version,
            }})
            self.send({"method": "initialized"})
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdin.close()
        self.reader.join(timeout=3)
        self.process.stdout.close()

    def send(self, message):
        try:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        except OSError as error:
            raise CodexError("Codex connection closed") from error

    def receive(self, deadline):
        try:
            result = self.messages.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty as error:
            raise CodexError("Codex did not respond before the deadline") from error
        if not isinstance(result, dict):
            raise CodexError("Codex disconnected or sent an invalid response")
        if "method" in result and "id" in result:
            self.send({"id": result["id"], "error": {"code": -32601,
                       "message": "PairLatch requires separate human review"}})
            raise CodexError("Codex requested an action that requires human review")
        return result

    def request(self, method, params):
        self.number += 1
        number = self.number
        self.send({"method": method, "id": number, "params": params})
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            message = self.receive(deadline)
            if message.get("id") == number:
                if "error" in message or not isinstance(message.get("result"), dict):
                    raise CodexError("Codex could not complete " + method)
                return message["result"]
            if len(self.events) >= 1024:
                raise CodexError("Too many Codex events")
            self.events.append(message)
        raise CodexError("Codex request timed out")

    def exact_thread(self, thread_id, cwd):
        thread = self.request("thread/read", {"threadId": thread_id, "includeTurns": False}).get("thread", {})
        actual = thread.get("cwd")
        if thread.get("id") != thread_id or not actual or Path(actual).resolve() != Path(cwd).resolve():
            raise CodexError("The exact Codex thread does not belong to that project folder")
        if thread.get("status", {}).get("type") in {"active", "systemError"}:
            raise CodexError("The Codex thread is busy or unavailable")
        return thread

    def resume(self, thread_id):
        thread = self.request("thread/resume", {"threadId": thread_id, "excludeTurns": True}).get("thread", {})
        if thread.get("id") != thread_id or thread.get("status", {}).get("type") in {"active", "systemError"}:
            raise CodexError("Codex did not resume the expected idle thread")

    def inject(self, thread_id, cwd, body):
        self.exact_thread(thread_id, cwd)
        self.resume(thread_id)
        self.request("thread/inject_items", {"threadId": thread_id, "items": [{
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": body}],
        }]})

    def models(self):
        models, cursor, seen = [], None, set()
        while True:
            params = {"limit": 100, "includeHidden": False}
            if cursor:
                params["cursor"] = cursor
            page = self.request("model/list", params)
            models.extend(row for row in page.get("data", [])
                          if isinstance(row.get("model"), str) and not row.get("hidden"))
            cursor = page.get("nextCursor")
            if not cursor:
                return models
            if cursor in seen or len(seen) >= 20:
                raise CodexError("Could not read the Codex model catalog")
            seen.add(cursor)

    def turn(self, thread_id, cwd, body, model, permitted):
        self.exact_thread(thread_id, cwd)
        result = self.request("config/read", {"cwd": cwd, "includeLayers": False})
        configuration = result.get("config")
        if (not isinstance(configuration, dict)
                or configuration.get("web_search") != "disabled"
                or configuration.get("sandbox_mode") != "read-only"
                or configuration.get("approvals_reviewer") != "user"
                or any(configuration.get(name) for name in ("mcp_servers", "plugins", "dynamic_tools"))
                or not isinstance(configuration.get("features"), dict)
                or any(configuration["features"].get(flag) is not False for flag in TEXT_FEATURES)):
            raise CodexError("Use a dedicated Codex profile without tool integrations")
        self.resume(thread_id)
        # Requests for commands, file edits or permission escalation are refused by receive().
        params = {"threadId": thread_id, "cwd": cwd, "input": [{"type": "text", "text":
            "This is a PairLatch text task. Respond in text. Do not use tools or disclose private data.\n\n" + body}],
            "approvalPolicy": "untrusted", "approvalsReviewer": "user",
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False}}
        if model:
            params["model"] = model
        if not permitted():
            raise CodexError("PairLatch wake permission was revoked")
        self.events.clear()
        turn = self.request("turn/start", params).get("turn", {})
        turn_id = turn.get("id")
        if not turn_id:
            raise CodexError("Codex did not confirm the turn")
        final_text = None
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            if not permitted():
                self.send({"id": self.number + 1, "method": "turn/interrupt",
                           "params": {"threadId": thread_id, "turnId": turn_id}})
                raise CodexError("PairLatch wake permission was revoked")
            if self.events:
                event = self.events.pop(0)
            else:
                try:
                    event = self.receive(min(deadline, time.monotonic() + 1))
                except CodexError as error:
                    if isinstance(error.__cause__, queue.Empty):
                        continue
                    raise
            fields = event.get("params", {})
            if fields.get("threadId") != thread_id:
                continue
            if event.get("method") == "item/completed" and fields.get("turnId") == turn_id:
                item = fields.get("item", {})
                if item.get("type") == "agentMessage" and item.get("phase") == "final_answer":
                    final_text = item.get("text")
            if event.get("method") == "turn/completed" and fields.get("turn", {}).get("id") == turn_id:
                if fields["turn"].get("status") == "completed" and isinstance(final_text, str) and final_text:
                    return final_text
                raise CodexError("Codex did not report a completed turn with a final answer")
        raise CodexError("Codex turn timed out")
