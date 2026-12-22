import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import initialize_database, transition_change_operations
from app.main import create_app
import app.main as main_module


ORIGIN = {"origin": "http://localhost"}


def make_client(tmp_path):
    database = tmp_path / "lab-data" / "experiments.sqlite3"
    return TestClient(create_app(db_path=database), base_url="http://localhost"), database


def setup_project(client, root, *, model="provider:model"):
    root.mkdir(parents=True, exist_ok=True)
    project = client.post("/api/project", json={"path": str(root)}).json()["project"]
    conversation = client.post(
        "/api/conversations",
        json={"provider_id": "provider", "model_id": model},
    ).json()["conversation"]
    return project, conversation


def propose(client, project, conversation, operations):
    return client.post(
        "/api/change-proposals",
        headers=ORIGIN,
        json={
            "project_id": project["id"],
            "conversation_id": conversation["id"],
            "operations": operations,
        },
    )


def edit_call(tool_call_id, name, arguments):
    return {"tool_call_id": tool_call_id, "name": name, "arguments": arguments}


def test_proposals_are_persisted_without_modifying_files_and_can_be_rejected(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "existing.txt"
    target.write_text("before\n", encoding="utf-8")
    client, database = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [
                edit_call("call-edit", "edit_file", {"path": "existing.txt", "content": "after\n"}),
                edit_call("call-create", "create_file", {"path": "nested/new.txt", "content": "new\n"}),
            ],
        )
        proposal = response.json()
        operation = proposal["operations"][0]
        rejected = client.post(
            f"/api/change-proposals/{proposal['proposal']['id']}/operations/{operation['id']}/reject",
            headers=ORIGIN,
        )
        reopened = client.get(f"/api/change-proposals/{proposal['proposal']['id']}")

    assert response.status_code == 201
    assert target.read_text(encoding="utf-8") == "before\n"
    assert not (root / "nested").exists()
    assert operation["original_hash"]
    assert operation["diff"]
    assert rejected.status_code == 200
    assert rejected.json()["operations"][0]["status"] == "rejected"
    assert reopened.json()["proposal"]["initiated_by"] == "local_user"
    assert reopened.json()["events"][-1]["event_type"] == "rejected"
    assert database.exists()


def test_unapproved_or_cross_origin_approval_cannot_modify_files(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"})],
        )
        proposal_id = response.json()["proposal"]["id"]
        operation_id = response.json()["operations"][0]["id"]
        missing_origin = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/approve"
        )
        cross_origin = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/approve",
            headers={"origin": "http://attacker.example"},
        )

    assert missing_origin.status_code == 403
    assert cross_origin.status_code == 403
    assert target.read_text(encoding="utf-8") == "before"


def test_approved_change_applies_once_and_undo_restores_original(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    target.chmod(0o640)
    client, _ = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"})],
        )
        proposal_id = response.json()["proposal"]["id"]
        operation_id = response.json()["operations"][0]["id"]
        applied = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/approve",
            headers=ORIGIN,
        )
        duplicate = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/approve",
            headers=ORIGIN,
        )
        undone = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/undo",
            headers=ORIGIN,
        )
        history = client.get(f"/api/change-proposals/{proposal_id}")

    assert target.read_text(encoding="utf-8") == "before"
    assert target.stat().st_mode & 0o777 == 0o640
    assert applied.status_code == duplicate.status_code == undone.status_code == 200
    assert applied.json()["operations"][0]["status"] == "applied"
    assert duplicate.json()["operations"][0]["status"] == "applied"
    assert history.json()["operations"][0]["status"] == "rolled_back"
    assert [event["event_type"] for event in history.json()["events"]][-3:] == [
        "applied",
        "undo_requested",
        "rolled_back",
    ]


def test_failed_apply_audit_rolls_back_files_and_records_recovery(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    client, _ = make_client(tmp_path)
    record_application = main_module.record_change_application
    fail_once = True

    def fail_first_application_record(*args, **kwargs):
        nonlocal fail_once
        if fail_once:
            fail_once = False
            raise sqlite3.OperationalError("database temporarily unavailable")
        return record_application(*args, **kwargs)

    monkeypatch.setattr(main_module, "record_change_application", fail_first_application_record)
    with client:
        project, conversation = setup_project(client, root)
        proposal = propose(
            client,
            project,
            conversation,
            [edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"})],
        ).json()
        response = client.post(
            f"/api/change-proposals/{proposal['proposal']['id']}/operations/{proposal['operations'][0]['id']}/approve",
            headers=ORIGIN,
        )
        history = client.get(f"/api/change-proposals/{proposal['proposal']['id']}")

    assert response.status_code == 500
    assert target.read_text(encoding="utf-8") == "before"
    assert history.json()["operations"][0]["status"] == "rolled_back"


def test_failed_undo_audit_restores_applied_file_state(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    client, _ = make_client(tmp_path)
    record_undo = main_module.record_change_undo
    fail_success_record = True

    def fail_successful_undo_record(*args, **kwargs):
        nonlocal fail_success_record
        if kwargs["success"] and fail_success_record:
            fail_success_record = False
            raise sqlite3.OperationalError("database temporarily unavailable")
        return record_undo(*args, **kwargs)

    monkeypatch.setattr(main_module, "record_change_undo", fail_successful_undo_record)
    with client:
        project, conversation = setup_project(client, root)
        proposal = propose(
            client,
            project,
            conversation,
            [edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"})],
        ).json()
        proposal_id = proposal["proposal"]["id"]
        operation_id = proposal["operations"][0]["id"]
        client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/approve",
            headers=ORIGIN,
        )
        response = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operation_id}/undo",
            headers=ORIGIN,
        )
        history = client.get(f"/api/change-proposals/{proposal_id}")

    assert response.status_code == 500
    assert target.read_text(encoding="utf-8") == "after"
    assert history.json()["operations"][0]["status"] == "applied"
    assert history.json()["events"][-1]["event_type"] == "undo_failed"


def test_batch_approval_applies_valid_operations_and_undo_is_conflict_safe(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("before", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [
                edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"}),
                edit_call("call-create", "create_file", {"path": "new/deep.txt", "content": "new"}),
            ],
        )
        proposal_id = response.json()["proposal"]["id"]
        apply_all = client.post(
            f"/api/change-proposals/{proposal_id}/approve",
            headers=ORIGIN,
        )
        created = root / "new" / "deep.txt"
        created.write_text("later user edit", encoding="utf-8")
        undo_created = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{response.json()['operations'][1]['id']}/undo",
            headers=ORIGIN,
        )
        history = client.get(f"/api/change-proposals/{proposal_id}")

    assert apply_all.status_code == 200
    assert (root / "file.txt").read_text(encoding="utf-8") == "after"
    assert created.read_text(encoding="utf-8") == "later user edit"
    assert undo_created.status_code == 409
    assert history.json()["operations"][1]["status"] == "applied"


def test_validation_failures_are_shown_and_approve_all_is_unavailable(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    client, _ = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [edit_call("call-escape", "create_file", {"path": "../outside.txt", "content": "unsafe"})],
        )
        proposal = response.json()
        apply_all = client.post(
            f"/api/change-proposals/{proposal['proposal']['id']}/approve",
            headers=ORIGIN,
        )

    assert response.status_code == 201
    assert proposal["operations"][0]["validation_error"]
    assert apply_all.status_code == 409
    assert not (tmp_path / "outside.txt").exists()


def test_validation_failed_operations_are_terminal_at_proposal_time(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("before", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [
                edit_call("call-valid", "edit_file", {"path": "file.txt", "content": "after"}),
                edit_call("call-invalid", "create_file", {"path": "../outside.txt", "content": "unsafe"}),
            ],
        )
        proposal = response.json()
        proposal_id = proposal["proposal"]["id"]
        operations = {operation["tool_call_id"]: operation for operation in proposal["operations"]}
        assert proposal["proposal"]["status"] == "proposed"
        assert operations["call-valid"]["status"] == "proposed"
        assert operations["call-invalid"]["status"] == "failed"
        assert operations["call-invalid"]["validation_error"]
        assert any(
            event["event_type"] == "validation_failed"
            and event["actor"] == "system"
            and event["operation_id"] == operations["call-invalid"]["id"]
            for event in proposal["events"]
        )
        assert not (tmp_path / "outside.txt").exists()

        applied = client.post(
            f"/api/change-proposals/{proposal_id}/operations/{operations['call-valid']['id']}/approve",
            headers=ORIGIN,
        )
        history = client.get(f"/api/change-proposals/{proposal_id}")
        final_operations = {
            operation["tool_call_id"]: operation for operation in history.json()["operations"]
        }

    assert response.status_code == 201
    assert applied.status_code == 200
    assert (root / "file.txt").read_text(encoding="utf-8") == "after"
    assert not (tmp_path / "outside.txt").exists()
    assert final_operations["call-invalid"]["status"] == "failed"
    assert history.json()["proposal"]["status"] == "failed"
    assert all(
        operation["status"] != "proposed" for operation in history.json()["operations"]
    )


def test_approved_but_unapplied_operation_can_be_rejected_after_interruption(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    client, database = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        proposal = propose(
            client,
            project,
            conversation,
            [edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"})],
        ).json()
        operation = proposal["operations"][0]
        assert transition_change_operations(
            database,
            proposal["proposal"]["id"],
            [operation["id"]],
            expected_status="proposed",
            new_status="approved",
            actor="local_user",
        )
        response = client.post(
            f"/api/change-proposals/{proposal['proposal']['id']}/operations/{operation['id']}/reject",
            headers=ORIGIN,
        )

    assert response.status_code == 200
    assert response.json()["operations"][0]["status"] == "rejected"
    assert target.read_text(encoding="utf-8") == "before"


def test_stale_original_and_protected_paths_cannot_be_applied(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        response = propose(
            client,
            project,
            conversation,
            [
                edit_call("call-edit", "edit_file", {"path": "file.txt", "content": "after"}),
                edit_call("call-protected", "delete_file", {"path": "app.py"}),
            ],
        )
        proposal = response.json()
        target.write_text("changed after review", encoding="utf-8")
        stale = client.post(
            f"/api/change-proposals/{proposal['proposal']['id']}/operations/{proposal['operations'][0]['id']}/approve",
            headers=ORIGIN,
        )
        invalid = client.post(
            f"/api/change-proposals/{proposal['proposal']['id']}/operations/{proposal['operations'][1]['id']}/approve",
            headers=ORIGIN,
        )

    assert stale.status_code == 409
    assert target.read_text(encoding="utf-8") == "changed after review"
    assert invalid.status_code == 409


def test_proposal_history_survives_database_initialization_and_checks_project_association(tmp_path):
    root = tmp_path / "project"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    client, database = make_client(tmp_path)

    with client:
        project, conversation = setup_project(client, root)
        other_project = client.post("/api/project", json={"path": str(other)}).json()["project"]
        wrong_project = propose(
            client,
            other_project,
            conversation,
            [edit_call("call-create", "create_file", {"path": "file.txt", "content": "new"})],
        )
        restored_project = client.post("/api/project", json={"path": str(root)}).json()["project"]
        response = propose(
            client,
            restored_project,
            conversation,
            [edit_call("call-create", "create_file", {"path": "file.txt", "content": "new"})],
        )
        proposal_id = response.json()["proposal"]["id"]

    initialize_database(database)
    with make_client(tmp_path)[0] as reopened:
        detail = reopened.get(f"/api/change-proposals/{proposal_id}")

    assert wrong_project.status_code == 409
    assert response.status_code == 201
    assert detail.status_code == 200
    assert detail.json()["proposal"]["conversation_id"] == conversation["id"]
    assert sqlite3.connect(database).execute(
        "PRAGMA foreign_key_list(change_operations)"
    ).fetchall()


def test_invalid_proposal_payloads_are_rejected(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation = setup_project(client, root)
        missing_operation = client.post(
            "/api/change-proposals",
            headers=ORIGIN,
            json={
                "project_id": project["id"],
                "conversation_id": conversation["id"],
                "operations": [],
            },
        )
        unknown_tool = propose(
            client,
            project,
            conversation,
            [{"tool_call_id": "bad", "name": "run_shell", "arguments": {}}],
        )

    assert missing_operation.status_code == 422
    assert unknown_tool.status_code == 422
