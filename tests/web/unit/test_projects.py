"""src/server/domain/projects.py: the projects, their files and their plugins' settings."""
from domain import projects  # noqa: E402


def test_the_projects_are_the_files_in_their_directory(tmp_path):
    listing = tmp_path / "projects"
    listing.mkdir()
    for name in ("beta", "alpha"):
        (listing / f"{name}.json").write_text("{}")
    (listing / ".alpha.json.x1").write_text("")  # a save in progress
    (listing / "notes.txt").write_text("")
    assert projects.projects(listing) == ["alpha", "beta"]
    assert projects.projects(tmp_path / "none") == []
