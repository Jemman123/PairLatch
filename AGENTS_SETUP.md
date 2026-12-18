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

## Optional wake and reply

Wake and reply start off for each conversation. I use a dedicated local Codex profile for automation. Configure and sign in to that profile yourself and link a thread stored there. Use a project and profile you are willing to expose to the linked conversation. Keep tool integrations disabled for automation. Use existing signed-in sessions only when you intend PairLatch to use them.

1. Install `windows/requirements-agent.txt` into the Python environment on both devices. Ordinary file transfer and manual notes do not need it.
2. Run `agent.py task-key` on one device. Transfer the key privately to the other device and supply it on standard input to `agent.py task-key --import-key`. Keep it out of the exchange folders. The key is shared between this trusted pair.
3. Run `agent.py policy demo/mac --wake on --reply off` for the local link. Use `--reply on` only if you want the verified final answer sent to the original sender automatically. Use `--model inherit` to keep the conversation setting, `--model default` to use the catalog default, `--model fixed --short MODEL` to pin one model, or `--model rule --short MODEL --long MODEL --cutoff 800` to choose by message length.
4. Run `agent.py watch` explicitly on the receiving device. The watcher reacts to mailbox changes and makes zero idle inference calls. Close it or set `--wake off --reply off` to stop waking that link.
5. Pipe text into `agent.py task demo/pc`, using the **sending** device's local address. Use `task --review` for a message that requires you to read it and decide what to run. Use `continue MESSAGE_ID` to send a new task under the original authenticated task budget. Files, notes, and results never wake Codex.

The PC reserves up to four automatic turns per task and ten per UTC day for the whole pair. A reservation counts even if Codex fails or the receiving device has wake off. Requests expire after 15 minutes and a grant belongs to the current consent session. PairLatch won't approve tool requests. Review held messages in `inbox` and use manual delivery for actions that need a human decision.
