# PairLatch

I wanted to be able to drop a file on my Mac and have it show up on my Windows PC, and do the same thing going the other way. I also wanted to be able to turn it off from either computer. That's where PairLatch came from.

**v0.3.0 is a source preview for one Mac and one Windows PC on a trusted network.** I added guided SFTP pairing and an [optional Codex conversation bridge](AGENTS_SETUP.md).

## How it works

1. Open PairLatch on both computers and switch it on from either one.
2. The other computer has five minutes to accept or decline. Check both outboxes first. Accepting shares what's already there and anything you add later.
3. Click **Open outbox** and drop in a finished file. Click **Open inbox** on the other computer to see what arrived.
4. Switch it off on either computer. To start again, send a new request.

Both computers use a folder called `PairLatch Exchange` in your home folder.

| Folder | Mac | Windows |
| --- | --- | --- |
| `To-Windows` | Send | Receive |
| `To-Mac` | Receive | Send |

I use a new filename for each revision. If you send `project.zip` twice and the first copy is still there, the second one gets skipped. Use `project-v2.zip` for the update. To send a note, use a text file. Zip folders first.

## Try it

[Build the apps and connect your computers](SETUP.md). I'd start with two small text files, one in each direction. If you'd like to check the transfer logic first, you can [run the tests](SETUP.md#run-the-tests) without setting up Remote Login or sharing any of your own files.

The Mac app lives in the menu bar and the Windows app lives in the system tray. Closing a window keeps the app running. **Approval survives reconnects and restarts.** Switch off before quitting if you want to end it.

## What to know before connecting

- Windows initiates both directions over SFTP. While transfers are off, it still exchanges small connection and request records. Both apps need to be running.
- The switch controls PairLatch. Anyone with the Windows transfer key can separately use SFTP with the Mac account's file permissions. Only use computers you trust. [Read the access limits](SETUP.md#before-you-start).
- PairLatch copies individual files and checks SHA-256 before giving each copy its final name. It skips hidden names, links and several temporary or system file types. It doesn't mirror edits or deletions. Removing a received copy while the sender still has it can cause it to arrive again.
- For large files, use a `.part` extension until the file is finished. Two checks of size and modification time can't tell if another program paused halfway through writing.
- PairLatch’s file transfer works without Codex. The optional mailbox can append a reviewed note to a linked conversation.

## What's next

I'd like to make setup easier first. After that, I want to look at pairing specific conversations across computers and letting you choose which ones can respond automatically. Those would be separate, optional updates.

[MIT license](LICENSE) · [Release notes](CHANGELOG.md)
