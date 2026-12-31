"""Core Console discovery and per-operation preference isolation. No DXF dependencies."""
from contextlib import contextmanager
from pathlib import Path
import shutil
import unicodedata
from tempfile import TemporaryDirectory
from uuid import uuid4


def file_prompt(path):
    """Encode one plain filename answer for SAVEAS, DXFOUT or -PLOT."""
    value = str(path)
    if not value or '"' in value or any(
            unicodedata.category(c) in {'Cc', 'Cf', 'Cs', 'Zl', 'Zp'} for c in value):
        raise ValueError('Invalid AutoCAD script file path')
    return f'"{value}"' if any(c.isspace() for c in value) else value


def installed_consoles():
    # Prefer the same 2024 engine for geometry and native plots. Never retry
    # an already submitted command with another engine.
    try:
        import winreg
    except ImportError:
        return
    for release in ('R24.3','R25.0'):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, 'SOFTWARE\\Autodesk\\AutoCAD\\'+release) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root,winreg.EnumKey(root,i)) as product:
                            yield Path(winreg.QueryValueEx(product,'AcadLocation')[0])/'accoreconsole.exe'
                    except OSError:
                        continue
        except OSError:
            continue


def locate_core_console(explicit=None):
    if explicit:
        path = Path(explicit).resolve(strict=True)
        if not path.is_file():
            raise FileNotFoundError(path)
        return path
    exe = shutil.which('accoreconsole.exe')
    if exe:
        return Path(exe)
    for path in installed_consoles():
        if path.is_file():
            return path
    for folder in ('D:/cad2025/AutoCAD 2025','C:/Program Files/Autodesk/AutoCAD 2025',
                   'C:/Program Files/Autodesk/AutoCAD 2024'):
        path = Path(folder)/'accoreconsole.exe'
        if path.is_file():
            return path
    raise FileNotFoundError('AutoCAD Core Console was unavailable. Use --accoreconsole or pass a DXF.')


@contextmanager
def isolated_args(executable, drawing, script):
    # Script failures may prevent normal AutoLISP cleanup. Do not run a job
    # against the desktop profile even if the script restores its settings.
    with TemporaryDirectory(prefix='cadps-',ignore_cleanup_errors=True) as profile:
        yield [str(executable),'/i',str(drawing),'/s',str(script.resolve()),
               '/isolate','cadps-'+uuid4().hex,profile]
