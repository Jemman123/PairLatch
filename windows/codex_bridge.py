"""Bounded stdio client for the documented Codex App Server."""

import contextlib
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path


class CodexError(ValueError):
    pass


class Codex:
    def __init__(self, executable, cwd, home=None, version="0.3.0"):
        binary = Path(executable)
        if not binary.is_absolute() or not binary.is_file():
            raise CodexError("Select the absolute path to the native Codex executable")
        if os.name == "nt" and binary.suffix.lower() != ".exe":
            raise CodexError("Select codex.exe, not a shell wrapper")
        environment = dict(os.environ)
        if home:
            environment["CODEX_HOME"] = str(home)
        self.process = subprocess.Popen(
            [str(binary), "app-server", "--listen", "stdio://"], cwd=cwd,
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
