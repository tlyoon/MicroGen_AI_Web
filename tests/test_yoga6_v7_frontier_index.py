import os

from selenium_pipeline import development_academic_handoff_v6 as handoff


def test_denied_staged_directory_is_a_hold(tmp_path, monkeypatch):
    frontier = handoff.Frontier(tmp_path, tmp_path, tmp_path, tmp_path)
    folder = tmp_path / handoff.WORK_DIRECTORY
    folder.mkdir()
    real = os.scandir

    def checked(path):
        if os.fspath(path) == str(folder):
            raise PermissionError("original read denied")
        return real(path)

    monkeypatch.setattr(os, "scandir", checked)
    try:
        frontier.candidates()
    except PermissionError as exc:
        assert str(exc) == "original read denied"
    else:
        assert False, "An unreadable original directory was treated as empty"


def test_empty_and_present_staged_directories(tmp_path):
    frontier = handoff.Frontier(tmp_path, tmp_path, tmp_path, tmp_path)
    assert frontier.candidates() == []
    folder = tmp_path / handoff.WORK_DIRECTORY
    folder.mkdir()
    entry = folder / "unseen_source_requirement_v7.json"
    entry.touch()
    assert frontier.candidates() == [entry]
