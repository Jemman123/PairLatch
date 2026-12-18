# PairLatch releases

## v1.0.0-rc.4

- Shows queued files, transfer progress, and arrival times in the Mac and Windows apps.
- Reports arrival after the destination copy passes SHA-256 verification and is placed in the inbox.
- Mac progress uses the updated restricted SFTP helper. Update standalone copies at their existing path.

## v1.0.0-rc.3

- Added verified update downloads in Setup and diagnostics. Windows opens the installer after PairLatch exits. macOS replaces the app in place and keeps the previous app available for rollback.

## v1.0.0-rc.2

- Added an exchange-only Mac SFTP command. The transfer key can access designated file, heartbeat, and mailbox paths. See [setup and migration](SETUP.md#exchange-only-sftp-on-macos). Existing authorizations require a manual migration.
- Fixed a missed Mac inbox notification for messages published over SFTP. The watcher checks for new files locally, with zero idle model requests.
- Verified a live MSI-to-Mac GPT‑6.2 Sol task and the authenticated reply in the original MSI test thread. Verified the exchange-only command separately with an isolated OpenSSH server.

## v1.0.0-rc.1

- I added a per-user Windows installer with an embedded Python runtime and a universal macOS disk image.
- I added package checks and extended the transfer tests to use the Windows and Mac OpenSSH subsystems when available.
- I documented installing, upgrading, and uninstalling while keeping the exchange files.

## v0.4.0 · Automatic reply preview

- I added separately enabled wake and reply settings, plus per-link model choices from the Codex catalog.
- I added authenticated task envelopes, a shared Windows budget ledger, and local event-driven processing.
- I hold review-marked requests for the user and publish an automatic reply only after Codex confirms a completed turn.

## v0.3.0 · Optional conversation messaging preview

- I added a separate text mailbox with exact project and conversation addresses.
- I added local Codex linking, replies addressed to the original sender, and manual delivery to the linked thread.

## v0.2.0 · Guided pairing preview

- I added setup and diagnostics to both native apps.
- I added a Windows transfer key and Mac host pin flow that verifies the fingerprint directly against the Mac.
- I added optional sign-in startup and local unpair controls. Remove the PC’s authorized key on the Mac to revoke SSH access.

## v0.1.0 · Source preview

- Request transfers from either computer, accept or decline on the other, and stop from either side.
- Send files and text notes through two directional folders on a Mac and a Windows PC.
- Check file stability and verify SHA-256 before publishing a received copy.
- Build the Mac menu bar app and Windows tray app from source.

Setup is manual. This release includes no installers, account credentials, chat integration or automatic replies. The test suite covers local transfers and consent logic. A fresh two-computer installation still needs a full sign-in and transfer check.
