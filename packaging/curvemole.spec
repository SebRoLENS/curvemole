# PyInstaller specification for the native CurveMole bundles.
# CURVEMOLE_ONEFILE selects the output: unset or "0" builds the onedir bundle, "1" the
# standalone executable, and "both" (Windows only) the two of them from one analysis.
import os
import re
from pathlib import Path
import sys

root = Path(SPEC).resolve().parents[1]
version_text = (root / "src" / "curvemole" / "version.py").read_text(encoding="utf-8")
version = re.search(r'^__version__\s*=\s*"([^"]+)"', version_text, re.M).group(1)
numeric_version = version.split("b", 1)[0]
icon = Path(os.environ.get(
    "CURVEMOLE_ICON",
    root / "src" / "curvemole" / "resources" / "curvemole.png",
))
# Compile the translations (.qm with pyside6-lrelease, .mo in pure Python) so the
# frozen application loads binary catalogs; they are not kept in Git.
import subprocess
subprocess.run(
    [sys.executable, str(root / "scripts" / "update_translations.py"), "--compile-only"],
    check=True,
)
datas = [
    # Bundle the directory rather than an icon allow-list so future resources
    # are automatically present in every frozen desktop application.
    (str(root / "src" / "curvemole" / "resources"), "curvemole/resources"),
    (str(root / "docs"), "curvemole/resources/docs"),
    (str(root / "src" / "curvemole" / "translations"), "curvemole/translations"),
    (str(root / "src" / "curvemole" / "locale"), "curvemole/locale"),
]

a = Analysis(
    [str(root / "src" / "curvemole" / "desktop.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "scipy.special._ufuncs_cxx",
        "scipy.optimize",
        "scipy.signal",
        "scipy.interpolate",
        "pandas",
        "openpyxl",
        "h5py",
        "h5py.defs",
        "h5py.utils",
        "h5py.h5ac",
        "h5py._proxy",
        "scipy.io",
        "scipy.io.matlab",
        "matplotlib.backends.backend_agg",
        "matplotlib.backends.backend_svg",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
outputs = os.environ.get("CURVEMOLE_ONEFILE", "0")
if outputs == "both" and sys.platform != "win32":
    # Without the .exe suffix the executable and the folder would have the same path.
    raise SystemExit('CURVEMOLE_ONEFILE="both" is only supported on Windows')
pyz = PYZ(a.pure)


def executable(onefile):
    return EXE(
        pyz,
        a.scripts,
        *([a.binaries, a.datas] if onefile else [[]]),
        exclude_binaries=not onefile,
        name="CurveMole",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,  # UPX-packed Qt DLLs break and trigger antivirus false positives
        console=False,
        icon=str(icon),
    )


# Finish the onedir bundle first: both executables use the same intermediate archive name.
if outputs != "1":
    collection = COLLECT(
        executable(onefile=False),
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name="CurveMole",
    )
if outputs in ("1", "both"):
    executable(onefile=True)

if sys.platform == "darwin":
    app = BUNDLE(
        collection,
        name="CurveMole.app",
        icon=str(icon),
        bundle_identifier="it.unifi.lens.curvemole",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": numeric_version,
            "CFBundleVersion": numeric_version,
            "CFBundleDocumentTypes": [
                {
                    "CFBundleTypeName": "CurveMole Project",
                    "CFBundleTypeRole": "Editor",
                    "CFBundleTypeExtensions": ["fitproj"],
                    "LSItemContentTypes": ["it.unifi.lens.curvemole.fitproj"],
                    "LSHandlerRank": "Owner",
                },
                {
                    "CFBundleTypeName": "Scientific text data",
                    "CFBundleTypeRole": "Viewer",
                    "LSItemContentTypes": [
                        "public.plain-text", "public.comma-separated-values-text",
                        "public.tab-separated-values-text", "it.unifi.lens.curvemole.xy-data",
                    ],
                    "LSHandlerRank": "Alternate",
                }
            ],
            "UTImportedTypeDeclarations": [
                {
                    "UTTypeIdentifier": "it.unifi.lens.curvemole.xy-data",
                    "UTTypeDescription": "XY text data",
                    "UTTypeConformsTo": ["public.plain-text"],
                    "UTTypeTagSpecification": {"public.filename-extension": ["xy", "dat"]},
                }
            ],
            "UTExportedTypeDeclarations": [
                {
                    "UTTypeIdentifier": "it.unifi.lens.curvemole.fitproj",
                    "UTTypeDescription": "CurveMole Project",
                    "UTTypeConformsTo": ["public.data"],
                    "UTTypeTagSpecification": {
                        "public.filename-extension": ["fitproj"],
                        "public.mime-type": "application/x-curvemole-project",
                    },
                }
            ],
        },
    )
