# Graham’s Jukebox

A Linux music player for a jukebox cabinet with a USB keypad. Browse four albums at a time, choose a song by number and leave up to three more waiting. Once the queue runs out, the player continues through the current album.

The player works offline with **your own music**. This repository contains the source, an icon, setup files and tests. It includes no songs, cover art, prerecorded sounds or personal settings.

## Try it on a Linux desktop

Use Python 3.11 or newer with virtual environment support and a working Qt Multimedia backend. From the project folder, run

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B sk_jukebox.py --setup
```

Use the setup wizard to teach the cabinet keys and choose Classic, Midnight, Vinyl or Flipbook. You can skip Spotify. For later desktop launches, run `.venv/bin/python -B sk_jukebox.py`.

### Add an album

1. Put your audio files in a music folder outside this checkout. A layout like `Music/Artist/Album/01 - Title.flac` works well. Put a `folder.jpg` or `cover.png` alongside the tracks for a cover.
2. Click the cog or press **F12**. Under **Music**, choose **Add folder…**, select the top music folder and save. The player scans subfolders and reads the tracks in place.
3. Press **F5** after adding more files. You can also enable tag reading or scan drives mounted by your desktop under `/media` or `/run/media`. Extract ZIP files before scanning.

Settings and the saved queue live in `$XDG_CONFIG_HOME/sk-jukebox-linux/`, normally `~/.config/sk-jukebox-linux/`.

### Keyboard controls

| Action | Default control |
| --- | --- |
| Browse album pages | Left and right arrows |
| Pick a song | Type the displayed album number, then the track number, then Enter |
| Back to albums | Tap C |
| Clear waiting songs | Hold C for two seconds |
| Queue / singles / find | L / slash / F |
| Pause or resume / next | P / N |
| Volume | Page Up and Page Down |
| Settings / help / full screen | F12 / H / F11 |

For example, with ten albums, type **01**, then **02**, then **Enter** for the second song on the first album. Album numbers expand as the library grows. Use the numbers shown on screen.

## Cabinet setup

Run `.venv/bin/python -B install_nuc.py --check` to check the desktop without installing shortcuts. To start at desktop login, run `.venv/bin/python -B install_nuc.py` from a permanent folder. To remove automatic startup, add `--remove-autostart`. The desktop must log in for this to work.

Cabinet mode (`--nuc`) keeps HDMI for video. Use **Sound** to select a USB device, analogue jack or Bluetooth speaker. Shared audio routing needs `pactl`. Bluetooth needs BlueZ and desktop audio support. Install the system Python GObject bindings with Gio for desktop services, including NetworkManager for Wi-Fi. The optional WirePlumber configuration is for a dedicated account. Check the comments and your device names before using it.

For optional local sounds, supply your own `speaker-check.wav`, `page-turn.wav`, `Greetings/ready.wav` and `Greetings/welcome.wav` beside the program in those relative locations. Restart the player after adding them. The sound settings offer available greetings. These files stay outside version control.

## Optional Spotify mode

Use your own Spotify desktop installation and account. On supported x86-64 systems the wizard can install the client through Flatpak on request. The included Flathub reference is a text file pointing to the installer. Spotify runs separately and supplies the audio.

Use **F8** to switch modes. Start a Jam in Spotify and paste its invite with **Ctrl+V** while in Spotify mode to show the QR code. Treat an active invite as private. The local music library works independently.

## Test without a music collection

Install FFmpeg with the `libmp3lame` encoder, then run

```sh
.venv/bin/python -B run_tests.py
```

The runner creates short noise and silence samples and simple colour tiles in a temporary directory. It runs the player offscreen with audio output disabled and isolated settings. The temporary files are removed after the run. Real cabinet wiring and speaker pairing still need a hardware check.
