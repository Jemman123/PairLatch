# Install PairLatch

I built PairLatch for one trusted Mac and one Windows PC on a private network. The installer builds and native transfer apps are available separately for each platform. Follow [guided pairing](SETUP.md#guided-setup) after installing both.

## Updates

From RC3 onward, open **Setup and diagnostics** to update. PairLatch verifies the download against both GitHub’s asset digest and the release checksum manifest. Release candidates check for later candidates and stable releases. Stable installs check for stable releases.

- **Windows** — Choose **Check for updates**, then confirm the verified installer. PairLatch pauses transfers and exits before the installer opens. Keep the existing install location when prompted.
- **macOS** — Choose **Install available update**. The updater uses the restricted SFTP Python environment, or a Homebrew Python installation. It checks the new app, pauses transfers and replaces the app in place, retaining the previous bundle in a hidden `.PairLatch-previous-*` directory beside the installed app. The existing startup path stays valid.

Pairing settings, authorized keys, and exchange files are stored separately and survive updates. An update does not authorize keys, change Remote Login access, or move files from an earlier exchange. For an existing legacy authorization, follow the one-time [SFTP migration](SETUP.md#exchange-only-sftp-on-macos).

## Windows

Run **PairLatch-Windows-x64-Setup.exe** on supported 64-bit Windows. It installs for your account, provides a Start menu shortcut, and includes the Python transfer runtime. Open PairLatch from Start. Choose **Setup and diagnostics** to pair and optionally start at sign-in.

To upgrade, turn sync off, quit PairLatch from the tray, then run the new installer. Keep the same install location. To uninstall, turn off sync, unpair, disable sign-in startup, and use **Settings → Apps → Installed apps**. The installer leaves sent and received files in your home folder.

## macOS

Open **PairLatch-macOS.dmg** and drag PairLatch to Applications. The universal app supports Apple silicon and Intel on macOS 14 or newer. Open PairLatch from Applications and choose **Setup and diagnostics**.

To upgrade, turn sync off, quit from the menu bar, and replace PairLatch in Applications with the newer app. To uninstall, turn off sync, unpair, disable sign-in startup in PairLatch, quit and remove the app from Applications. Remove only the PC's PairLatch authorized key line to revoke SFTP access. Leave received files in the exchange folder for as long as you need them.

## Build packages

- Windows requires the .NET Framework compiler, Python with pip, and [Inno Setup 6](https://jrsoftware.org/inno-setup/downloads). Run `windows/package.ps1`.
- macOS requires Xcode Command Line Tools. Run `sh mac/package.sh`. The script uses an ad hoc signature by default and accepts `PAIRLATCH_SIGN_IDENTITY` for an authorized signing identity. A distribution build still needs notarization for normal Gatekeeper handling.

The optional Windows Codex bridge runs with `runtime/python.exe agent.py` inside the installation directory. On macOS the optional bridge is in `PairLatch.app/Contents/Resources/Agent` and needs Python separately. See [optional Codex conversations](AGENTS_SETUP.md).
