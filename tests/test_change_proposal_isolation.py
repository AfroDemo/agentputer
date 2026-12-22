from fastapi.testclient import TestClient

from app.main import create_app


ORIGIN = {"origin": "http://localhost"}


def make_client(tmp_path):
    database = tmp_path / "lab-data" / "experiments.sqlite3"
    return TestClient(create_app(db_path=database), base_url="http://localhost"), database


def setup_project(client, root):
    root.mkdir(parents=True, exist_ok=True)
    project = client.post("/api/project", json={"path": str(root)}).json()["project"]
    conversation = client.post(
        "/api/conversations",
        json={"provider_id": "provider", "model_id": "provider:model"},
    ).json()["conversation"]
    return project, conversation


def create_conversation(client):
    return client.post(
        "/api/conversations",
        json={"provider_id": "provider", "model_id": "provider:model"},
    ).json()["conversation"]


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


def edit_call(tool_call_id, path, content):
    return {"tool_call_id": tool_call_id, "name": "create_file", "arguments": {"path": path, "content": content}}


def list_for(client, conversation_id=None):
    url = "/api/change-proposals"
    if conversation_id is not None:
        url += f"?conversation_id={conversation_id}"
    return client.get(url).json()["proposals"]


def approve(client, proposal_id):
    return client.post(f"/api/change-proposals/{proposal_id}/approve", headers=ORIGIN)


def reject_operation(client, proposal_id, operation_id):
    return client.post(
        f"/api/change-proposals/{proposal_id}/operations/{operation_id}/reject",
        headers=ORIGIN,
    )


def test_new_conversation_dock_data_excludes_previous_pending(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation_a = setup_project(client, root)
        propose(client, project, conversation_a, [edit_call("c1", "a.txt", "a\n")])
        conversation_b = create_conversation(client)

        a_proposals = list_for(client, conversation_a["id"])
        b_proposals = list_for(client, conversation_b["id"])

        assert len(a_proposals) == 1
        assert a_proposals[0]["status"] == "proposed"
        assert b_proposals == []


def test_returning_to_conversation_restores_pending(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation_a = setup_project(client, root)
        propose(client, project, conversation_a, [edit_call("c1", "a.txt", "a\n")])
        conversation_b = create_conversation(client)

        assert list_for(client, conversation_b["id"]) == []
        restored = list_for(client, conversation_a["id"])
        assert len(restored) == 1
        assert restored[0]["status"] == "proposed"


def test_pending_proposals_are_not_deleted_by_switching(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation_a = setup_project(client, root)
        proposal = propose(client, project, conversation_a, [edit_call("c1", "a.txt", "a\n")]).json()
        conversation_b = create_conversation(client)

        project_wide = list_for(client)
        assert any(p["id"] == proposal["proposal"]["id"] for p in project_wide)
        assert len(list_for(client, conversation_a["id"])) == 1
        assert len(list_for(client, conversation_b["id"])) == 0


def test_project_isolation_between_projects(tmp_path):
    project_a_root = tmp_path / "project-a"
    project_b_root = tmp_path / "project-b"
    client, _ = make_client(tmp_path)
    with client:
        project_a, conversation_a = setup_project(client, project_a_root)
        propose(client, project_a, conversation_a, [edit_call("c1", "a.txt", "a\n")])

        client.post("/api/project", json={"path": str(project_b_root)})
        project_b, conversation_b = setup_project(client, project_b_root)
        propose(client, project_b, conversation_b, [edit_call("c2", "b.txt", "b\n")])

        assert len(list_for(client, conversation_a["id"])) == 1
        assert all(p["id"] != list_for(client, conversation_b["id"])[0]["id"] for p in list_for(client, conversation_a["id"]))
        assert len(list_for(client, conversation_b["id"])) == 1

        client.post("/api/project", json={"path": str(project_a_root)})
        project_a_wide = list_for(client)
        assert all(p["id"] != list_for(client, conversation_b["id"])[0]["id"] for p in project_a_wide)

        client.post("/api/project", json={"path": str(project_b_root)})
        project_b_wide = list_for(client)
        assert len(project_b_wide) == 1
        assert all(p["project_path"] == project_b["path"] for p in project_b_wide)


def test_approval_and_rejection_stay_scoped_to_their_conversation(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation_a = setup_project(client, root)
        proposal_a = propose(client, project, conversation_a, [edit_call("c1", "a.txt", "a\n")]).json()
        conversation_b = create_conversation(client)
        proposal_b = propose(client, project, conversation_b, [edit_call("c2", "b.txt", "b\n")]).json()

        approved = approve(client, proposal_a["proposal"]["id"])
        assert approved.status_code == 200
        assert approved.json()["proposal"]["status"] == "applied"

        assert list_for(client, conversation_a["id"])[0]["status"] == "applied"
        assert list_for(client, conversation_b["id"])[0]["status"] == "proposed"

        rejected = reject_operation(
            client,
            proposal_b["proposal"]["id"],
            proposal_b["operations"][0]["id"],
        )
        assert rejected.status_code == 200
        assert list_for(client, conversation_b["id"])[0]["status"] == "rejected"
        assert list_for(client, conversation_a["id"])[0]["status"] == "applied"


def test_pending_proposals_persist_across_refetch(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation_a = setup_project(client, root)
        propose(client, project, conversation_a, [edit_call("c1", "a.txt", "a\n")])
        first = list_for(client, conversation_a["id"])
        second = list_for(client, conversation_a["id"])
        assert len(first) == 1
        assert first[0]["id"] == second[0]["id"]
        assert first[0]["status"] == second[0]["status"] == "proposed"


def test_inbox_is_project_wide_but_dock_is_conversation_scoped(tmp_path):
    root = tmp_path / "project"
    client, _ = make_client(tmp_path)
    with client:
        project, conversation_a = setup_project(client, root)
        propose(client, project, conversation_a, [edit_call("c1", "a.txt", "a\n")])
        conversation_b = create_conversation(client)
        propose(client, project, conversation_b, [edit_call("c2", "b.txt", "b\n")])

        project_wide = list_for(client)
        assert len(project_wide) == 2
        assert {p["conversation_id"] for p in project_wide} == {conversation_a["id"], conversation_b["id"]}

        assert len(list_for(client, conversation_a["id"])) == 1
        assert len(list_for(client, conversation_b["id"])) == 1