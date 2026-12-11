# Spécification PyInstaller : un seul exe, sans console. Construit par construire_exe.bat.
import gzip
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

root = Path(SPECPATH)
package = root / "icloud_albums"

# Tout fichier du paquet qui n'est pas du code (icône, images, villes.csv...).
datas = [
    (str(f), str(Path("icloud_albums") / f.relative_to(package).parent))
    for f in package.rglob("*")
    if f.is_file() and f.suffix not in (".py", ".pyc") and "__pycache__" not in f.parts
]
datas += collect_data_files("imageio_ffmpeg", includes=["binaries/*"])  # ffmpeg
binaries = collect_dynamic_libs("pillow_heif")

# On ne l'importe pas : importer `icloudpd` lance aussitôt le binaire.
icloudpd_binary = Path(find_spec("icloudpd").submodule_search_locations[0]) / "icloudpd"

# Seuls QtCore, QtGui et QtWidgets servent.
unused_qt = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuick3D", "PySide6.Qt3DCore",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtNetwork", "PySide6.QtSql", "PySide6.QtSvg",
    "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtOpenGL",
    "PySide6.QtDesigner", "PySide6.QtTest", "PySide6.QtHelp", "PySide6.QtBluetooth",
]
# albums.py n'utilise de scipy que spatial (donc sparse, linalg, special).
unused_scipy = [f"scipy.{name}" for name in (
    "cluster", "datasets", "differentiate", "fft", "fftpack", "integrate", "interpolate", "io", "misc",
    "ndimage", "odr", "optimize", "signal", "stats",
)]
excludes = unused_qt + unused_scipy + ["tkinter", "pytest", "pygments", "pip", "setuptools", "pkg_resources", "IPython"]

a = Analysis([str(root / "albums_icloud.pyw")], pathex=[str(root)], binaries=binaries, datas=datas, excludes=excludes)

# Fichiers que PyInstaller ajoute avec PySide6 mais qu'une fenêtre QtWidgets n'utilise pas.
unused_files = ("opengl32sw", "qt6quick", "qt6qml", "qt6pdf", "qt6network", "qt6virtualkeyboard", "qdirect2d")
a.binaries = [b for b in a.binaries if not Path(b[0]).name.lower().startswith(unused_files)]
a.datas = [d for d in a.datas if "translations" not in Path(d[0]).parts]
# icloudpd est embarqué compressé : PyInstaller n'y voit pas un binaire et le laisse intact
# (sous macOS il le re-signerait, ce qui l'empêche de démarrer). Extrait par downloader.py.
packed_icloudpd = Path(workpath) / "icloudpd.gz"
packed_icloudpd.parent.mkdir(parents=True, exist_ok=True)
with open(icloudpd_binary, "rb") as source, gzip.open(packed_icloudpd, "wb", compresslevel=1) as packed:
    shutil.copyfileobj(source, packed)
a.datas += [("icloudpd.gz", str(packed_icloudpd), "DATA")]
icon = package / "icone.ico"
parts = [PYZ(a.pure), a.scripts]
if sys.platform == "win32":
    # Image affichée pendant que l'exe se décompresse (10 à 20 s) ; fermée par __main__.py.
    # Windows seulement : PyInstaller ne gère pas cet écran sous macOS, et il n'a pas été essayé sous Linux.
    splash = Splash(str(package / "demarrage.png"), binaries=a.binaries, datas=a.datas, always_on_top=False)
    parts += [splash, splash.binaries]
exe = EXE(
    *parts, a.binaries, a.datas,
    name="AlbumsiCloud", console=False, upx=False, icon=str(icon) if icon.exists() else None,
)
