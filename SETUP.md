# Set up PairLatch

## Before you start

This preview is for two trusted computers on a private network. Use a Mac account with limited access, ideally a dedicated standard account signed in and running the app. Keep the computers' clocks in sync.

**Understand the key before enabling Remote Login.** For a Mac desktop account, use the [exchange-only SFTP command](#exchange-only-sftp-on-macos). A key configured with the legacy `internal-sftp` command can access files outside the exchange that the Mac account can access. Only pair devices you control. Keep private keys and credentials out of the exchange. Don't forward a port on your router.

For installers, see [Install PairLatch](INSTALL.md). To build from source, use macOS 14 or newer with Xcode Command Line Tools or 64-bit Windows with .NET Framework 4.8, Windows PowerShell, OpenSSH Client and Python 3.13. Extract the source in an ordinary local folder outside the exchange. Run source commands from the repository root.

## Guided setup

Choose **Setup and diagnostics** in both apps. For source builds, run `sh mac/setup.sh` and open `mac/build/PairLatch.app` on the Mac. Run `.\windows\setup.ps1` and open `windows\PairLatch.exe` on Windows.

1. On macOS, enable Remote Login for the intended limited account. Enter the hostname or LAN IPv4 address shown in Sharing. Copy the pairing details to Windows.
2. On Windows, paste the details and enter the SHA-256 fingerprint shown directly on the Mac. Choose **Verify and create transfer key**.
3. Install the resulting public key with the [exchange-only SFTP command](#exchange-only-sftp-on-macos). Choose **Check connection** on Windows. Verify the server-side boundary separately as described below, then request sync and accept it on the other computer.
4. Enable **Open PairLatch at sign-in** on either device if you want it to start automatically. To retire a pair, turn off sync on both devices, use **Unpair**, then remove only the corresponding public key line from that Mac account. Review any Remote Login changes separately.

The manual setup below still works for an existing v0.1.0 pair. Guided pairing takes precedence over the old Windows pin once saved. Use the existing connection as is or turn transfers off before setting up a replacement.

## 1. Build and open the Mac app

```sh
sh mac/build.sh
open mac/build/PairLatch.app
```

The build creates a locally signed app for your Mac's architecture and runs its self-test. Opening it creates `~/PairLatch Exchange` with two empty transfer folders and a hidden control folder on a fresh setup.

In **System Settings → General → Sharing**, review [Apple's Remote Login settings](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac). For a new setup use **Only these users**, select the intended account, and leave full disk access for remote users off. Preserve any existing users or policies you rely on.

On the Mac, get the account name, local hostname and public host key.

```sh
id -un
scutil --get LocalHostName
cat /etc/ssh/ssh_host_ed25519_key.pub
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Use the local hostname followed by `.local` if your PC can resolve it. Otherwise use the Mac's LAN IPv4 address. Keep the public host key and fingerprint handy.

## 2. Build the Windows app

In PowerShell with the Python launcher installed, run

```powershell
py -3.13 -m venv windows\.venv
.\windows\.venv\Scripts\python.exe -m pip install -r windows\requirements.txt
.\windows\build.ps1
```

If local script policy blocks the build, review the short build script and run its compiler and self-test commands from the Windows source folder in an approved environment. Keep the executable, Python files and virtual environment together.

## 3. Create a dedicated transfer key on Windows

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.ssh" | Out-Null
ssh-keygen -t ed25519 -f "$HOME\.ssh\pairlatch_ed25519" -C pairlatch
Get-Content "$HOME\.ssh\pairlatch_ed25519.pub"
```

Stop if a key with that name already exists. Never overwrite it. The background helper currently requires an empty passphrase. Only proceed if you're comfortable protecting that file with your Windows account permissions. Keep the private file on Windows. Copy only the single line ending in `pairlatch` from the **.pub** file.

On the Mac, run `mkdir -p ~/.ssh`, then `chmod 700 ~/.ssh`. Open `~/.ssh/authorized_keys` in a text editor. Preserve all existing lines and follow the exchange-only setup below for the new key. The following line identifies a legacy authorization when migrating.

```text
restrict,command="internal-sftp" ssh-ed25519 REPLACE_WITH_WINDOWS_PUBLIC_KEY_DATA pairlatch
```

After updating the authorization, save the file and run `chmod 600 ~/.ssh/authorized_keys`. See [OpenSSH authorized key options](https://man.openbsd.org/sshd#AUTHORIZED_KEYS_FILE_FORMAT).

## Exchange-only SFTP on macOS

The Mac forced command presents a virtual SFTP root containing just `/PairLatch Exchange`. It serves ordinary files in the two file-transfer folders, the two heartbeat records, the transfer progress snapshot, and the mailbox paths the Windows client needs. It reads the Mac heartbeat and the mailbox disable marker, accepts updates to the Windows heartbeat, publishes incoming notes, and lets Windows acknowledge outgoing notes. It doesn't serve the Mac agent database, Codex profiles, the task authentication key, or unrelated files even if they are inside the top-level exchange folder.

1. Use the updated source or the updated Mac app bundle. The helper is `mac/restricted_sftp.py` in source and `Contents/Resources/restricted_sftp.py` in the bundle. Keep it outside the exchange with an absolute path that the transfer credential cannot modify. In a dedicated Python 3.13+ virtual environment outside the exchange, install the pinned dependencies from `windows/requirements.txt` in source or `Contents/Resources/restricted-sftp-requirements.txt` in the bundle.
2. Open the Mac app once to create the exchange. In the Mac account's `~/.ssh/authorized_keys`, install the Windows transfer public key with the options below. Use the absolute paths to the environment's Python interpreter, the helper, and the real exchange directory. Use canonical paths without symlinked directory components for the exchange. Preserve other keys. Ensure this public key appears in only one active authorization and that it uses the forced command below.

```text
restrict,command="'/absolute/venv/bin/python' -I '/absolute/restricted_sftp.py' '/Users/SHORTNAME/PairLatch Exchange'" ssh-ed25519 WINDOWS_PUBLIC_KEY_DATA pairlatch
```

3. Run Windows **Check connection**, then use an ordinary SFTP client with that same key to verify that `/` shows just `PairLatch Exchange`, a synthetic exchange file transfers, and a probe for a synthetic file outside the exchange is denied. Verify the Mac host key independently before connecting. Recheck the boundary after changing the authorized key, forced command, or its runtime. When using a desktop account, keep Remote Login's full disk access disabled.

The queue is checked while both computers have approved sync. Windows publishes a bounded progress snapshot to the Mac, including filenames, byte counts, and the most recent 30 arrivals from the running worker. An arrival is recorded after the destination copy has passed verification and been published. Both apps need the updated code. If the forced command already points into the installed Mac app bundle, updating the app updates the helper at the same path. If it points to a standalone copy, update that helper at its existing path and reconnect the Windows app. The current authorization and pairing still apply. With the old helper, file transfers and Windows progress continue to work.

To migrate a legacy pair, stop transfers and terminate its SFTP session. On the Mac, replace only that Windows public key's legacy authorization with the exchange-only line. Preserve the Windows private key, host pin, and existing mailbox and files. Then verify the boundary and approve a fresh sync. If the helper fails, stop and correct the helper paths or dependencies. To revoke access, remove that authorization and close any remaining sessions. Removing a key only affects new authentication.

The forced command checks incoming SFTP requests before touching disk. Paths are resolved using directory descriptors that reject symlinks, and file contents are served only from regular files with one hard link. The restrictions apply even with a client other than PairLatch. The helper still runs as the Mac login user. It relies on the forced-command restriction, the helper and its pinned interpreter and dependencies, and locally trusted exchange directories. It is not an OS chroot. A different credential for the same account keeps its own privileges. The holder can still write data in the allowed directions, forge its own heartbeat, or consume exchange space. Keep the task authentication key outside the exchange and keep automated replies off unless you intend to enable them.

## 4. Tell Windows which Mac to trust

In PowerShell create the settings folder and open the two files.

```powershell
$folder = Join-Path $HOME 'PairLatch Exchange'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
notepad.exe "$folder\connection.json"
notepad.exe "$folder\known_hosts"
```

In `connection.json` substitute the Mac's real hostname or LAN IPv4 address and short account name.

```json
{"host":"my-mac.local","user":"example"}
```

In `known_hosts` use that exact host followed by the **Mac's** public ED25519 host key from step 1. Keep it on one line. Save both files as plain UTF-8 with their exact names, without a trailing `.txt` extension.

```text
my-mac.local ssh-ed25519 REPLACE_WITH_MAC_PUBLIC_HOST_KEY_DATA
```

Run `ssh-keygen -lf "$folder\known_hosts"` and compare the SHA-256 fingerprint with the one shown directly on your Mac. Stop if they differ. The client uses port 22 and rejects unknown host keys. Recheck the fingerprint on the Mac before changing a pin.

## 5. Try a transfer

Run `.\windows\PairLatch.exe`. Wait until both panels show a connection. Try requesting and declining once. Confirm both show transfers off. Request again and accept on the other computer.

Use **Open outbox** on the Mac to add `from-mac.txt`. On Windows add `from-pc.txt` to its outbox. Check both inboxes after about 30 seconds. Switch off, add another file and verify it stays queued. Switching off takes time to reach the other computer. A file already being finalized may still arrive.

- **Offline** — Check that both apps are running, the computers are awake, the clocks agree, and Remote Login is available. Check `Exchange status.json` in the Windows exchange folder for the last state change or scan. The timestamp can stay unchanged while off.
- **A file is missing** — Check for a matching destination name, a temporary extension or characters Windows can't use. Send one finished file at a time while troubleshooting.
- **At sign-in** — Optionally add the built Mac app to Login Items and a shortcut to the Windows executable to your user Startup folder. Add `--background` to the Windows shortcut arguments for tray-only startup.
- **Disconnect permanently** — Switch off and quit both apps. Remove any startup entries you added. Remove only this transfer key's line from the Mac's authorized keys file. Review any Remote Login changes. Received files stay in place.

## Run the tests

Use Python 3.13 in a virtual environment. On Windows use the interpreter created in step 2. On the Mac, create one with `python3.13 -m venv .venv` and activate it with `source .venv/bin/activate`.

```sh
python -m pip install -r windows/requirements.txt
python -B -m unittest discover -s windows -v
```

On Windows replace `python` with `.\windows\.venv\Scripts\python.exe` if the environment isn't active. The tests use temporary files. The OpenSSH cases use the local SFTP subsystem over private process pipes without a network listener or user login. They skip when the subsystem is unavailable. The native build scripts run separate consent checks.
