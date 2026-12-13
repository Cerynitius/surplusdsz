import os

import pytest

from surplus_node import files


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_is_mount", lambda p: True)
    d = tmp_path / "data"
    d.mkdir()
    return d


def up(root, rel, blob, chunk=4, overwrite=False):
    off, res = 0, None
    while True:
        piece = blob[off:off + chunk]
        res = files.write_chunk(root, rel, off, len(blob), piece, overwrite)
        off += len(piece)
        if res["done"]:
            return res


def test_chunked_upload_lands_in_place_and_makes_dirs(root):
    assert up(root, "a/b/c.txt", b"hello world")["received"] == 11
    assert (root / "a/b/c.txt").read_bytes() == b"hello world"
    assert not [p for p in (root / "a/b").iterdir() if p.name.startswith(files.TMP_PREFIX)]


def test_empty_file(root):
    assert files.write_chunk(root, "empty", 0, 0, b"", False)["done"]
    assert (root / "empty").read_bytes() == b""


def test_resent_chunk_rewrites_from_its_offset(root):
    files.write_chunk(root, "f", 0, 8, b"abcd", False)
    files.write_chunk(root, "f", 4, 8, b"XX", False)          # lost answer, client resends
    assert files.write_chunk(root, "f", 4, 8, b"efgh", False)["done"]
    assert (root / "f").read_bytes() == b"abcdefgh"


def test_resent_last_chunk_after_rename_is_ok(root):
    up(root, "f", b"abcdefgh")
    assert files.write_chunk(root, "f", 4, 8, b"efgh", False) == {"received": 8, "done": True}


def test_gap_is_refused(root):
    files.write_chunk(root, "f", 0, 12, b"abcd", False)
    with pytest.raises(files.FileError):
        files.write_chunk(root, "f", 8, 12, b"ijkl", False)


def test_existing_file_needs_overwrite(root):
    up(root, "f", b"one")
    with pytest.raises(files.FileError) as e:
        up(root, "f", b"two")
    assert e.value.status == 409
    up(root, "f", b"two", overwrite=True)
    assert (root / "f").read_bytes() == b"two"


def test_dotdot_and_absolute_escape_refused(root):
    with pytest.raises(files.FileError):
        files.write_chunk(root, "../x", 0, 1, b"x", False)
    files.write_chunk(root, "/x", 0, 1, b"x", False)          # leading / means the disk's root
    assert (root / "x").read_bytes() == b"x"


def test_symlinked_directory_is_not_followed(root, tmp_path):
    outside = tmp_path / "host"
    outside.mkdir()
    os.symlink(outside, root / "evil")
    with pytest.raises(files.FileError):
        up(root, "evil/pwn", b"x")
    with pytest.raises(files.FileError):
        files.listdir(root, "evil")
    assert list(outside.iterdir()) == []


def test_symlinked_temp_file_is_not_followed(root, tmp_path):
    target = tmp_path / "host-file"
    target.write_bytes(b"keep")
    os.symlink(target, root / (files.TMP_PREFIX + "f"))
    with pytest.raises(files.FileError):
        up(root, "f", b"overwritten")
    assert target.read_bytes() == b"keep"


def test_overwriting_a_symlink_replaces_the_link_not_its_target(root, tmp_path):
    target = tmp_path / "host-file"
    target.write_bytes(b"keep")
    os.symlink(target, root / "f")
    up(root, "f", b"new", overwrite=True)
    assert target.read_bytes() == b"keep"
    assert not os.path.islink(root / "f") and (root / "f").read_bytes() == b"new"


def test_listing_hides_upload_temps_and_marks_links(root, tmp_path):
    up(root, "d/x", b"12345")
    files.write_chunk(root, "half", 0, 10, b"12345", False)
    os.symlink("/etc", root / "lnk")
    got = files.listdir(root, "")
    assert [(e["name"], e["kind"]) for e in got["entries"]] == [("d", "dir"), ("lnk", "link")]
    assert files.listdir(root, "d")["entries"][0]["size"] == 5
    files.cancel(root, "half")
    assert not (root / (files.TMP_PREFIX + "half")).exists()


def test_unmounted_disk_is_never_written(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    with pytest.raises(files.FileError) as e:
        files.write_chunk(d, "f", 0, 1, b"x", False)
    assert e.value.status == 409 and not (d / "f").exists()
