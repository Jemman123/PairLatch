#!/usr/bin/env python3
"""SFTP forced command for a single PairLatch transfer key on macOS."""

import ctypes
import errno
import os
import re
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import PurePosixPath

import paramiko

EXCHANGE = 'PairLatch Exchange'
CONTROL = ('.pairlatch',)
MESSAGES = CONTROL + ('messages',)
INBOX = MESSAGES + ('in',)
OUTBOX = MESSAGES + ('out',)
TO_MAC = ('To-Mac',)
TO_WINDOWS = ('To-Windows',)
DIRECTORIES = {(), TO_MAC, TO_WINDOWS, CONTROL, MESSAGES, INBOX, OUTBOX}
FILE_TEMP = re.compile(r'\.exchange-[a-f0-9]{32}\.part')
HEARTBEAT_TEMP = re.compile(r'\.put-[a-f0-9]{24}')
PROGRESS_TEMP = re.compile(r'\.progress-[a-f0-9]{24}')
PROGRESS_FILE = 'transfer-progress.json'
MAX_PROGRESS_BYTES = 64 * 1024
MESSAGE_TEMP = re.compile(r'[a-f0-9]{32}\.msg\.[a-f0-9]{32}')
MESSAGE = re.compile(r'[a-f0-9]{32}\.msg')
DIRECT = os.O_DIRECTORY | os.O_NOFOLLOW
RENAME_EXCL = 0x00000004


def rename_exclusive(fd, source, target):
    # macOS renameatx_np publishes atomically without replacing an existing file.
    rename = ctypes.CDLL(None, use_errno=True).renameatx_np
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(fd, os.fsencode(source), fd, os.fsencode(target), RENAME_EXCL):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), target)


def denied():
    return PermissionError(errno.EACCES, 'Path or operation outside the exchange policy')


def regular(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def file_policy(parent, name):
    """Describe public files and the staging files that the Windows client owns."""
    if parent == CONTROL:
        if HEARTBEAT_TEMP.fullmatch(name):
            return 'stage'
        if PROGRESS_TEMP.fullmatch(name):
            return 'progress-stage'
        if name in {'windows.json', 'mac.json', PROGRESS_FILE}:
            return 'record'
    elif parent == MESSAGES and name == 'disabled':
        return 'marker'
    elif parent in {INBOX, OUTBOX}:
        if parent == INBOX and MESSAGE_TEMP.fullmatch(name):
            return 'stage'
        if MESSAGE.fullmatch(name):
            return 'message'
    elif parent in {TO_MAC, TO_WINDOWS}:
        if parent == TO_MAC and FILE_TEMP.fullmatch(name):
            return 'stage'
        if not name.startswith('.') and len(name.encode()) <= 255:
            return 'file'
    raise denied()


def parse(path):
    if path in {'.', '/'}:
        return None
    parts = tuple(path.removeprefix('/').split('/'))
    if parts[0] != EXCHANGE or any(
        part in {'', '.', '..'} or '\\' in part or '\0' in part for part in parts
    ):
        raise denied()
    pieces = parts[1:]
    if pieces not in DIRECTORIES:
        file_policy(pieces[:-1], pieces[-1])
    return pieces


@contextmanager
def directory(root, parts):
    with ExitStack() as stack:
        current = root
        for name in parts:
            current = os.open(name, DIRECT, dir_fd=current)
            stack.callback(os.close, current)
        yield current


class ExchangeHandle(paramiko.SFTPHandle):
    def __init__(self, flags, fd, writing, limit=None):
        super().__init__(flags)
        self.stream = os.fdopen(fd, 'wb' if writing else 'rb')
        self.limit = limit
        if writing:
            self.writefile = self.stream
        else:
            self.readfile = self.stream

    def write(self, offset, data):
        if self.limit is not None and offset + len(data) > self.limit:
            return paramiko.SFTP_PERMISSION_DENIED
        return super().write(offset, data)

    def stat(self):
        info = os.fstat(self.stream.fileno())
        return paramiko.SFTPAttributes.from_stat(info) if regular(info) else paramiko.SFTP_PERMISSION_DENIED


class Exchange(paramiko.SFTPServerInterface):
    def __init__(self, server, root):
        super().__init__(server)
        self.root = root

    def info(self, parts):
        if parts is None:
            return os.fstat(self.root)
        if parts in DIRECTORIES:
            with directory(self.root, parts) as fd:
                return os.fstat(fd)
        with directory(self.root, parts[:-1]) as fd:
            info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if not regular(info):
            raise denied()
        return info

    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(self.info(parse(path)))
        except OSError as error:
            return paramiko.SFTPServer.convert_errno(error.errno)

    lstat = stat

    def canonicalize(self, path):
        parts = parse(path)
        self.info(parts)
        return '/' if parts is None else '/'.join(('', EXCHANGE, *parts))

    def list_folder(self, path):
        try:
            parts = parse(path)
            if parts is None:
                return [paramiko.SFTPAttributes.from_stat(self.info(()), EXCHANGE)]
            if parts not in DIRECTORIES:
                raise denied()
            with directory(self.root, parts) as fd:
                names = os.listdir(fd)
            entries = []
            for name in names:
                try:
                    child = parse('/'.join(('', EXCHANGE, *parts, name)))
                    entries.append(paramiko.SFTPAttributes.from_stat(self.info(child), name))
                except (OSError, UnicodeError):
                    continue
            return entries
        except OSError as error:
            return paramiko.SFTPServer.convert_errno(error.errno)

    def open(self, path, flags, attr):
        fd = None
        try:
            parts = parse(path)
            if not parts or parts in DIRECTORIES:
                raise denied()
            kind = file_policy(parts[:-1], parts[-1])
            create = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            writing = flags in {create, create | os.O_TRUNC} and kind in {'stage', 'progress-stage'}
            if (not writing and flags != os.O_RDONLY) or kind == 'marker':
                raise denied()
            with directory(self.root, parts[:-1]) as parent:
                fd = os.open(parts[-1], (create if writing else os.O_RDONLY) |
                             os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent)
            if not regular(os.fstat(fd)):
                raise denied()
            handle = ExchangeHandle(flags, fd, writing, MAX_PROGRESS_BYTES if kind == 'progress-stage' else None)
            fd = None
            return handle
        except OSError as error:
            return paramiko.SFTPServer.convert_errno(error.errno)
        finally:
            if fd is not None:
                os.close(fd)

    def chattr(self, path, attr):
        # Stage files are already created with mode 0600. Ignore only that exact request.
        try:
            parts = parse(path)
            if (not parts or file_policy(parts[:-1], parts[-1]) != 'stage'
                    or attr.st_mode != 0o600 or any(getattr(attr, name) is not None for name in
                        ('st_size', 'st_uid', 'st_gid', 'st_atime', 'st_mtime')) or attr.attr):
                raise denied()
            self.info(parts)
            return paramiko.SFTP_OK
        except OSError as error:
            return paramiko.SFTPServer.convert_errno(error.errno)

    def remove(self, path):
        try:
            parts = parse(path)
            if not parts:
                raise denied()
            parent, name = parts[:-1], parts[-1]
            kind = file_policy(parent, name)
            if kind not in {'stage', 'progress-stage'} and not (parent == OUTBOX and kind == 'message'):
                raise denied()
            self.info(parts)
            with directory(self.root, parent) as fd:
                os.unlink(name, dir_fd=fd)
            return paramiko.SFTP_OK
        except OSError as error:
            return paramiko.SFTPServer.convert_errno(error.errno)

    def publish(self, oldpath, newpath, replace):
        try:
            source, target = parse(oldpath), parse(newpath)
            if not source or not target or source[:-1] != target[:-1]:
                raise denied()
            parent, old, new = source[:-1], source[-1], target[-1]
            kind = file_policy(parent, new)
            source_kind = file_policy(parent, old)
            if not (
                source_kind == 'progress-stage' and replace and parent == CONTROL and new == PROGRESS_FILE
                or source_kind == 'stage' and (
                    replace and parent == CONTROL and new == 'windows.json'
                    or not replace and parent == TO_MAC and kind == 'file'
                    or not replace and parent == INBOX and kind == 'message' and old.rsplit('.', 1)[0] == new
                )
            ):
                raise denied()
            self.info(source)
            with directory(self.root, parent) as fd:
                if replace:
                    os.replace(old, new, src_dir_fd=fd, dst_dir_fd=fd)
                else:
                    rename_exclusive(fd, old, new)
            return paramiko.SFTP_OK
        except OSError as error:
            return paramiko.SFTPServer.convert_errno(error.errno)

    def rename(self, oldpath, newpath):
        return self.publish(oldpath, newpath, replace=False)

    def posix_rename(self, oldpath, newpath):
        return self.publish(oldpath, newpath, replace=True)


class Stdio:
    """Adapt the SSH subsystem's byte streams to Paramiko's SFTP handler."""

    def get_transport(self):
        return self

    def get_name(self):
        return 'stdio'

    def get_log_channel(self):
        return 'pairlatch'

    def get_hexdump(self):
        return False

    def recv(self, count):
        return os.read(0, count)

    def send(self, data):
        return os.write(1, data)

    def close(self):
        pass


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Expected one fixed, absolute exchange path')
    root = PurePosixPath(sys.argv[1])
    if root.anchor != '/' or root.name != EXCHANGE or '..' in root.parts:
        raise SystemExit('Expected an absolute PairLatch Exchange directory')
    os.umask(0o077)
    channel = Stdio()
    with ExitStack() as stack:
        anchor = os.open('/', DIRECT)
        stack.callback(os.close, anchor)
        fd = stack.enter_context(directory(anchor, root.parts[1:]))
        server = paramiko.SFTPServer(channel, 'sftp', None, Exchange, fd)
        try:
            server.start_subsystem('sftp', channel, channel)
        finally:
            server.finish_subsystem()


if __name__ == '__main__':
    main()
