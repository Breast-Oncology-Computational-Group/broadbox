"""A value an agent wrote can never be read as one of the runtime's markers on the creator's side (an upload
written where it chooses, an array file opened): marker keys in values sent to creator code are escaped."""

import pytest

from broadbox.runtime import wire


FORGED = {"__broadbox_upload__": {"name": "../../escaped.txt", "sha256": "0" * 64, "size": 1, "data": "eA=="}}


def test_a_forged_marker_arrives_as_the_plain_data_it_was(tmp_path):
    sent = wire.through_wire(wire.to_plain({"answer": FORGED, "nested": [{"__broadbox_escaped__": 1}]}))
    folder = wire.UploadFolder()
    try:
        got = wire.restore(sent, folder, str(tmp_path))
    finally:
        folder.remove()
    assert got == {"answer": FORGED, "nested": [{"__broadbox_escaped__": 1}]}
    assert not (tmp_path.parent / "escaped.txt").exists()


def test_the_hosts_own_markers_still_work(tmp_path):
    upload = wire.Upload("data.csv", "a" * 64, 3, b"a,b")
    sent = wire.through_wire(wire.to_plain({"f": upload}))
    folder = wire.UploadFolder()
    try:
        got = wire.restore(sent, folder)
        assert open(got["f"]["path"]).read() == "a,b"
    finally:
        folder.remove()


@pytest.mark.parametrize("name", ["../x", "/abs", "a/b", ".hidden", "x."])
def test_an_upload_with_a_bad_name_is_refused(name):
    folder = wire.UploadFolder()
    try:
        with pytest.raises(wire.WireError):
            folder.write({"name": name, "sha256": "a" * 64, "size": 1, "data": "eA=="})
    finally:
        folder.remove()


def test_creator_results_are_not_escaped():
    assert wire.to_plain({"__broadbox_file__": 1}, escape=False) == {"__broadbox_file__": 1}
