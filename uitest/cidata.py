#!/usr/bin/env python3
"""Pure-Python ISO9660 NoCloud ('cidata') seed image generator.

Allows creating cloud-init seed disks on Windows, macOS, and Linux without
requiring ``cloud-localds``, ``genisoimage``, or ``mkisofs``.
"""
import struct
from pathlib import Path

SECTOR = 2048


def _both16(val: int) -> bytes:
    return struct.pack("<H", val) + struct.pack(">H", val)


def _both32(val: int) -> bytes:
    return struct.pack("<I", val) + struct.pack(">I", val)


def _dir_record(ident: bytes, lba: int, size: int, is_dir: bool) -> bytes:
    # ISO9660 directory record (ECMA-119 §9.1) + Rock Ridge NM entry so Linux
    # cloud-init sees lowercase 'user-data' and 'meta-data' directly.
    flags = 0x02 if is_dir else 0x00
    date = bytes([126, 1, 1, 0, 0, 0, 0])  # 2026-01-01 00:00:00 UTC
    if is_dir:
        iso_name = ident
        su = b""
    else:
        iso_name = ident.upper().replace(b"-", b"_") + b";1"
        # Rock Ridge NM (Alternate Name) system use field: 'NM', len, ver=1, flags=0, name
        su = b"NM" + bytes([5 + len(ident), 1, 0]) + ident
    pad = b"\x00" if (len(iso_name) % 2 == 0) else b""
    rec_len = 33 + len(iso_name) + len(pad) + len(su)
    if rec_len % 2:
        su += b"\x00"
        rec_len += 1
    body = (
        bytes([rec_len, 0])
        + _both32(lba)
        + _both32(size)
        + date
        + bytes([flags, 0, 0])
        + _both16(1)
        + bytes([len(iso_name)])
        + iso_name
        + pad
        + su
    )
    assert len(body) == rec_len
    return body


def write_nocloud_iso(out_path, user_data: bytes, meta_data: bytes) -> None:
    """Write a minimal ISO9660 + Rock Ridge 'cidata' image containing user-data and meta-data."""
    # Layout:
    #   Sectors 0..15 : system area (zeros)
    #   Sector  16    : Primary Volume Descriptor (volume_id = "cidata")
    #   Sector  17    : Volume Descriptor Set Terminator
    #   Sector  18    : L-path table
    #   Sector  19    : M-path table
    #   Sector  20    : Root directory
    #   Sector  21..  : user-data, then meta-data
    root_lba = 20
    ud_lba = 21
    ud_sectors = max(1, (len(user_data) + SECTOR - 1) // SECTOR)
    md_lba = ud_lba + ud_sectors
    md_sectors = max(1, (len(meta_data) + SECTOR - 1) // SECTOR)
    total_sectors = md_lba + md_sectors

    # Build root directory (dot, dotdot, meta-data, user-data; sorted by ISO name)
    # Placeholders first to get root dir byte length (always fits in 1 sector).
    dot = _dir_record(b"\x00", root_lba, SECTOR, True)
    dotdot = _dir_record(b"\x01", root_lba, SECTOR, True)
    rec_md = _dir_record(b"meta-data", md_lba, len(meta_data), False)
    rec_ud = _dir_record(b"user-data", ud_lba, len(user_data), False)
    root_dir = dot + dotdot + rec_md + rec_ud
    if len(root_dir) > SECTOR:
        raise ValueError("root directory exceeds one sector")
    root_dir = root_dir.ljust(SECTOR, b"\x00")

    # Path tables (single root entry)
    l_path = bytes([1, 0]) + struct.pack("<IH", root_lba, 1) + b"\x00\x00"
    m_path = bytes([1, 0]) + struct.pack(">IH", root_lba, 1) + b"\x00\x00"
    path_size = len(l_path)

    # Primary Volume Descriptor (sector 16)
    pvd = bytearray(SECTOR)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[8:40] = b"LINUX".ljust(32, b" ")
    pvd[40:72] = b"cidata".ljust(32, b" ")
    pvd[80:88] = _both32(total_sectors)
    pvd[120:124] = _both16(1)
    pvd[124:128] = _both16(1)
    pvd[128:132] = _both16(SECTOR)
    pvd[132:140] = _both32(path_size)
    pvd[140:144] = struct.pack("<I", 18)
    pvd[148:152] = struct.pack(">I", 19)
    pvd[156:190] = dot
    pvd[813:830] = b"2026010100000000\x00"
    pvd[830:847] = b"2026010100000000\x00"
    pvd[847:864] = b"0000000000000000\x00"
    pvd[864:881] = b"0000000000000000\x00"
    pvd[881] = 1

    # Volume Descriptor Set Terminator (sector 17)
    term = bytearray(SECTOR)
    term[0] = 255
    term[1:6] = b"CD001"
    term[6] = 1

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as f:
        f.write(b"\x00" * (16 * SECTOR))
        f.write(pvd)
        f.write(term)
        f.write(l_path.ljust(SECTOR, b"\x00"))
        f.write(m_path.ljust(SECTOR, b"\x00"))
        f.write(root_dir)
        f.write(user_data.ljust(ud_sectors * SECTOR, b"\x00"))
        f.write(meta_data.ljust(md_sectors * SECTOR, b"\x00"))
