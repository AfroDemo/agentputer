import hashlib

import pytest

from app.filesystem import FileToolError, ProjectFilesystem


def make_filesystem(root, **kwargs):
    root.mkdir(parents=True, exist_ok=True)
    return ProjectFilesystem(root, max_file_size=1024, **kwargs)


def test_create_edit_patch_and_delete_are_proposals_until_applied(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    original = root / "src" / "app.py"
    original.write_text("before\nkeep\n", encoding="utf-8")
    filesystem = make_filesystem(root)

    edit = filesystem.propose_change(
        "edit_file",
        {"path": "src/app.py", "content": "after\nkeep\n"},
    )
    patch = filesystem.propose_change(
        "apply_patch",
        {"path": "src/app.py", "old_text": "keep\n", "new_text": "retained\n"},
    )
    create = filesystem.propose_change(
        "create_file",
        {"path": "new/deep/file.txt", "content": "new file\n"},
    )
    delete = filesystem.propose_change("delete_file", {"path": "src/app.py"})

    assert edit["status"] == patch["status"] == create["status"] == delete["status"] == "proposed"
    assert edit["original_hash"] == hashlib.sha256(b"before\nkeep\n").hexdigest()
    assert edit["added_lines"] == edit["removed_lines"] == 1
    assert patch["proposed_content"] == "before\nretained\n"
    assert create["original_hash"] is None
    assert delete["original_content"] == "before\nkeep\n"
    assert original.read_text(encoding="utf-8") == "before\nkeep\n"
    assert not (root / "new").exists()


def test_apply_is_atomic_for_one_operation_and_undo_restores_original(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "app.py"
    target.write_text("before\n", encoding="utf-8")
    target.chmod(0o640)
    filesystem = make_filesystem(root)
    proposal = filesystem.propose_change(
        "edit_file",
        {"path": "app.py", "content": "after\n"},
    )

    applied = filesystem.apply_changes([proposal])

    assert target.read_text(encoding="utf-8") == "after\n"
    assert target.stat().st_mode & 0o777 == 0o640
    filesystem.undo_change(applied[0])
    assert target.read_text(encoding="utf-8") == "before\n"
    assert target.stat().st_mode & 0o777 == 0o640


def test_create_supports_nested_directories_and_delete_is_undoable(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    filesystem = make_filesystem(root)

    creation = filesystem.propose_change(
        "create_file",
        {"path": "a/b/new.txt", "content": "hello\n"},
    )
    applied_create = filesystem.apply_changes([creation])[0]
    created = root / "a" / "b" / "new.txt"
    assert created.read_text(encoding="utf-8") == "hello\n"
    filesystem.undo_change(applied_create)
    assert not created.exists()

    original = root / "remove.txt"
    original.write_text("restore me\n", encoding="utf-8")
    deletion = filesystem.propose_change("delete_file", {"path": "remove.txt"})
    applied_delete = filesystem.apply_changes([deletion])[0]
    assert not original.exists()
    filesystem.undo_change(applied_delete)
    assert original.read_text(encoding="utf-8") == "restore me\n"


def test_stale_proposals_and_existing_create_targets_are_rejected(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("original", encoding="utf-8")
    filesystem = make_filesystem(root)
    edit = filesystem.propose_change("edit_file", {"path": "file.txt", "content": "proposed"})
    target.write_text("changed outside the proposal", encoding="utf-8")

    with pytest.raises(FileToolError, match="changed since"):
        filesystem.apply_changes([edit])
    assert target.read_text(encoding="utf-8") == "changed outside the proposal"

    with pytest.raises(FileToolError, match="already exists"):
        filesystem.propose_change("create_file", {"path": "file.txt", "content": "new"})


def test_undo_refuses_to_overwrite_subsequent_changes(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    filesystem = make_filesystem(root)
    proposal = filesystem.propose_change("edit_file", {"path": "file.txt", "content": "after"})
    applied = filesystem.apply_changes([proposal])[0]
    target.write_text("later edit", encoding="utf-8")

    with pytest.raises(FileToolError, match="changed after"):
        filesystem.undo_change(applied)
    assert target.read_text(encoding="utf-8") == "later edit"


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("edit_file", {"path": "../outside.txt", "content": "x"}),
        ("delete_file", {"path": "/tmp/outside.txt"}),
        ("create_file", {"path": "bad//path", "content": "x"}),
        ("apply_patch", {"path": "file.txt", "old_text": "x", "new_text": "y"}),
        ("run_shell", {}),
    ],
)
def test_invalid_paths_tools_and_non_unique_patch_targets_are_rejected(tmp_path, name, arguments):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("x x", encoding="utf-8")
    filesystem = make_filesystem(root)

    with pytest.raises(FileToolError):
        filesystem.propose_change(name, arguments)


def test_symlinks_exclusions_and_protected_application_paths_are_rejected(tmp_path):
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "file.txt").write_text("outside", encoding="utf-8")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    (root / ".env").write_text("secret", encoding="utf-8")
    protected = root / "lab-data"
    protected.mkdir()
    (protected / "experiments.sqlite3").write_text("database", encoding="utf-8")
    filesystem = make_filesystem(root, protected_paths=(protected,))

    for path in ("escape/file.txt", ".env", "lab-data/experiments.sqlite3"):
        with pytest.raises(FileToolError):
            filesystem.propose_change("delete_file", {"path": path})


@pytest.mark.parametrize(
    "content",
    ["x" * 1025, "\ud800", "\x00binary"],
)
def test_invalid_or_oversized_content_is_rejected(tmp_path, content):
    root = tmp_path / "project"
    root.mkdir()
    filesystem = make_filesystem(root)

    with pytest.raises(FileToolError):
        filesystem.propose_change("create_file", {"path": "new.txt", "content": content})


def test_existing_binary_or_invalid_utf8_files_cannot_be_edited(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "binary.dat").write_bytes(b"\x00binary")
    (root / "encoding.txt").write_bytes(b"\xff")
    filesystem = make_filesystem(root)

    for path in ("binary.dat", "encoding.txt"):
        with pytest.raises(FileToolError):
            filesystem.propose_change("edit_file", {"path": path, "content": "replacement"})


def test_failed_batch_rolls_back_prior_file_changes(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    filesystem = make_filesystem(root)
    first = filesystem.propose_change("edit_file", {"path": "one.txt", "content": "changed one"})
    second = filesystem.propose_change("edit_file", {"path": "two.txt", "content": "changed two"})
    apply_one = filesystem._apply_change

    def fail_second(operation):
        if operation["path"] == "two.txt":
            raise FileToolError("apply_failed", "simulated write failure")
        return apply_one(operation)

    monkeypatch.setattr(filesystem, "_apply_change", fail_second)
    with pytest.raises(FileToolError, match="rolled back"):
        filesystem.apply_changes([first, second])

    assert (root / "one.txt").read_text(encoding="utf-8") == "one"
    assert (root / "two.txt").read_text(encoding="utf-8") == "two"
