"""Group size cap: /group auto-splits any cluster larger than max_group_size
into sequential '(1)','(2)' chunks. The split is a pure helper so we test it
directly, plus the endpoint clamp/default behaviour with a faked model."""
import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def srv(fake_client, monkeypatch):
    import server.server as server_module
    importlib.reload(server_module)
    monkeypatch.setattr(server_module, "client", fake_client)
    monkeypatch.setattr(server_module, "async_client", fake_client)
    monkeypatch.setattr(server_module, "or_sync", fake_client)
    monkeypatch.setattr(server_module, "or_async", fake_client)
    return server_module


def test_split_oversized_splits_into_chunks(srv):
    out = srv._split_oversized([{"name": "Data", "job_indices": list(range(10))}], 7)
    assert out == [
        {"name": "Data (1)", "job_indices": [0, 1, 2, 3, 4, 5, 6]},
        {"name": "Data (2)", "job_indices": [7, 8, 9]},
    ]


def test_split_oversized_passthrough_within_cap(srv):
    groups = [{"name": "Data", "job_indices": [0, 1, 2, 3, 4, 5, 6]}]
    assert srv._split_oversized(groups, 7) == groups


def test_split_oversized_respects_custom_max(srv):
    out = srv._split_oversized([{"name": "G", "job_indices": [0, 1, 2, 3, 4]}], 2)
    assert out == [
        {"name": "G (1)", "job_indices": [0, 1]},
        {"name": "G (2)", "job_indices": [2, 3]},
        {"name": "G (3)", "job_indices": [4]},
    ]


def test_split_oversized_only_splits_oversized(srv):
    out = srv._split_oversized([
        {"name": "A", "job_indices": [0, 1]},
        {"name": "B", "job_indices": [2, 3, 4, 5, 6, 7, 8, 9]},
    ], 7)
    assert out == [
        {"name": "A", "job_indices": [0, 1]},
        {"name": "B (1)", "job_indices": [2, 3, 4, 5, 6, 7, 8]},
        {"name": "B (2)", "job_indices": [9]},
    ]


def test_group_endpoint_caps_group_size(srv, fake_client):
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": list(range(8))}]})
    client = TestClient(srv.app)
    jobs = [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(8)]
    resp = client.post("/group", json={"jobs": jobs, "max_group_size": 7})
    assert resp.status_code == 200
    groups = resp.json()["groups"]
    assert [g["name"] for g in groups] == ["Data (1)", "Data (2)"]
    assert all(len(g["job_indices"]) <= 7 for g in groups)


def test_group_endpoint_defaults_max_to_7(srv, fake_client):
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": list(range(9))}]})
    client = TestClient(srv.app)
    jobs = [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(9)]
    resp = client.post("/group", json={"jobs": jobs})  # no max_group_size field
    assert resp.status_code == 200
    assert max(len(g["job_indices"]) for g in resp.json()["groups"]) == 7


def test_group_endpoint_clamps_out_of_range(srv, fake_client):
    fake_client.queue_json({"groups": [{"name": "Data", "job_indices": list(range(20))}]})
    client = TestClient(srv.app)
    jobs = [{"title": f"J{i}", "company": "C", "description": "d"} for i in range(20)]
    resp = client.post("/group", json={"jobs": jobs, "max_group_size": 999})
    assert resp.status_code == 200
    assert max(len(g["job_indices"]) for g in resp.json()["groups"]) == 10  # clamped to 10
