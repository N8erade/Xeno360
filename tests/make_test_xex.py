"""Builds a tiny, original Xbox 360 program and disc image for testing the launcher.

Nothing here comes from a game: it is a hand-written PowerPC loop wrapped in the
XEX2 and GDFX container layouts, unencrypted and uncompressed.
"""
import hashlib
import struct
import sys
from pathlib import Path

BASE = 0x82000000
CODE, PDATA = 0x1000, 0x2000


def words():
    # entry: calls sum(10), then returns to the kernel with the result in r3
    entry = [
        0x7C0802A6,  # mflr  r0
        0x90010008,  # stw   r0, 8(r1)
        0x9421FFA0,  # stwu  r1, -96(r1)
        0x3860000A,  # li    r3, 10
        0x48000015,  # bl    sum   (+0x14)
        0x38210060,  # addi  r1, r1, 96
        0x80010008,  # lwz   r0, 8(r1)
        0x7C0803A6,  # mtlr  r0
        0x4E800020,  # blr
    ]
    total = [
        0x7C6903A6,  # mtctr r3
        0x38800000,  # li    r4, 0
        0x7C841A14,  # add   r4, r4, r3
        0x3863FFFF,  # addi  r3, r3, -1
        0x4200FFF8,  # bdnz  -8
        0x7C832378,  # mr    r3, r4
        0x4E800020,  # blr
    ]
    return entry, total


def pe_image(BASE=BASE, first_call=None, table=False, processor=False, command=b"", view=False, tangled=False):
    entry, total = words()
    img = bytearray(0x10000)
    img[0:2] = b"MZ"
    struct.pack_into("<H", img, 2, 0x90)
    struct.pack_into("<I", img, 0x3C, 0x80)
    pe = 0x80
    img[pe:pe + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", img, pe + 4, 0x01F2, 2, 0, 0, 0, 224, 0x0100)
    opt = pe + 24
    struct.pack_into("<H", img, opt, 0x10B)
    struct.pack_into("<I", img, opt + 28, BASE)          # ImageBase
    struct.pack_into("<I", img, opt + 60, CODE)          # SizeOfHeaders
    struct.pack_into("<H", img, opt + 68, 14)            # Subsystem: Xbox
    struct.pack_into("<I", img, opt + 92, 16)            # NumberOfRvaAndSizes
    struct.pack_into("<II", img, opt + 96 + 3 * 8, PDATA, 16)
    sec = opt + 224
    for i, (name, rva, size, flags) in enumerate(
        [(b".text", CODE, 0x200, 0x60000020), (b".pdata", PDATA, 0x100, 0x40000040)]
    ):
        at = sec + i * 40
        img[at:at + len(name)] = name
        struct.pack_into("<IIII", img, at + 8, size, rva, size, rva)
        struct.pack_into("<I", img, at + 36, flags)
    code = entry + total
    struct.pack_into(f">{len(code)}I", img, CODE, *code)
    second = BASE + CODE + len(entry) * 4
    struct.pack_into(
        ">IIII", img, PDATA,
        BASE + CODE, 3 | (len(entry) << 8) | (1 << 30),
        second, 0 | (len(total) << 8) | (1 << 30),
    )
    # the bl above must land on `sum`
    offset = second - (BASE + CODE + 4 * 4)
    struct.pack_into(">I", img, CODE + 4 * 4, first_call or 0x48000001 | offset)
    if processor:
        # sum() is replaced by: read the processor number, and read from null unless it is 4
        check = [0x886D010C, 0x28030004, 0x41820008, 0x80600010, 0x4E800020]
        img[second - BASE:CODE + 0x200] = bytes(CODE + 0x200 - (second - BASE))
        struct.pack_into(">5I", img, second - BASE, *check)
        struct.pack_into(">I", img, PDATA + 12, (len(check) << 8) | (1 << 30))
    if command:
        # the entry passes a line of text to sum(), which reads from null when the text starts with "d"
        img[0x3000:0x3000 + len(command) + 1] = command + b"\0"
        check = [0x88640000, 0x28030064, 0x40820008, 0x80600010, 0x4E800020]
        img[second - BASE:CODE + 0x200] = bytes(CODE + 0x200 - (second - BASE))
        struct.pack_into(">5I", img, second - BASE, *check)
        struct.pack_into(">I", img, PDATA + 12, (len(check) << 8) | (1 << 30))
        bridge = CODE + 0x100                                              # addi r4, r4, 0x3000 ; b sum
        struct.pack_into(">2I", img, bridge, 0x38843000, 0x48000000 | ((second - BASE - bridge - 4) & 0x3FFFFFC))
        struct.pack_into(">2I", img, CODE + 12, 0x3C808200, 0x48000001 | (bridge - CODE - 16))
        struct.pack_into("<H", img, pe + 6, 3)
        img[sec + 80:sec + 86] = b".rdata"
        struct.pack_into("<IIII", img, sec + 88, 0x100, 0x3000, 0x100, 0x3000)
        struct.pack_into("<I", img, sec + 116, 0x40000040)
    if table:
        # sum() is replaced by: jump to TABLE[0], where the target returns a small number
        at, target = second - BASE, second - BASE + 0x18
        jump = [0x3D608200, 0x546A103A, 0x392B3000, 0x7D0A482E, 0x7D0903A6, 0x4E800420]
        img[at:CODE + 0x200] = bytes(CODE + 0x200 - at)
        struct.pack_into(">6I", img, at, *jump)
        struct.pack_into(">2I", img, target, 0x3860000C, 0x4E800020)     # li r3, 12 ; blr
        struct.pack_into(">I", img, CODE + 3 * 4, 0x38600000)            # the index: li r3, 0
        struct.pack_into(">2I", img, 0x3000, BASE + target, 0)
        struct.pack_into(">I", img, PDATA + 12, (len(jump) << 8) | (1 << 30))
        struct.pack_into("<H", img, pe + 6, 3)
        img[sec + 80:sec + 86] = b".rdata"
        struct.pack_into("<IIII", img, sec + 88, 0x100, 0x3000, 0x100, 0x3000)
        struct.pack_into("<I", img, sec + 116, 0x40000040)
    if view:
        _view_program(img, BASE, pe, opt, sec)
    if tangled:
        _tangled_program(img, BASE, pe, opt, sec)
    return bytes(img)


def _d(op, a, b, value):
    return op << 26 | a << 21 | b << 16 | value & 0xFFFF


def _mr(to, source):
    return 31 << 26 | source << 21 | to << 16 | source << 11 | 444 << 1


def _tangled_program(img, BASE, pe, opt, sec):
    """Code that goes into the middle of other functions in every way there is. It reads from null when a sum is wrong."""
    first, second, third, fourth = CODE + 0x80, CODE + 0xA0, CODE + 0xC0, CODE + 0xE0
    middle, last, table = second + 8, second + 16, 0x3000

    def go(at, to, call=0):
        return 18 << 26 | (to - at) & 0x3FFFFFC | call

    main = [0x7C0802A6, 0x90010008, _d(37, 1, 1, -96), _d(14, 3, 0, 3), 0x7C6903A6, _d(14, 3, 0, 0)]       # ctr = 3, r3 = 0
    main.append(go(CODE + 4 * len(main), first, 1))                       # 0 + 1 + 10
    main.append(_d(11, 24, 3, 11))
    main.append(go(CODE + 4 * len(main), third, 1))                       # + 10
    main.append(_d(14, 4, 0, 1))
    main.append(go(CODE + 4 * len(main), fourth, 1))                      # + 200
    main += [_d(15, 11, 0, BASE >> 16), _d(32, 11, 11, table + 16), 0x7D6903A6, 0x4E800421,              # + 1000
             _d(11, 24, 3, 1221), 0x419A0008, _d(32, 3, 0, 16), _d(14, 1, 1, 96), _d(32, 0, 1, 8), 0x7C0803A6, 0x4E800020]
    parts = {CODE: main,
             first: [_d(14, 3, 3, 1), 0x42000000 | (middle - first - 4) & 0xFFFC, 0x4E800020],            # bdnz into another function
             second: [_d(14, 3, 0, 100), 0x48000004, _d(14, 3, 3, 10), 0x4E800020, _d(14, 3, 3, 1000), 0x4E800020],
             third: [0x419A0000 | (middle - third) & 0xFFFC, 0x4E800020],                                 # beq into another function
             fourth: [_d(15, 11, 0, BASE >> 16), 0x548A103A, _d(14, 9, 11, table), 0x7D0A482E, 0x7D0903A6, 0x4E800420,
                      _d(14, 3, 3, 100), 0x4E800020, _d(14, 3, 3, 200), 0x4E800020]}                      # a table the wrong way round
    img[CODE:CODE + 0x200] = bytes(0x200)
    for number, (at, code) in enumerate(parts.items()):
        struct.pack_into(f">{len(code)}I", img, at, *code)
        struct.pack_into(">II", img, PDATA + number * 8, BASE + at, len(code) << 8 | 1 << 30)
    struct.pack_into("<I", img, opt + 96 + 3 * 8 + 4, 8 * len(parts))
    struct.pack_into(">2I", img, table, BASE + fourth + 24, BASE + fourth + 32)
    struct.pack_into(">I", img, table + 16, BASE + last)                  # only the data knows this place
    struct.pack_into("<H", img, pe + 6, 3)
    img[sec + 80:sec + 86] = b".rdata"
    struct.pack_into("<IIII", img, sec + 88, 0x100, 0x3000, 0x100, 0x3000)
    struct.pack_into("<I", img, sec + 116, 0x40000040)


def _view_program(img, BASE, pe, opt, sec):
    """A program that asks for the player's view in a loop, in the shape Call of Duty games have."""
    at_view, at_step = CODE + 0x40, CODE + 0x100
    main = [0x7C0802A6, 0x90010008, _d(37, 1, 1, -96), _d(15, 3, 0, BASE >> 16), _d(14, 3, 3, 0x3000), _d(14, 4, 1, 32),
            0x48000001 | (at_view - CODE - 24), 0x4BFFFFF0, 0x4E800020]
    view = [0x7D8802A6, _d(36, 12, 1, -8), _d(36, 31, 1, -12), _d(36, 30, 1, -16), _d(36, 29, 1, -20), _d(37, 1, 1, -112),
            _mr(31, 3), _mr(30, 4), _d(15, 11, 0, BASE >> 16), _d(14, 29, 11, 0x3100), _d(48, 0, 31, 4), _d(52, 0, 30, 0),
            _d(48, 13, 31, 16), _d(52, 13, 30, 4), _d(32, 11, 31, 40), _d(7, 10, 11, 512),
            31 << 26 | 9 << 21 | 10 << 16 | 29 << 11 | 87 << 1, _d(10, 24, 9, 0), 0x419A0000 | 4 * 13]
    for _ in range(4):
        view += [_mr(4, 30), _mr(3, 31)]
        view.append(0x48000001 | ((at_step - at_view - 4 * len(view)) & 0x3FFFFFC))
    view += [_d(14, 1, 1, 112), _d(32, 12, 1, -8), 0x7D8803A6, _d(32, 31, 1, -12), _d(32, 30, 1, -16), _d(32, 29, 1, -20), 0x4E800020]
    step = [_d(15, 11, 0, BASE >> 16), _d(14, 11, 11, 0x3100), _d(48, 5, 11, 96), _d(48, 0, 11, 108), _d(52, 0, 11, 108),
            _d(48, 1, 11, 112), _d(52, 1, 11, 112), 0x4E800020]
    img[CODE:CODE + 0x200] = bytes(0x200)
    for number, (at, code) in enumerate(((CODE, main), (at_view, view), (at_step, step))):
        struct.pack_into(f">{len(code)}I", img, at, *code)
        struct.pack_into(">II", img, PDATA + number * 8, BASE + at, len(code) << 8 | 1 << 30)
    struct.pack_into("<I", img, opt + 96 + 3 * 8 + 4, 24)
    struct.pack_into(">ff", img, 0x3004, 10.0, 0.0)          # the input: pitch at +4, yaw at +16, player at +40
    struct.pack_into(">f", img, 0x3010, 20.0)
    img[0x3100] = 1                                          # aim assist is on
    struct.pack_into(">f", img, 0x3100 + 96, 0.5)            # half the usual field of view
    struct.pack_into("<H", img, pe + 6, 3)
    img[sec + 80:sec + 85] = b".data"
    struct.pack_into("<IIII", img, sec + 88, 0x400, 0x3000, 0x400, 0x3000)
    struct.pack_into("<I", img, sec + 116, 0xC0000040)


def xexp(base, target_version=0):
    """A title update for `base`. It doubles what sum() adds in each round, and changes the section digest."""
    security = struct.unpack_from(">I", base, 0x10)[0]
    header_size = struct.unpack_from(">I", base, 8)[0]
    image_size = struct.unpack_from(">I", base, security + 4)[0]
    add = CODE + 9 * 4 + 8                                   # add r4, r4, r3, copied over the countdown behind it
    record = struct.Struct(">IIHH")
    body = bytes(24) + record.pack(add, add + 4, 4, 1) + bytes(12)
    descriptor = bytearray(0x4C + 24)
    struct.pack_into(">III", descriptor, 0, len(descriptor), target_version, 0)
    descriptor[0xC:0x20] = hashlib.sha1(base[security + 8:security + 0x108]).digest()
    descriptor[0x20:0x30] = bytes.fromhex("78b994d35eb2c984ab4aa7d54fd7ccd2")    # stands for an all-zero image key
    struct.pack_into(">I", descriptor, 0x30, header_size)
    struct.pack_into(">I", descriptor, 0x44, image_size)
    record.pack_into(descriptor, 0x4C, 0, security + 0x114, 20, 1)
    fmt = struct.pack(">IHHII", 36, 0, 3, 0x8000, len(body)) + hashlib.sha1(body).digest()
    at = next(i for i in range(0x18, len(base), 8) if struct.unpack_from(">I", base, i)[0] == 0x00040006)
    execution = bytearray(base[struct.unpack_from(">I", base, at + 4)[0]:][:0x18])
    struct.pack_into(">I", execution, 4, target_version)
    head = bytearray(0x18 + 3 * 8)
    struct.pack_into(">II", head, 0, 0x58455832, 0x40)
    struct.pack_into(">I", head, 0x14, 3)
    for i, (key, value) in enumerate(((0x3FF, fmt), (0x5FF, bytes(descriptor)), (0x40006, bytes(execution)))):
        struct.pack_into(">II", head, 0x18 + i * 8, key, len(head))
        head += value
    struct.pack_into(">I", head, 0x10, len(head))
    head += base[security:security + 0x184 + 0x18]
    struct.pack_into(">I", head, 8, len(head))
    return bytes(head) + body


def package(files, kind, title_id, name, media=0, version=0, rights=0xFFFFFFFF, magic=b"LIVE"):
    """An STFS package with every file in its root folder, for fewer than 170 blocks."""
    size, start = 0x1000, 0xB000
    head = bytearray(start)
    head[:4] = magic
    if rights:
        struct.pack_into(">QII", head, 0x22C, 0xFFFFFFFFFFFFFFFF, rights, 1)
    struct.pack_into(">II", head, 0x340, 0xAD0E, kind)
    struct.pack_into(">I", head, 0x348, 2)
    struct.pack_into(">4I", head, 0x354, media, version, 0, title_id)
    head[0x411:0x411 + 2 * len(name)] = name.encode("utf-16-be")
    table, blocks, links = bytearray(size), [None], {0: 0xFFFFFF}
    for index, (path, data) in enumerate(files):
        first, count = len(blocks), (len(data) + size - 1) // size
        for i in range(count):
            links[first + i] = first + i + 1 if i + 1 < count else 0xFFFFFF
            blocks.append(data[i * size:(i + 1) * size].ljust(size, b"\0"))
        entry = (path.encode().ljust(40, b"\0") + bytes([len(path)]) + count.to_bytes(3, "little") * 2
                 + first.to_bytes(3, "little") + struct.pack(">HI", 0xFFFF, len(data)) + bytes(8))
        table[index * 64:index * 64 + 64] = entry
    blocks[0] = bytes(table)
    struct.pack_into("<BBBH", head, 0x379, 0x24, 0, 1, 1)
    struct.pack_into(">I", head, 0x379 + 28, len(blocks))
    hashes = bytearray(size)
    for number, block in enumerate(blocks):
        hashes[number * 24:number * 24 + 24] = hashlib.sha1(block).digest() + struct.pack(">I", 0x80000000 | links[number])
    return bytes(head) + bytes(hashes) + b"".join(blocks)


def xex(title_id=0x54455354, base=BASE, first_call=None, dll=False, digest=bytes(20), media=0, version=0, table=False, processor=False, command=b"", view=False, tangled=False):
    BASE = base
    image = pe_image(base, first_call, table, processor, command, view, tangled)
    fmt = struct.pack(">IHH", 8, 0, 0)
    execinfo = bytearray(0x18)
    struct.pack_into(">II", execinfo, 0, media, version)
    struct.pack_into(">I", execinfo, 0xC, title_id)
    entries = [(0x000003FF, fmt), (0x00010100, BASE + CODE), (0x00040006, bytes(execinfo))]
    head = bytearray(0x18 + len(entries) * 8)
    struct.pack_into(">II", head, 0, 0x58455832, 8 if dll else 1)
    struct.pack_into(">I", head, 0x14, len(entries))
    for i, (key, val) in enumerate(entries):
        if isinstance(val, bytes):
            struct.pack_into(">II", head, 0x18 + i * 8, key, len(head))
            head += val
        else:
            struct.pack_into(">II", head, 0x18 + i * 8, key, val)
    sec = len(head)
    struct.pack_into(">I", head, 0x10, sec)
    head += bytes(0x184 + 0x18)
    struct.pack_into(">I", head, sec + 4, 0x10000)
    struct.pack_into(">I", head, sec + 0x110, BASE)
    head[sec + 0x114:sec + 0x128] = digest
    struct.pack_into(">II", head, sec + 0x180, 1, (1 << 4) | (2 if view else 1))       # writable or code
    struct.pack_into(">I", head, 8, len(head))
    return bytes(head) + image


def gdfx(files):
    """Disc image with every file in the root folder."""
    sector = 0x800
    table, offsets = bytearray(), []
    for name, data in files:
        offsets.append(len(table))
        table += bytes((14 + len(name) + 3) & ~3)
    img = bytearray(sector * 34)
    img[32 * sector:32 * sector + 20] = b"MICROSOFT*XBOX*MEDIA"
    struct.pack_into("<II", img, 32 * sector + 20, 33, sector)
    for i, (name, data) in enumerate(files):
        at = 33 * sector + offsets[i]
        right = offsets[i + 1] // 4 if i + 1 < len(files) else 0
        struct.pack_into("<HHIIBB", img, at, 0, right, len(img) // sector, len(data), 0x80, len(name))
        img[at + 14:at + 14 + len(name)] = name.encode()
        img += data + bytes(-len(data) % sector)
    return bytes(img)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "folder").mkdir(exist_ok=True)
    (out / "folder" / "default.xex").write_bytes(xex())
    (out / "disc.iso").write_bytes(gdfx([("default.xex", xex()), ("readme.txt", b"hello")]))
