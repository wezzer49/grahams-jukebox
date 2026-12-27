"""Run from SK Jukebox Linux with python3 -B -m unittest discover -s tests."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sk_library as library


class LibraryTests(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)

    def add(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_native_filenames_order_and_singles(self):
        self.add("Artist 10/Starts Here/01 - First.mp3")
        self.add("Artist 2/Record 10/01 - First.mp3")
        self.add("Artist 2/Record 2/10 - Last.FLAC")
        self.add("Artist 2/Record 2/2. Second.mp3")
        self.add("Artist 2/Record 2/01 First.ogg")
        self.add("Band - Live/1984.wav")
        self.add("Single One.mp3")
        self.add("Single Two.m4a")
        self.add("notes.txt")
        self.add(".Trash-1000/trash.mp3")
        self.add("System Volume Information/orphan.mp3")
        with patch.object(library, "_tag_reader", side_effect=AssertionError):
            albums = library.scan([self.root])
        self.assertEqual([(a.artist, a.title) for a in albums], [
            ("Artist 2", "Record 2"), ("Artist 2", "Record 10"),
            ("Artist 10", "Starts Here"), ("Band", "Live"), ("Various", "Singles"),
        ])
        self.assertEqual([t.title for t in albums[0].tracks], ["First", "Second", "Last"])
        self.assertEqual(albums[3].tracks[0].title, "1984")
        self.assertEqual([t.title for t in albums[4].tracks], ["Single One", "Single Two"])

    def test_artwork_priority_across_discs_and_ancestors(self):
        self.add("folder.jpg")
        self.add("Artist/Unrelated/song.mp3")
        self.add("Band/One/Disc 1/01 - Side A.mp3")
        self.add("Band/One/Disc 2/01 - Side B.mp3")
        self.add("Band/Two/song.mp3")
        fallback = self.add("Band/FOLDER.JPG")
        parent = self.add("Band/One/Artwork F.BMP")
        self.add("Band/One/cover.jpg")
        home = self.root / "Band/One/Disc 1"
        candidates = ["FoLdEr.JPG", "folder.bmp", "the FRONT.jpg", "1front.bmp",
                      "alt f.jpg", "alt f.bmp", "cover.jpg", "cover.bmp", "any.jpg",
                      "any.bmp", "folder.png"]
        for candidate in candidates:
            (home / candidate).touch()
        for candidate in candidates:
            albums = library.scan([self.root])
            self.assertEqual([a.cover for a in albums], [None, home / candidate, parent, fallback])
            (home / candidate).unlink()
        with (home / "folder.jpg").open("wb") as stream:
            stream.truncate(20 * 1024 * 1024)
        self.assertEqual(library.scan([self.root])[1].cover, parent)

    def test_unavailable_folders_symlinks_and_overlapping_roots(self):
        good = self.add("Artist/Album/01 - Song.mp3")
        self.add("Forbidden/track.mp3")
        (self.root / "loop").symlink_to(self.root)
        (self.root / "duplicate.mp3").symlink_to(good)
        scandir = os.scandir

        def guarded(path):
            if Path(path).name == "Forbidden":
                raise PermissionError
            return scandir(path)

        with patch.object(library.os, "scandir", guarded):
            albums = library.scan([good.parent, self.root, self.root, self.root / "offline"])
        self.assertEqual(albums, [library.Album("Artist", "Album", [library.Track(good, "Song")])])

    def test_tag_order_compilations_and_broken_or_missing_tags(self):
        one = self.add("Band/Record/01 - First.mp3")
        two = self.add("Band/Record/02 - Second.mp3")
        self.add("Band/Record/03 - Broken.mp3")

        def read(path, easy):
            self.assertTrue(easy)
            if path not in (one, two):
                raise ValueError("unreadable tag")
            return SimpleNamespace(tags={
                "album": ["Compilation"], "artist": ["A" if path == one else "B"],
                "title": ["Alpha" if path == one else "Beta"],
                "tracknumber": ["2/3" if path == one else "1/3"],
            })

        with patch.object(library, "_tag_reader", return_value=read):
            album, = library.scan([self.root], use_tags=True)
        self.assertEqual((album.artist, album.title), ("Various", "Compilation"))
        self.assertEqual([t.title for t in album.tracks], ["Beta (B)", "Alpha (A)", "Broken"])
        with patch.object(library, "_tag_reader", return_value=None):
            self.assertEqual(library.scan([self.root], use_tags=True), library.scan([self.root]))
