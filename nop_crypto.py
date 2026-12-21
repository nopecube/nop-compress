# SPDX-License-Identifier: GPL-3.0-only
"""Seekable, authenticated envelope for the ordinary NOP byte stream."""
import hashlib
import hmac
import os
import unicodedata

MAGIC = b"NOP\x1a\x02"
SALT = 32
TAG = 16
CHUNK = 1 << 20
PREFIX = len(MAGIC) + SALT


class PasswordRequired(ValueError):
    pass


class AuthenticationError(ValueError):
    pass


def _error():
    return AuthenticationError("Wrong password or damaged encrypted archive")


def normalized(password):
    if not isinstance(password, str) or len(password) > 4096:
        raise ValueError("Invalid password length")
    password = unicodedata.normalize("NFC", password)
    if not 12 <= len(password) <= 1024 or not password.strip():
        raise ValueError("Use a passphrase with 12 to 1024 characters")
    try:
        return password.encode("utf-8")
    except UnicodeError:
        raise ValueError("Invalid password characters") from None


class _Frames:
    def __init__(self, stream, header, password):
        if password is None:
            raise PasswordRequired("Password required")
        secret = normalized(password)
        try:
            from Cryptodome.Cipher import AES
        except ImportError:
            raise ValueError("Install pycryptodomex to use encryption") from None
        self.aes = AES
        self.stream = stream
        self.header = header
        # Fixed work factor, never chosen by bytes in an incoming archive.
        self.key = hashlib.scrypt(secret, salt=header, n=1 << 17, r=8, p=1,
                                  dklen=32, maxmem=192 << 20)

    def cipher(self, index, final):
        # Separate frame keys limit the data processed with any one GCM key.
        # The final bit binds the end of the stream even on a full-frame boundary.
        nonce = index.to_bytes(11, "big") + bytes([int(final)])
        key = hmac.digest(self.key, b"NOP2 frame" + nonce, "sha256")
        cipher = self.aes.new(key, self.aes.MODE_GCM, nonce=nonce, mac_len=TAG)
        cipher.update(self.header)
        return cipher


class Sealed(_Frames):
    def __init__(self, stream, password):
        super().__init__(stream, MAGIC + os.urandom(SALT), password)
        self.stream.write(self.header)
        self.pending = bytearray()
        self.index = 0
        self.finished = False

    def _send(self, final):
        data, tag = self.cipher(self.index, final).encrypt_and_digest(bytes(self.pending))
        self.stream.write(data)
        self.stream.write(tag)
        self.index += 1
        self.pending.clear()

    def write(self, data):
        if self.finished:
            raise ValueError("Encrypted output closed")
        data = memoryview(data)
        while data:
            if len(self.pending) == CHUNK:
                self._send(False)
            take = min(len(data), CHUNK - len(self.pending))
            self.pending.extend(data[:take])
            data = data[take:]

    def finish(self):
        if self.finished or not self.pending:
            raise ValueError("Invalid encrypted stream")
        self.finished = True
        self._send(True)


class Opened(_Frames):
    def __init__(self, stream, password):
        stream.seek(0)
        header = stream.read(PREFIX)
        end = stream.seek(0, os.SEEK_END)
        count = (end - PREFIX + CHUNK + TAG - 1) // (CHUNK + TAG)
        self.size = end - PREFIX - count * TAG
        if (not header.startswith(MAGIC) or count < 1 or self.size <= (count-1)*CHUNK
                or len(header) != PREFIX):
            raise _error()
        if password is not None:
            try:
                normalized(password)
            except ValueError:
                raise _error() from None
        super().__init__(stream, header, password)
        self.last = count - 1
        self.index = -1
        self.pos = 0
        self.data = b""

    def fileno(self):
        return self.stream.fileno()

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        origin = (0, self.pos, self.size)[whence]
        if not 0 <= origin + offset <= self.size:
            raise _error()
        self.pos = origin + offset
        return self.pos

    def read(self, size):
        if size < 0 or size > 8 * CHUNK:
            raise ValueError("Invalid encrypted read size")
        stop = min(self.size, self.pos + size)
        chunks = []
        while self.pos < stop:
            index, start = divmod(self.pos, CHUNK)
            if index != self.index:
                self.stream.seek(PREFIX + index * (CHUNK + TAG))
                n = min(CHUNK, self.size - index * CHUNK)
                row = self.stream.read(n + TAG)
                if len(row) != n + TAG:
                    raise _error()
                cipher = self.cipher(index, index == self.last)
                try:
                    self.data = cipher.decrypt_and_verify(row[:n], row[n:])
                except ValueError:
                    raise _error() from None
                self.index = index
            take = min(stop - self.pos, CHUNK - start)
            chunks.append(self.data[start:start + take])
            self.pos += take
        return b"".join(chunks)


def reader(stream, password=None):
    encrypted = stream.read(len(MAGIC)) == MAGIC
    stream.seek(0)
    if encrypted:
        return Opened(stream, password)
    if password is not None:
        raise _error()
    return stream
