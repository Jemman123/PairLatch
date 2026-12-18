# Optional Codex conversations

I use a separate mailbox for text messages. The file folders still work by themselves. Both devices must enable the mailbox and accept sync before messages cross. Pair only devices you control.

Run the commands from the repository root. On Windows substitute `windows\.venv\Scripts\python.exe` for `python3`. On the Mac the optional bridge uses Python 3.13 or later.

```sh
python3 windows/agent.py enable
python3 windows/agent.py link demo/mac demo/pc /path/to/local/project THREAD_ID /path/to/codex
```

On the PC, swap the local and remote addresses and supply the PC's project folder, exact local Codex thread ID and native `codex.exe` path. Each address is `project/conversation`. The bridge checks the exact thread and working directory through [Codex App Server](https://learn.chatgpt.com/docs/app-server). You can select a separate local profile with `--codex-home`. The thread IDs, profile paths, and project paths stay in each device's local registry.

Pipe a message into `send demo/mac` using the sending device's own address. Use `inbox` to inspect received notes, `reply MESSAGE_ID` with text on standard input to reply to the original sender, and `deliver MESSAGE_ID` to append a reviewed message to its linked conversation. Delivery uses the documented message injection method and does not start a model turn. Check that exact conversation if delivery was interrupted. The bridge will hold unknown or mismatched addresses until you configure an exact match.

Run `disable` on either device to stop mailbox exchange. Local messages remain available when messaging is re-enabled.
