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

    def test_native_filenames_order_and_loose_tracks(self):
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
            ("Artist 10", "Starts Here"), ("Band", "Live"), ("Various", "Loose tracks"),
        ])
        self.assertEqual([t.title for t in albums[0].tracks], ["First", "Second", "Last"])
        self.assertEqual(albums[3].tracks[0].title, "1984")
        self.assertEqual([t.title for t in albums[4].tracks], ["Single One", "Single Two"])

    def test_fill_artists_preserves_folder_titles_and_selection_order(self):
        for folder in ("First", "Second", "Band/Record"):
            self.add(f"{folder}/02 - Later.mp3")
            self.add(f"{folder}/01 - Earlier.mp3")
        albums = library.scan([self.root])

        def read(path, easy):
            tags = {"album": ["Wrong title"], "title": ["Wrong song"], "artist": ["Zed"]}
            if path.parent.name == "Second":
                tags.update(albumartist=["Ace"], artist=[path.stem])
            return SimpleNamespace(tags=tags)

        with patch.object(library, "_tag_reader", return_value=read):
            library.fill_missing_artists(albums)
        self.assertEqual([a.caption for a in albums],
                         [("Band", "Record"), ("Zed", "First"), ("Ace", "Second")])
        for album in albums:
            self.assertEqual([t.title for t in album.tracks], ["Earlier", "Later"])

    def test_unreliable_artist_tags_leave_numbered_compilation_intact(self):
        self.add("Sampler 23/01.mp3")
        self.add("Sampler 23/02.mp3")
        for artists in (("A", "B"), ("A", None), ("2001 - Sampler 23",) * 2):
            with self.subTest(artists=artists), patch.object(library, "_tag_reader") as reader:
                reader.return_value.side_effect = [
                    SimpleNamespace(tags={"artist": [name]}) if name else ValueError() for name in artists]
                albums = library.scan([self.root])
                library.fill_missing_artists(albums)
                self.assertEqual(albums[0].caption, ("Sampler", "23"))
                self.assertEqual(albums[0].title, "Sampler 23")

    def test_compilation_captions_keep_discs_with_editions_and_years_in_titles(self):
        for title, expected in (("Sampler 23 CD 2", ("Sampler", "23 CD 2")),
                                ("Sampler Disc 1", ("Sampler", "Disc 1")),
                                ("Live 2001", ("Live 2001", ""))):
            self.assertEqual(library.Album("Various Artists", title, []).caption, expected)
        self.assertEqual(library.Album("Band", "Record 23", []).caption, ("Band", "Record 23"))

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
