#!/usr/bin/env python3
"""Replace a few files inside an existing PSARC without unpacking it.

    psarc_patch.py TEMPLATE.psarc INDIR OUT.psarc

Every entry of TEMPLATE whose path exists under INDIR gets the new body
(compressed like tools/psarc.py does); every other entry is copied as its
raw stored blocks, so memory use stays small and untouched files stay
byte-identical. Entry order, names, flags and block size come from TEMPLATE.
Entries that shared one block run in TEMPLATE keep sharing it.
"""
import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import psarc as P  # noqa: E402


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    template, indir, outpath = argv
    t = P.Psarc(template)
    bs, w = t.block_size, t.block_width
    names = [e.name for e in t.entries[1:]]
    manifest = "\n".join(names).encode("utf-8")
    # plan: for each entry, either ("new", bytes) or ("raw", template entry)
    plan = [("raw", t.entries[0])]  # names are unchanged: keep the manifest as stored
    replaced = []
    for e, n in zip(t.entries[1:], names):
        rel = n.lstrip("/").replace("\\", "/")
        src = os.path.join(indir, *rel.split("/"))
        if os.path.isfile(src):
            plan.append(("new", open(src, "rb").read()))
            replaced.append(rel)
        else:
            plan.append(("raw", e))
    # first pass: block table sizes and runs (store new bodies compressed in memory)
    block_table, runs, toc = [], [], []
    new_blocks = {}          # run index -> list of stored blocks
    raw_runs = {}            # template first_block -> run index
    for i, (kind, x) in enumerate(plan):
        if kind == "new":
            first = len(block_table)
            blocks = [P.compress_block(x[p:p + bs]) for p in range(0, len(x), bs)]
            for s in blocks:
                block_table.append(0 if len(s) == bs else len(s))
            run = len(runs)
            runs.append((first, len(blocks), "new", None))
            new_blocks[run] = blocks
            size = len(x)
            md5 = t.entries[0].md5 if i == 0 else P.name_md5(names[i - 1])
        else:
            e = x
            nb = (e.size + bs - 1) // bs
            if e.first_block in raw_runs and e.size > 0:
                run = raw_runs[e.first_block]
            else:
                first = len(block_table)
                for b in range(e.first_block, e.first_block + nb):
                    block_table.append(t.block_sizes[b])
                run = len(runs)
                runs.append((first, nb, "raw", e))
                raw_runs[e.first_block] = run
            size = e.size
            md5 = e.md5
        toc.append((md5, size, run))
    toc_length = P.HEADER_SIZE + 30 * len(toc) + w * len(block_table)
    offs = []
    off = toc_length
    for first, nb, kind, e in runs:
        offs.append(off)
        for b in range(first, first + nb):
            v = block_table[b]
            off += bs if v == 0 else v
    with open(outpath, "wb") as o:
        o.write(b"PSAR" + struct.pack(">HH", t.major, t.minor) + b"zlib" +
                struct.pack(">IIIII", toc_length, 30, len(toc), bs, t.flags))
        for md5, size, run in toc:
            o.write(md5 + struct.pack(">I", runs[run][0]) + size.to_bytes(5, "big") + offs[run].to_bytes(5, "big"))
        for v in block_table:
            o.write(v.to_bytes(w, "big"))
        for ri, (first, nb, kind, e) in enumerate(runs):
            if kind == "new":
                for s in new_blocks[ri]:
                    o.write(s)
            else:
                t.f.seek(e.offset)
                total = sum(t.stored_len(b) for b in range(e.first_block, e.first_block + nb))
                left = total
                while left:
                    chunk = t.f.read(min(left, 1 << 22))
                    o.write(chunk)
                    left -= len(chunk)
    t.close()
    print("wrote %s: %d entries, %d replaced, %d bytes" % (outpath, len(toc) - 1, len(replaced), off))
    for r in replaced:
        print("  replaced", r)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
