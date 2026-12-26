"""Tiny writers producing instrument files from their (published or reverse-engineered)
layouts, used to generate test fixtures for curvemole.core.formats."""
from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path

import numpy as np

# ---------------------------------------------------------------------------
# JCAMP-DX

_SQZ_POS, _SQZ_NEG = "@ABCDEFGHI", "@abcdefghi"
_DIF_POS, _DIF_NEG = "%JKLMNOPQR", "%jklmnopqr"
_DUP = "STUVWXYZs"


def _code(value: int, positive: str, negative: str) -> str:
    text = str(abs(value))
    table = positive if value >= 0 else negative
    return table[int(text[0])] + text[1:]


def _dup(count: int) -> str:
    text = str(count)
    return _DUP[int(text[0]) - 1] + text[1:]


def jcamp_line(values: list[int], mode: str) -> str:
    if mode == "affn":
        return " ".join(str(v) for v in values)
    if mode == "pac":
        return "".join(f"{v:+d}" for v in values)
    if mode == "sqz":
        return "".join(_code(v, _SQZ_POS, _SQZ_NEG) for v in values)
    # DIFDUP
    tokens = [_code(values[0], _SQZ_POS, _SQZ_NEG)]
    differences = [_code(b - a, _DIF_POS, _DIF_NEG) for a, b in zip(values, values[1:], strict=False)]
    index = 0
    while index < len(differences):
        run = 1
        while index + run < len(differences) and differences[index + run] == differences[index]:
            run += 1
        tokens.append(differences[index] + (_dup(run) if run > 1 else ""))
        index += run
    return "".join(tokens)


def write_jcamp(path: Path, y: list[int], *, first=400.0, step=1.0, mode="difdup", per_line=8,
                y_factor=1.0, title="Test spectrum", blocks=None) -> Path:
    def block(y, title, first):
        lines = [f"##TITLE= {title}", "##JCAMP-DX= 4.24", "##DATA TYPE= INFRARED SPECTRUM",
                 "##ORIGIN= CurveMole tests", "##OWNER= public domain", "##DATE= 2026/11/28",
                 "##XUNITS= 1/CM", "##YUNITS= ABSORBANCE", "##XFACTOR= 1.0", f"##YFACTOR= {y_factor}",
                 f"##FIRSTX= {first}", f"##LASTX= {first + step * (len(y) - 1)}", f"##NPOINTS= {len(y)}",
                 "##XYDATA=(X++(Y..Y))"]
        index = 0
        while index < len(y):
            chunk = y[index:index + per_line]
            # DIF lines end with a checkpoint repeated at the start of the next line.
            if mode == "difdup" and index + per_line < len(y):
                chunk = y[index:index + per_line + 1]
            lines.append(f"{first + step * index:g} {jcamp_line(chunk, mode)}")
            index += per_line
        lines.append("##END=")
        return lines

    if blocks:
        lines = ["##TITLE= Compound file", "##JCAMP-DX= 5.01", f"##BLOCKS= {len(blocks)}"]
        for values, name, start in blocks:
            lines += block(values, name, start)
        lines.append("##END=")
    else:
        lines = block(y, title, first)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


# ---------------------------------------------------------------------------
# Bruker OPUS


def _opus_parameters(entries: dict) -> bytes:
    out = bytearray()
    for name, value in entries.items():
        if isinstance(value, int):
            kind, payload = 0, struct.pack("<i", value)
        elif isinstance(value, float):
            kind, payload = 1, struct.pack("<d", value)
        else:
            raw = value.encode("latin-1") + b"\0"
            raw += b"\0" * (-len(raw) % 2)
            kind, payload = 2, raw
        out += name.encode("ascii")[:3] + b"\0" + struct.pack("<hh", kind, len(payload) // 2) + payload
    out += b"END\0" + struct.pack("<hh", 0, 0)
    out += b"\0" * (-len(out) % 4)
    return bytes(out)


def write_opus(path: Path, x: np.ndarray, y: np.ndarray, *, reference: np.ndarray | None = None,
               truncate: int = 0, data_format: int = 1, scale: float = 1.0) -> Path:
    blocks = []  # (dtype, channel, text, payload)
    status = {"DPF": data_format, "NPT": len(y), "FXV": float(x[0]), "LXV": float(x[-1]), "CSF": scale,
              "MXY": float(np.max(y)), "MNY": float(np.min(y)), "DXU": "WN", "DAT": "28/11/2026", "TIM": "10:20:30"}
    blocks.append((15, 16, 0, np.asarray(y, "<i4" if data_format == 2 else "<f4").tobytes()))
    blocks.append((31, 16, 0, _opus_parameters(status)))
    if reference is not None:
        blocks.append((11, 4, 0, np.asarray(reference, "<f4").tobytes()))
        blocks.append((27, 4, 0, _opus_parameters(status)))
    blocks.append((32, 0, 0, _opus_parameters({"INS": "VERTEX 70", "LWN": 15798.0, "SRN": "1234"})))
    blocks.append((48, 0, 0, _opus_parameters({"NSS": 32, "RES": 4.0})))
    blocks.append((96, 0, 0, _opus_parameters({"BMS": "KBr", "DTC": "DLaTGS", "SRC": "MIR"})))
    blocks.append((160, 0, 0, _opus_parameters({"SNM": "Polystyrene film", "CNM": "Tester"})))
    pointer = 24
    count = len(blocks)
    offset = pointer + 12 * count
    directory = bytearray()
    payloads = bytearray()
    for dtype, channel, text, payload in blocks:
        payload = payload + b"\0" * (-len(payload) % 4)
        directory += struct.pack("<4B2i", dtype, channel, text, 0, len(payload) // 4, offset + len(payloads))
        payloads += payload
    header = b"\x0a\x0a\xfe\xfe" + struct.pack("<d", 920622.0) + struct.pack("<3i", pointer, count, count)
    data = header + bytes(directory) + bytes(payloads)
    path.write_bytes(data[:len(data) - truncate] if truncate else data)
    return path


# ---------------------------------------------------------------------------
# SPC


def write_spc_new(path: Path, x, ys, *, xyxy=False, explicit_x=False, float_y=True, big_endian=False,
                  log: dict | None = None) -> Path:
    order = ">" if big_endian else "<"
    multi = len(ys) > 1
    flags = (0x04 if multi else 0) | (0x40 if xyxy else 0) | (0x80 if (explicit_x or xyxy) else 0)
    npts = 0 if xyxy else len(x)
    date = (2026 << 20) | (11 << 16) | (28 << 11) | (10 << 6) | 30
    header_without_log = dict(
        ftflgs=flags, fversn=0x4C if big_endian else 0x4B, fexper=4, fexp=-128 if float_y else 0,
        fnpts=npts, ffirst=float(np.ravel(x[0])[0]), flast=float(np.ravel(x[-1])[-1]), fnsub=len(ys), fxtype=1, fytype=2)
    body = bytearray()
    if explicit_x and not xyxy:
        body += np.asarray(x, order + "f4").tobytes()
    for index, y in enumerate(ys):
        y = np.asarray(y, float)
        if float_y:
            exponent = -128
            payload = np.asarray(y, order + "f4").tobytes()
        else:
            exponent = int(np.ceil(np.log2(np.max(np.abs(y)) + 1e-30))) + 2
            payload = np.round(y / 2.0 ** (exponent - 32)).astype(order + "i4").tobytes()
        sub = struct.pack(order + "BbHfffIIf4s", 0, exponent if multi else 0, index, float(index), 0.0, 0.0,
                          len(y) if xyxy else 0, 1, 0.0, b"")
        body += sub
        if xyxy:
            body += np.asarray(x[index], order + "f4").tobytes()
        body += payload
        if not multi and not float_y:
            header_without_log["fexp"] = exponent
    log_offset = 0
    log_bytes = b""
    if log:
        text = "".join(f"{key}={value}\r\n" for key, value in log.items()).encode() + b"\0"
        log_offset = 512 + len(body)
        log_bytes = struct.pack(order + "5I44s", 64 + len(text), 64 + len(text), 64, 0, 0, b"") + text
    h = header_without_log
    header = struct.pack(order + "BBBbIddIBBBBI9s9sH32s130s30sIIBBHf48sfIfB187s",
                         h["ftflgs"], h["fversn"], h["fexper"], h["fexp"], h["fnpts"], h["ffirst"], h["flast"],
                         h["fnsub"], h["fxtype"], h["fytype"], 0, 0, date, b"4 cm-1", b"Tester",
                         0, b"", b"synthetic SPC", b"", log_offset, 0, 0, 0, 0, 1.0, b"method", 0.0, 0, 0.0, 0, b"")
    path.write_bytes(header + bytes(body) + log_bytes)
    return path


def write_spc_old(path: Path, first, last, y) -> Path:
    y = np.asarray(y, float)
    exponent = int(np.ceil(np.log2(np.max(np.abs(y)) + 1e-30))) + 2
    ints = np.round(y / 2.0 ** (exponent - 32)).astype(np.int64)
    raw = bytearray()
    for value in ints:
        b = int(value & 0xFFFFFFFF).to_bytes(4, "big")  # b[0]=MSB
        # stored order: byte1 = bits 31..24, byte0 = 23..16, byte3 = 15..8, byte2 = 7..0
        raw += bytes([b[1], b[0], b[3], b[2]])
    header = struct.pack("<BBhfffBBHBBBB8sHH28s130s30s", 0, 0x4D, exponent, float(len(y)), first, last, 1, 2,
                         2026, 11, 28, 10, 30, b"2", 0, 16, b"", b"old format", b"")
    sub = struct.pack("<BbHfffIIf4s", 0, exponent, 0, 0.0, 0.0, 0.0, 0, 0, 0.0, b"")
    path.write_bytes(header + sub + bytes(raw))
    return path


# ---------------------------------------------------------------------------
# OMNIC, PerkinElmer, WDF


def write_spa(path: Path, x, ys, *, title="Polystyrene") -> Path:
    entries, payload = [], bytearray()
    blocks = []
    for y in ys:
        header = bytearray(64)
        struct.pack_into("<I", header, 4, len(y))
        header[8], header[12] = 1, 17
        struct.pack_into("<2f", header, 16, float(x[0]), float(x[-1]))
        struct.pack_into("<I", header, 36, 32)
        struct.pack_into("<I", header, 52, 64)
        blocks.append((2, bytes(header)))
        blocks.append((3, np.asarray(y, "<f4").tobytes()))
    blocks.append((27, b"Collected by tests\0"))
    start = 304 + 16 * (len(blocks) + 1)
    for key, block in blocks:
        entries.append(struct.pack("<BxII6x", key, start + len(payload), len(block)))
        payload += block
    head = bytearray(304)
    head[:18] = b"Spectral Data File"
    head[30:30 + len(title)] = title.encode()
    struct.pack_into("<I", head, 296, 3_900_000_000)
    path.write_bytes(bytes(head) + b"".join(entries) + b"\x01" + b"\0" * 15 + bytes(payload))
    return path


def write_perkinelmer(path: Path, x, y) -> Path:
    def member(code, payload):
        return struct.pack("<hi", code, len(payload)) + payload

    def text(value):  # Type code, length, characters.
        return struct.pack("<Hh", 0x7523, len(value)) + value

    # Codes and type tags of the spectra.sp file shipped with specio.
    members = (member(-29838, struct.pack("<H2d", 0x751D, float(x[0]), float(x[-1])))
               + member(-29837, struct.pack("<H2d", 0x751D, float(np.min(y)), float(np.max(y))))
               + member(-29836, struct.pack("<Hd", 0x751B, float(x[1] - x[0])))
               + member(-29835, struct.pack("<Hi", 0x752B, len(y)))
               + member(-29833, text(b"cm-1"))
               + member(-29832, text(b"%T"))
               + member(-29823, text(b"Sample"))
               + member(-29828, struct.pack("<Hi", 0x7516, 8 * len(y)) + np.asarray(y, "<f8").tobytes()))
    data = b"PEPE" + b"Spectrum IR test file".ljust(40, b" ") + struct.pack("<hi", 120, len(members)) + members
    path.write_bytes(data)
    return path


def write_wdf(path: Path, x, ys, *, measurement=1, laser_nm=532.0, title="Silicon") -> Path:
    points, count = len(x), len(ys)
    header = bytearray(512)
    header[:4] = b"WDF1"
    struct.pack_into("<IQ", header, 4, 1, 512)
    struct.pack_into("<I", header, 60, points)
    struct.pack_into("<2Q", header, 64, count, count)
    struct.pack_into("<I", header, 80, 3)
    header[96:96 + 4] = b"WiRE"
    struct.pack_into("<4H", header, 120, 5, 3, 0, 1)
    struct.pack_into("<2I", header, 128, 0, measurement)
    struct.pack_into("<2Q", header, 136, 133_000_000_000_000_000, 133_000_000_100_000_000)
    struct.pack_into("<I", header, 152, 6)
    struct.pack_into("<f", header, 156, 1e7 / laser_nm)
    header[208:212] = b"user"
    header[240:240 + len(title)] = title.encode()

    def block(name, payload):
        return name + struct.pack("<IQ", 0, 16 + len(payload)) + payload

    data = block(b"DATA", np.asarray(ys, "<f4").tobytes())
    xlst = block(b"XLST", struct.pack("<2I", 1, 1) + np.asarray(x, "<f4").tobytes())
    origin = struct.pack("<I", 1) + struct.pack("<2I", 0x80000000 | 9, 10) + b"Temperature".ljust(16, b"\0")
    origin += (np.arange(count) + 300.0).astype("<f8").tobytes()
    orgn = block(b"ORGN", origin)
    path.write_bytes(bytes(header) + data + xlst + orgn)
    return path


# ---------------------------------------------------------------------------
# OLE2 (minimal writer, regular sectors only) + JASCO


def write_ole2(path: Path, streams: dict[str, bytes], *, mini: bool = False) -> Path:
    """Write a compound file; with ``mini`` streams below 4096 bytes use the mini stream, as real files do."""
    sector = 512
    names = list(streams)
    sectors: list[bytes] = []
    fat: list[int] = []
    starts = {}

    def chain(payload: bytes) -> int:
        count = max(1, -(-len(payload) // sector))
        first = len(sectors)
        for index in range(count):
            sectors.append(payload[index * sector:(index + 1) * sector].ljust(sector, b"\0"))
            fat.append(len(sectors) if index < count - 1 else 0xFFFFFFFE)
        return first

    cutoff = 4096 if mini else 0
    mini_stream = bytearray()
    mini_fat: list[int] = []
    for name in names:
        payload = streams[name]
        if len(payload) < cutoff:
            count = max(1, -(-len(payload) // 64))
            starts[name] = len(mini_fat)
            for index in range(count):
                mini_stream += payload[index * 64:(index + 1) * 64].ljust(64, b"\0")
                mini_fat.append(len(mini_fat) + 1 if index < count - 1 else 0xFFFFFFFE)
        else:
            starts[name] = chain(payload)
    root_start, first_mini_fat, mini_fat_sectors = 0xFFFFFFFE, 0xFFFFFFFE, 0
    if mini_fat:
        root_start = chain(bytes(mini_stream))
        mini_fat += [0xFFFFFFFF] * (-len(mini_fat) % 128)
        first_mini_fat = chain(struct.pack(f"<{len(mini_fat)}I", *mini_fat))
        mini_fat_sectors = len(mini_fat) // 128
    entries = [("Root Entry", 5, root_start, len(mini_stream), 1 if names else 0xFFFFFFFF)]
    for index, name in enumerate(names):
        right = index + 2 if index + 1 < len(names) else 0xFFFFFFFF
        entries.append((name, 2, starts[name], len(streams[name]), right))
    directory = bytearray()
    for _position, (name, kind, start, size, link) in enumerate(entries):
        raw = bytearray(128)
        encoded = name.encode("utf-16-le") + b"\0\0"
        raw[:len(encoded)] = encoded
        struct.pack_into("<HBB", raw, 64, len(encoded), kind, 1)
        child = link if kind == 5 else 0xFFFFFFFF
        right = link if kind == 2 else 0xFFFFFFFF
        struct.pack_into("<3I", raw, 68, 0xFFFFFFFF, right, child)
        struct.pack_into("<IQ", raw, 116, start, size)
        directory += raw
    directory += b"\0" * (-len(directory) % sector)
    first_dir = len(sectors)
    for index in range(len(directory) // sector):
        sectors.append(bytes(directory[index * sector:(index + 1) * sector]))
        fat.append(len(sectors) if index < len(directory) // sector - 1 else 0xFFFFFFFE)
    fat_sector = len(sectors)
    fat.append(0xFFFFFFFD)
    fat += [0xFFFFFFFF] * (128 - len(fat) % 128 if len(fat) % 128 else 0)
    assert len(fat) == 128, "test writer supports a single FAT sector"
    sectors.append(struct.pack("<128I", *fat))
    header = bytearray(512)
    header[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", header, 24, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<9I", header, 40, 0, 1, first_dir, 0, cutoff, first_mini_fat, mini_fat_sectors,
                     0xFFFFFFFE, 0)
    difat = [fat_sector] + [0xFFFFFFFF] * 108
    struct.pack_into("<109I", header, 76, *difat)
    path.write_bytes(bytes(header) + b"".join(sectors))
    return path


def write_jasco(path: Path, x, channels, *, mini: bool = False) -> Path:
    info = bytearray(96)
    struct.pack_into("<4I", info, 0, 0, 0, len(channels), 0)
    struct.pack_into("<I", info, 16, len(x))
    struct.pack_into("<3d", info, 24, float(x[0]), float(x[-1]), float(x[1] - x[0]))
    ydata = b"".join(np.asarray(values, "<f4").tobytes() for values in channels)
    return write_ole2(path, {"DataInfo": bytes(info), "Y-Data": ydata}, mini=mini)


# ---------------------------------------------------------------------------
# XRD


def write_bruker_raw_v3(path: Path, start, step, y) -> Path:
    header = bytearray(712)
    header[:8] = b"RAW1.01\0"
    struct.pack_into("<I", header, 12, 1)
    header[16:26] = b"11/28/2026"
    header[26:34] = b"10:20:30"
    header[36:42] = b"tester"
    header[326:332] = b"quartz"
    header[608:610] = b"Cu"
    struct.pack_into("<5d", header, 616, 1.5418, 1.5406, 1.5444, 1.3922, 0.5)
    rng = bytearray(304)
    struct.pack_into("<II", rng, 0, 304, len(y))
    struct.pack_into("<2d", rng, 8, start / 2, start)
    struct.pack_into("<d", rng, 176, step)
    struct.pack_into("<f", rng, 192, 1.5)
    struct.pack_into("<I", rng, 256, 0)
    path.write_bytes(bytes(header) + bytes(rng) + np.asarray(y, "<f4").tobytes())
    return path


def write_bruker_raw_v1(path: Path, start, step, y) -> Path:
    head = bytearray(156)
    head[:4] = b"RAW "
    struct.pack_into("<Iff", head, 4, len(y), 2.0, step)
    struct.pack_into("<f", head, 24, start)
    head[40:46] = b"sample"
    struct.pack_into("<2f", head, 72, 1.5406, 1.5444)
    struct.pack_into("<I", head, 152, 0)
    path.write_bytes(bytes(head) + np.asarray(y, "<f4").tobytes())
    return path


def write_xrdml(path: Path, start, end, y) -> Path:
    path.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<xrdMeasurements xmlns="http://www.xrdml.com/XRDMeasurement/1.5" status="Completed">
  <comment><entry>Synthetic test</entry></comment>
  <sample type="To be analyzed"><id>Quartz</id></sample>
  <xrdMeasurement measurementType="Scan" status="Completed">
    <usedWavelength intended="K-Alpha 1"><kAlpha1 unit="Angstrom">1.5405980</kAlpha1>
      <kAlpha2 unit="Angstrom">1.5444260</kAlpha2><ratioKAlpha2KAlpha1>0.5</ratioKAlpha2KAlpha1></usedWavelength>
    <incidentBeamPath><xRayTube><anodeMaterial>Cu</anodeMaterial></xRayTube></incidentBeamPath>
    <scan appendNumber="0" mode="Continuous" scanAxis="Gonio" status="Completed">
      <header><startTimeStamp>2026-11-28T10:20:30+01:00</startTimeStamp></header>
      <dataPoints>
        <positions axis="2Theta" unit="deg"><startPosition>{start}</startPosition><endPosition>{end}</endPosition></positions>
        <positions axis="Omega" unit="deg"><startPosition>{start / 2}</startPosition><endPosition>{end / 2}</endPosition></positions>
        <commonCountingTime unit="seconds">0.5</commonCountingTime>
        <intensities unit="counts">{" ".join(str(int(v)) for v in y)}</intensities>
      </dataPoints>
    </scan>
  </xrdMeasurement>
</xrdMeasurements>
""", encoding="utf-8")
    return path


def write_brml(path: Path, x, y) -> Path:
    rows = "".join(f"<Datum>0.5,1,{a:.4f},{a / 2:.4f},{int(b)}</Datum>" for a, b in zip(x, y, strict=False))
    xml = f"""<?xml version="1.0"?><RawData><DataRoutes><DataRoute><ScanInformation>
<ScaleAxes><ScaleAxisInfo AxisName="TwoTheta"><Start>{x[0]}</Start><Stop>{x[-1]}</Stop></ScaleAxisInfo></ScaleAxes>
<TimePerStep>0.5</TimePerStep></ScanInformation>
<DataViews><RawDataView Start="2" Length="1"><Recording LogicName="TwoTheta"/></RawDataView>
<RawDataView Start="4" Length="1"><Recording LogicName="Counter1D"/></RawDataView></DataViews>
{rows}</DataRoute></DataRoutes>
<FixedInformation><Instrument><WaveLengthAlpha1 Value="1.5406" Unit="Å"/></Instrument></FixedInformation>
<TimeStampStarted>2026-11-28T10:20:30</TimeStampStarted></RawData>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Experiment0/RawData0.xml", xml)
        archive.writestr("Experiment0/DataContainer.xml", "<DataContainer/>")
    return path


def ras_text(x, y, attenuation=1.0) -> str:
    lines = ["*RAS_DATA_START", "*RAS_HEADER_START", '*FILE_SAMPLE "Silicon powder"',
             '*MEAS_SCAN_AXIS_X "TwoThetaTheta"', '*MEAS_SCAN_UNIT_X "deg"', '*MEAS_SCAN_UNIT_Y "cps"',
             '*HW_XG_WAVE_LENGTH_ALPHA1 "1.540593"', '*MEAS_SCAN_START_TIME "11/28/26 10:20:30"',
             "*RAS_HEADER_END", "*RAS_INT_START"]
    lines += [f"{a:.4f} {b:g} {attenuation:g}" for a, b in zip(x, y, strict=False)]
    lines += ["*RAS_INT_END", "*RAS_DATA_END"]
    return "\r\n".join(lines) + "\r\n"


def write_rasx(path: Path, x, y) -> Path:
    profile = "\n".join(f"{a:.4f}\t{b:g}\t1" for a, b in zip(x, y, strict=False))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Data0/Profile0.txt", profile)
        archive.writestr("Data0/MesurementConditions0.xml",
                         "<Root><SampleName>Quartz</SampleName><WavelengthKalpha1>1.540593</WavelengthKalpha1>"
                         "<TargetName>Cu</TargetName></Root>")
    return path


# ---------------------------------------------------------------------------
# XPS


def vamas_text(blocks, *, inclusion: list[int] | None = None) -> str:
    """blocks: list of (species, transition, start_ke, step, counts)."""
    lines = ["VAMAS Surface Chemical Analysis Standard Data Transfer Format 1988 May 4",
             "Test institution", "Test XPS", "Operator", "Experiment", "1", "experiment comment",
             "NORM", "REGULAR", str(len(blocks)), "1", "Exp variable", "d"]
    if inclusion is None:
        lines += ["0"]
    else:
        lines += [str(len(inclusion))] + [str(item) for item in inclusion]
    lines += ["0", "0", "0", str(len(blocks))]
    for index, (species, transition, start, step, counts) in enumerate(blocks):
        full = index == 0 or inclusion is None
        def add(number, *values, full=full, lines=lines):
            if full or number in inclusion:
                lines.extend(str(value) for value in values)
        add(1, f"Block {index + 1}")
        add(2, "Sample A")
        for number, value in zip(range(3, 10), (2026, 11, 28, 10, 20, 30, 1), strict=False):
            add(number, value)
        add(10, 1, "block comment")
        add(11, "XPS")
        add(14, 0.0)
        add(15, "Al")
        add(17, 1486.6)
        add(18, 150.0)
        add(19, 0, 0)
        add(22, 54.7)
        add(23, 0)
        add(24, "FAT")
        add(25, 20.0)
        add(27, 1)
        add(28, 4.5)
        add(29, 0)
        add(30, 0, 0)
        add(31, 0, 0)
        add(32, species)
        add(33, transition)
        add(34, -1)
        add(35, "Kinetic Energy", "eV", start, step)
        add(36, 1, "counts", "d")
        add(37, "pulse counting")
        add(38, 0.1)
        add(39, 5)
        add(40, 0)
        lines += ["0", "0", "0", "0"]
        lines += [str(len(counts)), str(min(counts)), str(max(counts))]
        lines += [str(value) for value in counts]
    lines.append("end of experiment")
    return "\n".join(lines) + "\n"


def specs_xml(start, step, counts, *, channels=1, scans=2, points=None) -> str:
    arrays = "".join(
        f'<struct type_name="Scan"><ulong name="num_channels">{channels}</ulong>'
        f'<array type_name="Counts" name="counts">{" ".join(str(v) for v in counts)}</array></struct>'
        for _ in range(scans))
    return f"""<?xml version="1.0"?>
<!DOCTYPE SPECS SYSTEM "specs.dtd">
<any version="1.6" type_name="CDocument"><sequence type_name="RegionGroupSeq"><struct type_name="RegionGroup">
<sequence type_name="RegionDataSeq" name="regions"><struct type_name="RegionData"><string name="name">C1s</string>
<struct type_name="RegionDef" name="region"><struct type_name="ScanMode" name="scan_mode"><string name="name">FixedAnalyzerTransmission</string></struct>
<double name="dwell_time">0.1</double><double name="excitation_energy">1486.61</double>
<double name="kinetic_energy">{start}</double><double name="pass_energy">20</double>
<double name="scan_delta">{step}</double><ulong name="values_per_curve">{points or len(counts)}</ulong></struct>
<sequence type_name="CycleSeq" name="cycles"><struct type_name="Cycle"><sequence type_name="ScanSeq" name="scans">{arrays}</sequence></struct></sequence>
</struct></sequence></struct></sequence></any>
"""


def write_procspec(path: Path, x, y) -> Path:
    def doubles(values):
        return "".join(f"<double>{v}</double>" for v in values)
    xml = (f"<com.oceanoptics.omnidriver.spectra.OmniSpectrum><integrationTime>100000</integrationTime>"
           f"<scansToAverage>3</scansToAverage><boxcarWidth>0</boxcarWidth>"
           f"<spectrometerSerialNumber>USB4F01234</spectrometerSerialNumber>"
           f"<pixelValues>{doubles(y)}</pixelValues><channelWavelengths>{doubles(x)}</channelWavelengths>"
           f"</com.oceanoptics.omnidriver.spectra.OmniSpectrum>")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ps_0.xml", xml)
        archive.writestr("OOISignatures.xml", "<signatures/>")
    return path


def npz_bytes(**arrays) -> bytes:
    stream = io.BytesIO()
    np.savez(stream, **arrays)
    return stream.getvalue()
