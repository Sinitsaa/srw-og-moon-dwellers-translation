#!/usr/bin/env python3
"""Inventory and patch the Japanese strings inside the decrypted EBOOT.elf.

The EBOOT is a big-endian ELF64 (PPC64, PS3). Strings live in the data
segments as NUL-terminated UTF-8. The PS3 ABI uses 32-bit pointers, so data
tables reference a string by its 32-bit virtual address stored as a
big-endian u32; code references it through lis/addi (or lis/ori) pairs.

Commands:
  extract EBOOT.elf OUT.json      every Japanese/full-width string with
                                  address, file offset, byte budget (the
                                  original NUL-terminated length) and the
                                  number of u32 data references found
  build   EBOOT.elf IN.json OUT.elf
                                  a translation that fits the original
                                  bytes is written in place; a longer one is
                                  moved to a new read-only segment and its
                                  pointers are rewritten, if the string is
                                  "movable" (see analyze()); otherwise it is
                                  skipped and the Japanese stays
  mark    EBOOT.elf IN.json       set "movable": true/false on every entry
                                  (fitcheck and translate_batch use it)
  movable EBOOT.elf IN.json       print why each string can or cannot move
  dump    EBOOT.elf               print the strings
  roundtrip EBOOT.elf             extract + build with no changes, compare
"""
import json
import re
import struct
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

JP = re.compile(r"[぀-ヿ一-鿿！-～　-〿]")
# ASCII plus the UTF-8 encodings of kana/CJK/full-width/general punctuation
STR = re.compile(
    rb"(?:[\x20-\x7e]|\xe3[\x80-\x83][\x80-\xbf]|[\xe4-\xe9][\x80-\xbf][\x80-\xbf]"
    rb"|\xef[\xbc-\xbf][\x80-\xbf]|\xe2[\x80-\xbf][\x80-\xbf]|\xc2[\xa0-\xbf]|\xc3[\x80-\xbf]"
    rb"|\n|\t){1,}\0")


def segments(elf):
    """Yield (vaddr, file_offset, filesz, flags) for PT_LOAD headers."""
    if elf[:4] != b"\x7fELF" or elf[4] != 2 or elf[5] != 2:
        raise ValueError("not a big-endian ELF64")
    phoff = struct.unpack_from(">Q", elf, 0x20)[0]
    phentsize, phnum = struct.unpack_from(">HH", elf, 0x36)
    for i in range(phnum):
        p = phoff + i * phentsize
        p_type, p_flags = struct.unpack_from(">II", elf, p)
        p_offset, p_vaddr, _p_paddr, p_filesz = struct.unpack_from(">QQQQ", elf, p + 8)
        if p_type == 1:
            yield p_vaddr, p_offset, p_filesz, p_flags


def exec_ranges(elf):
    """File ranges of the executable sections (SHF_EXECINSTR). The first
    PT_LOAD segment holds code and read-only data together, so segment flags
    cannot tell them apart; section headers can."""
    shoff = struct.unpack_from(">Q", elf, 0x28)[0]
    shentsize, shnum = struct.unpack_from(">HH", elf, 0x3A)
    out = []
    for i in range(shnum if shoff else 0):
        _, sh_type, flags, _, off, size = struct.unpack_from(">IIQQQQ", elf, shoff + i * shentsize)
        if flags & 4 and sh_type != 8:          # executable, not NOBITS
            out.append((off, off + size))
    return out


def in_code(ranges, off):
    return any(a <= off < b for a, b in ranges)


def off_to_va(segs, off):
    for va, fo, sz, _ in segs:
        if fo <= off < fo + sz:
            return va + (off - fo)
    return None


def find_strings(elf):
    segs = list(segments(elf))
    code = exec_ranges(elf)
    out = []
    for m in STR.finditer(elf):
        raw = m.group()[:-1]
        try:
            s = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        # Two Japanese code points, or one plus a NUL right before: filters
        # the random 3-byte sequences that code segments throw up.
        if len(JP.findall(s)) < 2 and not (m.start() > 0 and elf[m.start() - 1] == 0 and JP.search(s)):
            continue
        # Must start right after a NUL (or at a 4-byte boundary) to avoid
        # catching the tail of a longer non-Japanese string.
        start = m.start()
        if start > 0 and elf[start - 1] != 0 and start % 4:
            continue
        va = off_to_va(segs, start)
        if va is None:
            continue
        e = {"offset": start, "va": va, "jp": s, "budget": len(raw)}
        if in_code(code, start):
            # Instruction bytes that happen to decode as kanji. Kept in the
            # list so ids stay stable (hydrate.py matches by id), but marked
            # keep, and build() refuses to write inside code.
            e["keep"] = True
            e["note"] = "false hit inside .text (instruction bytes); never patch"
        out.append(e)
    return out


def count_refs(elf, strings):
    """Count big-endian u32 occurrences of each string's 32-bit address."""
    # Build a map from the u32 pattern to indices; scan the file once.
    want = {}
    for i, e in enumerate(strings):
        want.setdefault(struct.pack(">I", e["va"] & 0xFFFFFFFF), []).append(i)
    for e in strings:
        e["data_refs"] = 0
    for i in range(0, len(elf) - 3):
        hit = want.get(elf[i:i + 4])
        if hit:
            for k in hit:
                strings[k]["data_refs"] += 1
    return strings


# ---- relocation (strings longer than their original bytes) -------------
#
# A string may move only when every way the game reaches it is known and can
# be rewritten:
#   - it is a literal in a read-only data section (not a char[] field inside
#     a writable struct: a pointer to such a struct would then point at text);
#   - at least one aligned big-endian u32 in a data section holds its address,
#     and no u32 points into its middle (shared tails);
#   - no code builds its address with lis/addi or lis/ori;
#   - no code loads it from the TOC and then adds an offset to the address or
#     reads beyond its end (a section-anchor style access to a neighbour).
# The original bytes of a moved string are left untouched, so any access we
# missed still reads valid (Japanese) text instead of garbage.

RELOC_ALIGN = 16


def sections(elf):
    """(index, file_off, file_end, vaddr, flags) of allocated PROGBITS sections."""
    shoff = struct.unpack_from(">Q", elf, 0x28)[0]
    shentsize, shnum = struct.unpack_from(">HH", elf, 0x3A)
    out = []
    for i in range(shnum if shoff else 0):
        _, sh_type, flags, addr, off, size = struct.unpack_from(">IIQQQQ", elf, shoff + i * shentsize)
        if sh_type == 1 and flags & 2 and size:
            out.append((i, off, off + size, addr, flags))
    return out


def _sext(x):
    return x - 0x10000 if x & 0x8000 else x


def analyze(elf, strings):
    """Return ({id: [file offsets of pointer slots]}, {id: reason}) where the
    second map holds the reason a string cannot move (absent = movable)."""
    import bisect
    secs = sections(elf)
    data = [s for s in secs if not s[4] & 4]
    code = [s for s in secs if s[4] & 4]
    rng = sorted((e["va"], e["va"] + e["budget"] + 1, e["id"]) for e in strings)
    starts = [r[0] for r in rng]
    lo, hi = rng[0][0], rng[-1][1]

    def owner(v):
        k = bisect.bisect_right(starts, v) - 1
        if k >= 0 and v < rng[k][1]:
            return rng[k][2], v - rng[k][0]
        return None

    refs, why = {}, {}
    for _, a, b, _, _ in data:
        for o in range((a + 3) & ~3, b - 3, 4):
            v = struct.unpack_from(">I", elf, o)[0]
            if lo <= v < hi:
                h = owner(v)
                if h and h[1] == 0:
                    refs.setdefault(h[0], []).append(o)
                elif h:
                    why.setdefault(h[0], "a pointer into its middle (+%d)" % h[1])
    # code: lis/addi, lis/ori, and TOC loads followed by offset arithmetic
    seg = list(segments(elf))
    entry = struct.unpack_from(">Q", elf, 0x18)[0]
    eo = next(fo + entry - va for va, fo, sz, _ in seg if va <= entry < va + sz)
    toc = struct.unpack_from(">I", elf, eo + 4)[0]
    slot = {}
    for sid, offs in refs.items():
        for o in offs:
            va = off_to_va(seg, o)
            if va is not None:
                slot[va] = sid
    budget = {e["id"]: e["budget"] for e in strings}
    for _, a, b, _, _ in code:
        for o in range(a, b, 4):
            w = struct.unpack_from(">I", elf, o)[0]
            op, rd, ra = w >> 26, (w >> 21) & 31, (w >> 16) & 31
            if op == 15 and ra == 0:                       # lis rD,hi
                hi16 = w & 0xFFFF
                for j in range(1, 40):
                    if o + 4 * j >= b:
                        break
                    w2 = struct.unpack_from(">I", elf, o + 4 * j)[0]
                    op2 = w2 >> 26
                    if op2 == 14 and (w2 >> 16) & 31 == rd:
                        v = ((hi16 << 16) + _sext(w2 & 0xFFFF)) & 0xFFFFFFFF
                    elif op2 == 24 and (w2 >> 21) & 31 == rd:
                        v = (hi16 << 16) | (w2 & 0xFFFF)
                    else:
                        v = None
                    if v is not None and lo <= v < hi and owner(v):
                        why.setdefault(owner(v)[0], "code builds its address (lis/addi)")
                    if op2 in (18, 19):
                        break
            elif op == 32 and ra == 2 and toc + _sext(w & 0xFFFF) in slot:   # lwz rD,d(r2)
                sid = slot[toc + _sext(w & 0xFFFF)]
                for j in range(1, 24):
                    if o + 4 * j >= b:
                        break
                    w2 = struct.unpack_from(">I", elf, o + 4 * j)[0]
                    op2, t2, a2, d2 = w2 >> 26, (w2 >> 21) & 31, (w2 >> 16) & 31, _sext(w2 & 0xFFFF)
                    if op2 == 14 and a2 == rd and d2:
                        why.setdefault(sid, "code adds %d to its address" % d2)
                    if op2 in (32, 34, 40, 48, 50) and a2 == rd and d2 > budget[sid]:
                        why.setdefault(sid, "code reads %d bytes past its start" % d2)
                    if op2 in (18, 19):
                        break
                    if t2 == rd and op2 not in (36, 37, 38, 44, 45, 47, 62):
                        break
    sec_of = lambda off: next((s for s in secs if s[1] <= off < s[2]), None)
    for e in strings:
        i = e["id"]
        sc = sec_of(e["offset"])
        if e.get("keep"):
            why.setdefault(i, "kept Japanese")
        elif sc is None or sc[4] & 4:
            why.setdefault(i, "inside code")
        elif sc[4] & 1:
            why.setdefault(i, "in writable data (a field inside a struct)")
        elif not refs.get(i):
            why.setdefault(i, "no pointer to it found")
    return refs, why


def add_segment(elf, blob):
    """Append blob as a new read-only PT_LOAD segment, reusing the first empty
    PT_LOAD program header. Returns (elf, vaddr)."""
    phoff = struct.unpack_from(">Q", elf, 0x20)[0]
    phentsize, phnum = struct.unpack_from(">HH", elf, 0x36)
    free, end_va = None, 0
    for i in range(phnum):
        p = phoff + i * phentsize
        p_type = struct.unpack_from(">I", elf, p)[0]
        _off, va, _pa, fs, ms = struct.unpack_from(">QQQQQ", elf, p + 8)
        if p_type == 1 and ms:
            end_va = max(end_va, va + ms)
        elif p_type == 1 and free is None:
            free = p
    if free is None:
        raise ValueError("no empty PT_LOAD header to reuse")
    va = (end_va + 0xFFFF) & ~0xFFFF
    off = (len(elf) + 0xFFFF) & ~0xFFFF
    elf = elf + bytes(off - len(elf)) + blob
    # p_type LOAD, p_flags PPU-R | SPU-R (like segment 0 without X)
    struct.pack_into(">IIQQQQQQ", elf, free, 1, 0x00400004, off, va, va, len(blob), len(blob), 0x10000)
    return elf, va


def extract(path):
    elf = open(path, "rb").read()
    strings = count_refs(elf, find_strings(elf))
    # Drop unreferenced single-character hits outside the main data region.
    strings = [e for e in strings if e["data_refs"] or len(JP.findall(e["jp"])) >= 2]
    for i, e in enumerate(strings):
        e["id"] = i
        e["en"] = ""
    return {"file": "EBOOT.elf", "format": "ELF", "strings": strings}


def build(path, ws, out_path):
    elf = bytearray(open(path, "rb").read())
    code = exec_ranges(bytes(elf))
    refs, why = analyze(bytes(elf), ws["strings"])
    changed = moved = 0
    pool, blob, pending = {}, bytearray(), []
    for e in ws["strings"]:
        en = e.get("en", "")
        if not en or e.get("keep"):
            continue
        if in_code(code, e["offset"]):
            # Writing here corrupts instructions (MD: five '*' replacements
            # crashed the game at the first enemy phase).
            raise ValueError("string %d at 0x%X is inside an executable section" % (e["id"], e["offset"]))
        off = e["offset"]
        if elf[off:off + e["budget"]] != e["jp"].encode("utf-8"):
            raise ValueError("string %d: original bytes do not match at 0x%X" % (e["id"], off))
        b = en.encode("utf-8")
        if len(b) <= e["budget"]:
            elf[off:off + e["budget"] + 1] = b + bytes(e["budget"] + 1 - len(b))
            changed += 1
            continue
        if e["id"] in why:
            # Too long and cannot move: keep the Japanese so the build still
            # works, and say so (fitcheck reports these as "bytes").
            print("skipped string %d: %d bytes > budget %d, cannot move (%s): %r"
                  % (e["id"], len(b), e["budget"], why[e["id"]], en))
            continue
        if b not in pool:
            pool[b] = len(blob)
            blob += b + b"\0"
            blob += bytes(-len(blob) % RELOC_ALIGN)
        pending.append((e["id"], pool[b]))
    if pending:
        elf, base = add_segment(elf, bytes(blob))
        for sid, rel in pending:
            for o in refs[sid]:
                struct.pack_into(">I", elf, o, base + rel)
            moved += 1
        print("moved %d strings (%d bytes) to a new segment at 0x%08X" % (moved, len(blob), base))
    open(out_path, "wb").write(bytes(elf))
    return changed + moved


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "extract":
        ws = extract(argv[2])
        with open(argv[3], "w", encoding="utf-8", newline="\n") as f:
            json.dump(ws, f, ensure_ascii=False, indent=1)
        refs = sum(1 for e in ws["strings"] if e["data_refs"])
        print("%d strings, %d with at least one data reference" % (len(ws["strings"]), refs))
    elif cmd == "build":
        ws = json.load(open(argv[3], encoding="utf-8"))
        n = build(argv[2], ws, argv[4])
        print("wrote %s, %d strings replaced" % (argv[4], n))
    elif cmd in ("mark", "movable"):
        ws = json.load(open(argv[3], encoding="utf-8"))
        _, why = analyze(open(argv[2], "rb").read(), ws["strings"])
        if cmd == "movable":
            for e in ws["strings"]:
                if not e.get("keep"):
                    print("%5d %-8s %s" % (e["id"], "movable" if e["id"] not in why else "fixed", why.get(e["id"], "")))
            return 0
        for e in ws["strings"]:
            e["movable"] = e["id"] not in why
        with open(argv[3], "w", encoding="utf-8", newline="\n") as f:
            json.dump(ws, f, ensure_ascii=False, indent=1)
        print("%d of %d strings movable" % (sum(e["movable"] for e in ws["strings"]), len(ws["strings"])))
    elif cmd == "dump":
        for e in extract(argv[2])["strings"]:
            print("%08X va=%08X refs=%d len=%3d %s" % (e["offset"], e["va"], e["data_refs"], e["budget"], e["jp"][:70]))
    elif cmd == "roundtrip":
        ws = extract(argv[2])
        tmp = argv[2] + ".rt"
        build(argv[2], ws, tmp)
        same = open(tmp, "rb").read() == open(argv[2], "rb").read()
        print("roundtrip:", "identical" if same else "DIFFERS", "(%d strings)" % len(ws["strings"]))
        return 0 if same else 1
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
