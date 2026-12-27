"""Install this copy of SK Jukebox in the current user's Linux desktop menu."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

from sk_brand import APP_NAME


ROOT = Path(__file__).resolve().parent
NAME = "sk-jukebox.desktop"
MARKER = "X-SK-Jukebox-Managed=true"


def desktop_directory():
    try:
        path = Path(subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True).strip())
    except (OSError, subprocess.CalledProcessError):
        path = Path.home() / "Desktop"
    if path.is_absolute() and path.is_dir() and not path.samefile(Path.home()):
        return path


def entry():
    program = ROOT / "sk_jukebox.py"
    icon = ROOT / "sk-jukebox.svg"
    if not program.is_file() or not icon.is_file():
        raise SystemExit(f"Run this installer from a complete {APP_NAME} folder.")
    if "\n" in str(ROOT) or "\r" in str(ROOT):
        raise SystemExit("The folder path cannot contain a line break.")
    # Exec has two levels of escaping, first its quoted argument, then the
    # desktop file's string value. Icon and Path are plain string fields.
    arg = "".join("\\" + c if c in ('"', "\\", "$", "`") else c for c in str(program))
    arg = arg.replace("%", "%%").replace("\\", "\\\\")
    directory = str(ROOT).replace("\\", "\\\\")
    return f"""[Desktop Entry]
{MARKER}
Type=Application
Name={APP_NAME}
Comment=Browse albums and play local music
Exec=/usr/bin/python3 -B "{arg}"
Path={directory}
Icon={directory}/{icon.name}
Terminal=false
StartupNotify=false
Categories=AudioVideo;Audio;Player;
"""


def install(folder, content):
    dest = folder / NAME
    if dest.is_symlink() or (dest.exists() and (
        not dest.is_file() or dest.stat().st_uid != os.getuid()
        or MARKER.encode() not in dest.read_bytes().splitlines()
    )):
        print(f"Skipped unrelated shortcut {dest}", file=sys.stderr)
        return False
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False) as f:
        tmp = Path(f.name)
        f.write(content)
    try:
        tmp.chmod(0o755)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Installed {dest}")
    return True


if __name__ == "__main__":
    content = entry()
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    menu = (data if data.is_absolute() else Path.home() / ".local/share") / "applications"
    menu.mkdir(parents=True, exist_ok=True)
    ok = install(menu, content)
    desktop = desktop_directory()
    if desktop:
        ok = install(desktop, content) and ok
    sys.exit(0 if ok else 1)
