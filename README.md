# Graham’s Jukebox

A Linux music player for a jukebox cabinet with a USB keypad. Browse up to four album covers at a time. Open an album to see its tracks, choose a song by number and queue up to ten more. Playback stops after the final request.

The player works offline with **your own music**. This repository contains the source, an icon, setup files and tests. It includes no songs, cover art, prerecorded sounds or personal settings.

## Try it on a Linux desktop

Use Python 3.11 or newer with virtual environment support and a working Qt Multimedia backend. From the project folder, run

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B sk_jukebox.py --setup
```

Use the setup wizard to teach the cabinet keys and choose Classic, Midnight, Vinyl, Flipbook, Original Pub, Starlight or Orbit. For later desktop launches, run `.venv/bin/python -B sk_jukebox.py`.

### Use an existing folder

1. Put your audio files in a music folder outside this checkout. A layout like `Music/Album/01 - Title.flac` works well. Put a `folder.jpg` or `cover.png` alongside the tracks for a cover.
2. Click the cog or press **F12**. Under **Music**, choose **Add folder…**, select the top music folder and save. The player scans subfolders and reads the tracks in place.
3. Press **F5** after adding more files. You can also enable tag reading or scan drives mounted by your desktop under `/media` or `/run/media`. Extract ZIP files before scanning.

Every launch starts with an empty queue and no song playing. The player remembers your music folders, theme, controls, queue limit and sound settings. Settings live in `$XDG_CONFIG_HOME/sk-jukebox-linux/`, normally `~/.config/sk-jukebox-linux/`.

## Browse albums

Each album appears once as you turn the pages. The last page shows only the remaining albums. Choose **O → Themes → Original Pub** to see the printed cards. Press **Save** to keep the theme.

**Original Pub** shows four album slots on two angled panels. Each panel holds a cover above and below a pair of paper track lists. Type the album number to light its strip in gold. All four cards stay in place. Type the track number to highlight the song, then press the tick to play or queue it. When the request is accepted, the highlight clears and the same page is ready for a new album number. Tap **C** to erase one digit or, with the track field empty, to choose another album. The arrows turn whole pages. On albums with more than 20 tracks, the list scrolls inside the selected card.

The other themes keep your choice of two or four covers under **Player → Albums per page**.

The artist appears above the album title. With folder names enabled, the player checks for a consistent artist in the audio tags when the folder gives no artist. This keeps folder titles and selection numbers intact. Numbered compilations show the series above the edition and disc.

## Set the queue length

Open **O → Player → Maximum songs waiting**, choose **1 to 10** and save. The default is three waiting songs plus the one playing. Lowering the limit keeps existing requests and blocks new ones until there is room.

In Flipbook, Original Pub, Starlight and Orbit, **Up Next** numbers the waiting songs in playback order. With ten waiting, the panel shows **1–3**, **4–6**, **7–9**, then **10** alone, changing every five seconds before returning to the first three. Long titles scroll sideways together. Short titles and position numbers stay still. Click **Up Next** or **Track List** to open the full queue.

## Browse long track lists

Open an album and leave the controls idle for two seconds. A list that extends beyond the screen scrolls down, pauses at the end, then returns to the top. Short lists stay still. Type the track number to pause the list. Only a complete number highlights a track. Pressing the tick with an empty field briefly shows a keypad hint. Up and Down, the mouse wheel and clicks on the list cannot pick a song.

## Starlight and Orbit

Press **O → Themes** to preview either cabinet. Use **Save** to keep it or **Cancel** to return to your previous theme. The arrows change pages. Type an album number, then a track number, and press the tick. The disc lands on the player or in **Up Next**, and the album page is ready for the next request.

**Starlight** rolls the sleeves on a mechanical drum. While music plays, lamps chase across the chrome surround, a vinyl record spins and two needles show bass and treble levels.

**Orbit** reveals albums in bands of light around an eclipse. Watch the glints travel along the rings and the spectrum move with the music.

## Update the player

Press **O**, then open **Updates → Check for updates**. Check the commit shown and choose **Install update** if you trust it. You can keep listening during the check and download. **Restart player** stops playback and clears the queue. You can also wait until the next start.

The player keeps your music, settings and local sounds in place. If a new build fails before its first successful start, the previous build remains selected for the next launch. To go back later, choose **Restore previous version** and restart. Playback and rollback work offline.

To publish an update, push tested player changes to [the main branch](https://github.com/wezzer49/grahams-jukebox/tree/main). The player checks only when asked. It compares the installed code with the latest commit, so documentation changes alone do not trigger an update. Anyone who can change that branch can supply executable code. Keep write access restricted.

Install a build with the Updates tab once on each device. In-app updates cover top-level `sk_*.py` player modules except the local launcher `sk_boot.py`. Changes to the launcher, dependencies, installers or bundled assets require a separate installation.

## Pick another track

At **Select album and track**, type the album number, then the track number. Pressing the tick alone on the album grid shows a number-key hint for three seconds. Typing dismisses it immediately.

Track digits appear beside the album number in Original Pub and beside **Track listing** in other themes. Press **Select** or **Enter** to confirm the track. In Original Pub, Starlight and Orbit, enter an album number and a track number for each new request, even for another song on the same album. In the other themes, the album stays open so you can enter just the next track number. Each tap of **C** erases one typed digit. With **14** entered, tap C to get **1**, then tap again to clear the track field. One more tap returns to the same album page. Hold **C** for two seconds to skip the current song. A hold leaves any digits you are typing in place.

The square **0–9** keys say **Choose album** on the grid and **Choose track** inside an album. Press **O** or click the cog for settings. Use the two round arrow buttons in the footer to turn pages. The square red tick means **Select**. The dark **C** key shows **Cancel / Return**. Hold it to skip the current song. To remove a song, open the queue with **L**, highlight the song and press **Enter**.

Choose individual tracks starting at **01**. When the last requested song ends, playback stops.

In Flipbook, Original Pub, Starlight and Orbit, selecting a song sends the disc from the sleeve to the player if it starts straight away, or to its numbered position in **Up Next** if it has to wait. A new request reveals its group for five seconds before the display cycles on.

## Import albums from a USB drive

1. Put each album in its own folder, with numbered tracks and a cover such as `folder.jpg` or `cover.png`. Keep the album folders side by side. Extract any ZIP files first.
2. Connect the drive and open it in the file manager if Linux has not mounted it. Open **Cog → Music → Scan for albums**. Use **Choose folder…** for a specific folder or a drive outside the standard mount locations.
3. Review the covers and track counts. Clear any unwanted selections. If no usable image or embedded cover is found, the album starts unticked. Tick it to accept the record sleeve shown in the preview.
4. Press **Enter** on **Add** to copy the selection. Use **Tab** to move between controls and **Space** to tick or untick an album. The percentage measures bytes written, including the covers. **100%** means the copy is finished.
5. Leave the drive connected while the player ejects it. Wait for **Safe to remove USB** and check the drive name before unplugging. If a file is in use, close it and choose **Retry eject**. For a single drive containing only existing albums, **Eject USB** is available without repeating the import.

The player stores confirmed copies in its local `Music` folder and refreshes the library. Closing settings keeps them. Automatic eject uses Linux UDisks and requires a verified, single-volume USB mount. It never forces an unmount. With an unrecognised drive, missing system tools or a partial import, keep the drive connected until it has been safely unmounted.

The scan skips identical sets of tracks, including renamed files. For FLAC with a valid stored audio checksum it also recognises the same audio after tag changes. Different files sharing an album title start unticked so you can decide whether to keep another edition. Different encodings with different titles may still appear as new albums.

**Play directly from mounted USB drives** is a separate option. Leave it off for import-only use. To keep demonstration albums alongside an imported library, add the local `Demo Music` folder under **Music** and save.

## Keyboard controls

| Action | Default control |
| --- | --- |
| Browse album pages | Left and right arrows |
| Pick a song | Type the displayed album number, then the track number, then Enter |
| Correct a number | Tap C once per digit |
| Back to albums | Tap C with a blank track field |
| Skip the current song | Hold C or press N |
| View the queue | L or `*` |
| Find an artist, album or track | F |
| Pause or resume | P |
| Volume | Page Up and Page Down |
| Options | O or F12 |
| Full screen | F11 |

Use three digits for the album and two for the track. For album **001** and track **07**, press **001**, then **07**, then the tick. Follow the numbers on screen for libraries over 999 albums or albums with more than 99 tracks.

## Cabinet setup

Run `.venv/bin/python -B install_nuc.py --check` to check the desktop without installing shortcuts. To start at desktop login, run `.venv/bin/python -B install_nuc.py` from a permanent folder. To remove automatic startup, add `--remove-autostart`. The desktop must log in for this to work.

Cabinet mode (`--nuc`) keeps HDMI for video. Use **Sound** to select a USB device, analogue jack or Bluetooth speaker. Shared audio routing needs `pactl`. Bluetooth needs BlueZ and desktop audio support. Install the system Python GObject bindings with Gio for desktop services, including NetworkManager for Wi-Fi. The optional WirePlumber configuration is for a dedicated account. Check the comments and your device names before using it.

For optional local sounds, supply your own `speaker-check.wav`, `page-turn.wav`, `Greetings/ready.wav` and `Greetings/welcome.wav` beside the program in those relative locations. Restart the player after adding them. The sound settings offer available greetings. These files stay outside version control.

## Test without a music collection

Install FFmpeg with the `libmp3lame` encoder, then run

```sh
.venv/bin/python -B run_tests.py
```

The runner creates short noise and silence samples and simple colour tiles in a temporary directory. It runs the player offscreen with audio output disabled and isolated settings. The temporary files are removed after the run. Real cabinet wiring and speaker pairing still need a hardware check.
