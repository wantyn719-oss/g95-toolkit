"""Pure-Python LZO1X decompressor (raw block format, as used by squashfs).

Translated from the Linux kernel lib/lzo/lzo1x_decompress_safe.c (GPL-2.0),
kept minimal and bounds-checked. Only used offline to unpack rootfs images.
"""


class LzoError(Exception):
    pass


def decompress(src: bytes, outsize: int | None = None) -> bytes:
    n = len(src)
    if n < 3:
        raise LzoError("input too short")
    ip = 0
    op = bytearray()
    bitstream_version = 0
    if n >= 5 and src[0] == 17:
        bitstream_version = src[1]
        ip += 2

    def need_ip(k):
        if ip + k > n:
            raise LzoError(f"input overrun at {ip:#x} need {k}")

    def ensure_op(k):
        if outsize is not None and len(op) + k > outsize:
            raise LzoError(f"output overrun at {len(op):#x} need {k}")

    def literals(t):
        nonlocal ip
        if t <= 0:
            return
        need_ip(t)
        ensure_op(t)
        op.extend(src[ip:ip + t])
        ip += t

    def match_copy(m_pos, t):
        if m_pos < 0:
            raise LzoError(f"lookbehind {m_pos}")
        ensure_op(t)
        # byte-wise copy handles overlap correctly
        for i in range(t):
            op.append(op[m_pos + i])

    next_lit = 0
    state = 0

    if src[ip] > 17:
        t = src[ip] - 17
        ip += 1
        if t < 4:
            literals(t)
            state = t
        else:
            literals(t)
            state = 4

    while True:
        need_ip(1)
        t = src[ip]
        ip += 1

        if t < 16:
            if state == 0:
                if t == 0:
                    count = 0
                    while True:
                        need_ip(1)
                        if src[ip] != 0:
                            break
                        ip += 1
                        count += 1
                    t = count * 255 + 15 + src[ip]
                    ip += 1
                t += 3
                literals(t)
                state = 4
                continue
            elif state != 4:
                next_lit = t & 3
                m_pos = len(op) - 1 - (t >> 2) - (src[ip] << 2)
                ip += 1
                match_copy(m_pos, 2)
                literals(next_lit)
                state = next_lit
                continue
            else:
                next_lit = t & 3
                m_pos = len(op) - (1 + 0x0800) - (t >> 2) - (src[ip] << 2)
                ip += 1
                t = 3
        elif t >= 64:
            next_lit = t & 3
            m_pos = len(op) - 1 - ((t >> 2) & 7) - (src[ip] << 3)
            ip += 1
            t = (t >> 5) + 1
        elif t >= 32:
            t = (t & 31) + 2
            if t == 2:
                count = 0
                while True:
                    need_ip(1)
                    if src[ip] != 0:
                        break
                    ip += 1
                    count += 1
                t += count * 255 + 31 + src[ip]
                ip += 1
            need_ip(2)
            v = src[ip] | (src[ip + 1] << 8)
            ip += 2
            next_lit = v & 3
            m_pos = len(op) - 1 - (v >> 2)
        else:
            need_ip(2)
            v = src[ip] | (src[ip + 1] << 8)
            if (v & 0xFFFC) == 0xFFFC and (t & 0xF8) == 0x18 and bitstream_version:
                need_ip(3)
                t = (t & 7) | (src[ip + 2] << 3)
                t += 4
                ensure_op(t)
                op.extend(b"\x00" * t)
                next_lit = v & 3
                ip += 3
                literals(next_lit)
                state = next_lit
                continue
            m_pos = len(op) - ((t & 8) << 11)
            t = (t & 7) + 2
            if t == 2:
                count = 0
                while True:
                    need_ip(1)
                    if src[ip] != 0:
                        break
                    ip += 1
                    count += 1
                t += count * 255 + 7 + src[ip]
                ip += 1
                need_ip(2)
                v = src[ip] | (src[ip + 1] << 8)
            ip += 2
            m_pos -= v >> 2
            next_lit = v & 3
            if m_pos == len(op):
                return bytes(op)
            m_pos -= 0x4000

        match_copy(m_pos, t)
        literals(next_lit)
        state = next_lit
