#!/usr/bin/env python3
"""Panasonic five-round AES-128-CBC decoder, pure Python (no numpy).

Mirrors the MIT-licensed reference implementations:
  flickering-star/lumix-firmware-research  tools/panasonic_aes5.c
  flwrgirl/lumix-g9-firmware              tools/decode_g9_v27.py

Offline only: no camera I/O, no signing, no repacking. The 10-round path is
the standard AES-128 inverse cipher and is used as a known-answer control.
"""
from __future__ import annotations

DEFAULT_ROUNDS = 5


def _gmul(a: int, b: int) -> int:
    value = 0
    for _ in range(8):
        if b & 1:
            value ^= a
        a = ((a << 1) ^ (0x11B if a & 128 else 0)) & 0xFF
        b >>= 1
    return value


def _rot(a: int, n: int) -> int:
    return ((a << n) | (a >> (8 - n))) & 0xFF


def _sbox_entry(a: int) -> int:
    inv = 1 if a else 0
    for _ in range(254):
        inv = _gmul(inv, a)
    return inv ^ _rot(inv, 1) ^ _rot(inv, 2) ^ _rot(inv, 3) ^ _rot(inv, 4) ^ 0x63


SBOX = bytes(_sbox_entry(a) for a in range(256))
INV_SBOX = bytes(SBOX.index(a) for a in range(256))
MUL14 = bytes(_gmul(a, 14) for a in range(256))
MUL11 = bytes(_gmul(a, 11) for a in range(256))
MUL13 = bytes(_gmul(a, 13) for a in range(256))
MUL9 = bytes(_gmul(a, 9) for a in range(256))
MUL2 = bytes(_gmul(a, 2) for a in range(256))
MUL3 = bytes(_gmul(a, 3) for a in range(256))
# Inverse ShiftRows index used by the decryptor.
INV_SHIFT = tuple((i + 16 - 4 * (i % 4)) % 16 for i in range(16))
# Forward ShiftRows index = inverse permutation of INV_SHIFT.
SHIFT = tuple(INV_SHIFT.index(i) for i in range(16))


def expand_key(key: bytes, rounds: int = DEFAULT_ROUNDS) -> bytes:
    if len(key) != 16:
        raise ValueError("key must be 16 bytes")
    if rounds not in (5, 10):
        raise ValueError("only 5-round (Lumix) and 10-round (AES-128) are supported")
    out = bytearray(16 * (rounds + 1))
    out[:16] = key
    rc = 1
    for p in range(16, len(out), 4):
        temp = bytearray(out[p - 4:p])
        if p % 16 == 0:
            # Rotate the word left by one, substitute, then add rcon.
            temp = bytearray(SBOX[temp[(i + 1) % 4]] for i in range(4))
            temp[0] ^= rc
            rc = _gmul(rc, 2)
        for i in range(4):
            out[p + i] = out[p - 16 + i] ^ temp[i]
    return bytes(out)


def decrypt_block(block: bytes, rk: bytes, rounds: int = DEFAULT_ROUNDS) -> bytes:
    if len(block) != 16:
        raise ValueError("block must be 16 bytes")
    state = bytes(block[i] ^ rk[16 * rounds + i] for i in range(16))
    for r in range(rounds - 1, -1, -1):
        temp = bytes(INV_SBOX[state[INV_SHIFT[i]]] ^ rk[16 * r + i]
                     for i in range(16))
        if r == 0:
            state = temp
        else:
            out = bytearray(16)
            for col in range(0, 16, 4):
                for row in range(4):
                    out[col + row] = (MUL14[temp[col + row]]
                                      ^ MUL11[temp[col + (row + 1) % 4]]
                                      ^ MUL13[temp[col + (row + 2) % 4]]
                                      ^ MUL9[temp[col + (row + 3) % 4]])
            state = bytes(out)
    return state


def decrypt_ecb(data: bytes, key: bytes, rounds: int = DEFAULT_ROUNDS) -> bytes:
    if len(data) % 16:
        raise ValueError("ciphertext length must be a multiple of 16")
    rk = expand_key(key, rounds)
    return b"".join(decrypt_block(data[i:i + 16], rk, rounds)
                    for i in range(0, len(data), 16))


def decode_cbc(data: bytes, iv: bytes, key: bytes,
               rounds: int = DEFAULT_ROUNDS) -> bytes:
    """Decode one UPD component.

    Panasonic's variant ECB-decrypts the whole blob, then XORs each plaintext
    block with the *preceding ciphertext* block (the first uses the directory
    IV). This is the CBC chaining used by both reference decoders.
    """
    if len(iv) != 16:
        raise ValueError("IV must be 16 bytes")
    if len(data) % 16:
        raise ValueError("component length must be a multiple of 16")
    plain = decrypt_ecb(data, key, rounds)
    out = bytearray(len(plain))
    prev = iv
    for i in range(0, len(plain), 16):
        cblock = data[i:i + 16]
        for j in range(16):
            out[i + j] = plain[i + j] ^ prev[j]
        prev = cblock
    return bytes(out)


def encrypt_block(block: bytes, rk: bytes, rounds: int = DEFAULT_ROUNDS) -> bytes:
    """Forward cipher, exact inverse of decrypt_block()."""
    if len(block) != 16:
        raise ValueError("block must be 16 bytes")
    # Invert the r=0 decryption step (no InvMixColumns there).
    state = bytes(SBOX[block[SHIFT[i]] ^ rk[SHIFT[i]]] for i in range(16))
    for r in range(1, rounds):
        mixed = bytearray(16)
        for col in range(0, 16, 4):
            for row in range(4):
                mixed[col + row] = (MUL2[state[col + row]]
                                    ^ MUL3[state[col + (row + 1) % 4]]
                                    ^ state[col + (row + 2) % 4]
                                    ^ state[col + (row + 3) % 4])
        state = bytes(SBOX[mixed[SHIFT[i]] ^ rk[16 * r + SHIFT[i]]]
                      for i in range(16))
    return bytes(state[i] ^ rk[16 * rounds + i] for i in range(16))


def encode_cbc(data: bytes, iv: bytes, key: bytes,
               rounds: int = DEFAULT_ROUNDS) -> bytes:
    """Re-encrypt one UPD component; inverse of decode_cbc().

    Chaining uses the preceding *ciphertext* block, so this is necessarily
    serial: the next block cannot be produced before the current one exists.
    """
    if len(iv) != 16:
        raise ValueError("IV must be 16 bytes")
    if len(data) % 16:
        raise ValueError("plaintext length must be a multiple of 16")
    if rounds not in (5, 10):
        raise ValueError("only 5-round (Lumix) and 10-round (AES-128) are supported")
    rk = expand_key(key, rounds)
    out = bytearray(len(data))
    prev = iv
    for i in range(0, len(data), 16):
        block = bytes(data[i + j] ^ prev[j] for j in range(16))
        cblock = encrypt_block(block, rk, rounds)
        out[i:i + 16] = cblock
        prev = cblock
    return bytes(out)


# Known-answer vectors from flwrgirl/lumix-g9-firmware tools/decode_g9_v27.py
KNOWN_ANSWERS = (
    (10, "000102030405060708090a0b0c0d0e0f",
     "69c4e0d86a7b0430d8cdb78070b4c55a",
     "00112233445566778899aabbccddeeff"),
    (5, "350481b566d22d5b89dc46775e644622",
     "147069b0d8d7a35b439688d2b8e59278",
     "cd6a60a6c34c6893a76ad12db4d8bdf2"),
)


def selftest() -> dict:
    results = []
    for rounds, key_hex, cipher_hex, expected_hex in KNOWN_ANSWERS:
        got = decrypt_ecb(bytes.fromhex(cipher_hex), bytes.fromhex(key_hex), rounds)
        ok = got.hex() == expected_hex
        results.append({"rounds": rounds, "ok": ok, "got": got.hex(),
                        "expected": expected_hex})
        if not ok:
            raise AssertionError(f"AES-{rounds} known-answer vector failed")
    return {"vectors": results, "all_ok": True}
