"""Install the NUC player for the current Linux desktop user, without sudo."""
import argparse
import os
from pathlib import Path
import shutil
import sys

import install_shortcut as shortcut
from sk_brand import APP_NAME


LOGIN = (f"{APP_NAME} starts at desktop login. For unattended startup after power-on, "
         "enable automatic login separately in the Linux desktop settings.")


def check_player():
    if sys.version_info < (3, 10):
        raise RuntimeError("Python 3.10 or newer is required.")
    if not sys.executable or not os.access(sys.executable, os.X_OK):
        raise RuntimeError("Run this installer with the Python executable the jukebox will use.")
    import numpy
    import PySide6
    if not (6, 8) <= PySide6.__version_info__[:2] < (7, 0):
        raise RuntimeError("Install PySide6 6.8 or newer in the 6.x series.")
    if numpy.lib.NumpyVersion(numpy.__version__) < "1.24.0":
        raise RuntimeError("Install NumPy 1.24 or newer.")
    # Check the imports the player actually needs, including split Qt packages.
    from PySide6.QtMultimedia import QAudioBufferOutput, QMediaPlayer
    from sk_jukebox import Jukebox
    from sk_setup import Setup
    print(f"Player ready with {sys.executable}, PySide6 {PySide6.__version__} "
          f"and NumPy {numpy.__version__}.")


def check_wifi():
    from gi.repository import Gio, GLib
    # Ask D-Bus whether the service is running. Do not activate it or scan Wi-Fi.
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        running, = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", ("org.freedesktop.NetworkManager",)),
            None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
    except GLib.Error as exc:
        raise RuntimeError("Cannot reach the system D-Bus.") from exc
    if not running:
        raise RuntimeError("NetworkManager is not running.")
    print("Gio and NetworkManager are available. Wi-Fi hardware was not tested.")


def check_optional():
    from sk_library import _tag_reader
    if _tag_reader() is None:
        print("Optional Mutagen is missing. Album browsing can use filenames.", file=sys.stderr)
    if not shutil.which("pactl"):
        print("Install pactl for shared speaker/jack switching and Spotify audio routing. "
              "Qt audio outputs are still available.", file=sys.stderr)
    print("Optional Bluetooth audio needs an adapter, BlueZ, Gio and Linux Bluetooth audio support. "
          "Use the cog → Sound to check the adapter and pair a speaker.")
    try:
        check_wifi()
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f"Wi-Fi setup needs PyGObject, Gio and NetworkManager ({exc}). "
              "Offline playback is available.", file=sys.stderr)
    try:
        import segno
    except ImportError:
        print("Install Segno for Spotify Jam QR codes.", file=sys.stderr)
    try:
        from gi.repository import Gio
        from sk_spotify import desktop_command
        from sk_spotify_setup import installer_command
        if desktop_command():
            print("Spotify desktop app detected. Sign in once for Spotify Connect.")
        else:
            installer_command()
            print("Optional Spotify installer ready. Choose Install and open Spotify in the setup wizard.")
    except RuntimeError as exc:
        print(f"Optional Spotify installer unavailable. {exc}", file=sys.stderr)
    except (ImportError, ValueError):
        print("Optional Spotify mode needs PyGObject, Gio and Qt Network.")


def nuc_entry():
    # Keep the venv launcher path. Resolving its symlink can select system Python.
    exe = str(Path(sys.executable).absolute())
    if "\n" in exe or "\r" in exe:
        raise RuntimeError("The Python path cannot contain a line break.")
    arg = "".join("\\" + c if c in ('"', "\\", "$", "`") else c for c in exe)
    arg = arg.replace("%", "%%").replace("\\", "\\\\")
    lines = shortcut.entry().splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Exec=/usr/bin/python3 "):
            args = line.removeprefix("Exec=/usr/bin/python3 ")
            lines[i] = f'Exec="{arg}" {args} --nuc'
            return "\n".join(lines) + "\n"
    raise RuntimeError("Cannot find the player command in the shortcut template.")


def xdg_dir(variable, fallback):
    base = Path(os.environ.get(variable, ""))
    return base if base.is_absolute() else Path.home() / fallback


def check_destination(path):
    if path.is_symlink() or (path.exists() and (
        not path.is_file() or path.stat().st_uid != os.getuid()
        or shortcut.MARKER.encode() not in path.read_bytes().splitlines()
    )):
        raise RuntimeError(f"Will not change an unrelated shortcut at {path}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=LOGIN)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="check the setup without writing shortcuts")
    action.add_argument("--remove-autostart", action="store_true",
                        help="remove only the managed login entry, leaving the menu and music intact")
    args = parser.parse_args(argv)
    startup = xdg_dir("XDG_CONFIG_HOME", ".config") / "autostart" / shortcut.NAME
    menu = xdg_dir("XDG_DATA_HOME", ".local/share") / "applications" / shortcut.NAME
    try:
        check_destination(startup)
        if args.remove_autostart:
            startup.unlink(missing_ok=True)
            print(f"{APP_NAME} autostart is off. The application menu entry is unchanged.")
            return 0
        check_destination(menu)
        check_player()
        check_optional()
        entry = nuc_entry()
        if args.check:
            print("Checks complete. No shortcuts changed.")
        else:
            for dest in (menu, startup):
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not shortcut.install(dest.parent, entry):
                    return 1
            print(f"Keep this folder in place. Open {APP_NAME} from the application menu to start now.")
        if not args.check:
            print(LOGIN)
        return 0
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f"NUC setup failed. {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
