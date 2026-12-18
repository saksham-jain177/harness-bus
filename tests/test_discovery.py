"""Discovery ranks surfaces, never names; unjoinable is an honest answer."""

from bus.discovery import discover, propose


def test_prefers_inject_over_boundary():
    p = propose({"id": "x", "surfaces": {
        "mcp_client": True, "http_api": "http://127.0.0.1:9000"}})
    assert (p.transport, p.wake) == ("http_api", "inject")


def test_remote_participant_polls():
    p = propose({"id": "cloud", "surfaces": {
        "remote_https": "https://host.example/mcp"}})
    assert (p.transport, p.wake) == ("remote_https", "poll")


def test_no_surface_cannot_join():
    assert propose({"id": "gui-only", "surfaces": {}}) is None
    out = discover([{"id": "gui-only", "surfaces": {}}])
    assert out[0]["proposal"] is None


def test_absent_surfaces_are_not_proposed():
    out = discover([{"id": "x", "surfaces": {
        "cli": "definitely-not-a-real-cli-xyz", "mcp_client": True}}])
    assert out[0]["proposal"]["transport"] == "mcp_client"
