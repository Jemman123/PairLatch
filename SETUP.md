# Set up PairLatch

## Before you start

This preview is for two trusted computers on a private network. Use a Mac account with limited access, ideally a dedicated standard account signed in and running the app. Keep the computers' clocks in sync.

**Understand the key before enabling Remote Login.** The key below limits that login to SFTP, but it can still access files available to the Mac account outside the exchange folder. An app switch can't revoke the key. Both devices can modify control records. Only pair devices you control. Keep private keys, credentials and sensitive folders out of the exchange. Don't forward a port on your router.

The source builds target macOS 14 or newer with Xcode Command Line Tools and 64-bit Windows with .NET Framework 4.8, Windows PowerShell, OpenSSH Client and Python 3.13. Extract the source on both computers in an ordinary local folder outside the exchange. Run commands from the repository root.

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

On the Mac, run `mkdir -p ~/.ssh`, then `chmod 700 ~/.ssh`. Open `~/.ssh/authorized_keys` in a text editor. Append one new line using your actual Windows public key in place of the example. Preserve all existing lines. Don't add a second, unrestricted copy.

```text
restrict,command="internal-sftp" ssh-ed25519 REPLACE_WITH_WINDOWS_PUBLIC_KEY_DATA pairlatch
```

Save the file and run `chmod 600 ~/.ssh/authorized_keys`. See [OpenSSH authorized key options](https://man.openbsd.org/sshd#AUTHORIZED_KEYS_FILE_FORMAT).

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

On Windows replace `python` with `.\windows\.venv\Scripts\python.exe` if the environment isn't active. The tests use temporary files. Four tests also use the Mac's OpenSSH SFTP subsystem over a local socket pair, without a network listener or real account login. Those tests skip when the subsystem is unavailable. The native build scripts run separate consent checks.
