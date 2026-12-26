"""Tests for plato-room-runtime — lifecycle, middleware pipeline, hooks and metrics."""
import pytest

from plato_room_runtime import (
    EventType,
    MiddlewareResult,
    RoomConfig,
    RoomEvent,
    RoomPhase,
    RoomRuntime,
)


@pytest.fixture
def runtime():
    return RoomRuntime(RoomConfig(room_id="room1"))


def test_initial_phase_is_created(runtime):
    assert runtime.phase is RoomPhase.CREATED


def test_start_activates_room(runtime):
    runtime.start()
    assert runtime.phase is RoomPhase.ACTIVE


def test_pause_and_resume(runtime):
    runtime.start()
    runtime.pause()
    assert runtime.phase is RoomPhase.PAUSED
    runtime.resume()
    assert runtime.phase is RoomPhase.ACTIVE


def test_shutdown_terminates(runtime):
    runtime.start()
    runtime.join("agent1")
    runtime.shutdown()
    assert runtime.phase is RoomPhase.TERMINATED
    assert runtime.agents == set()


def test_join_and_leave(runtime):
    assert runtime.join("agent1") is True
    assert "agent1" in runtime.agents
    assert runtime.leave("agent1") is True
    assert runtime.leave("agent1") is False


def test_join_respects_max_agents():
    rt = RoomRuntime(RoomConfig(room_id="room1", max_agents=1))
    assert rt.join("agent1") is True
    assert rt.join("agent2") is False


def test_middleware_runs_in_order(runtime):
    order = []
    # Middleware runs in ascending `order` (lower order value first).
    runtime.add_middleware("second", lambda e, rt: order.append("second"), order=10)
    runtime.add_middleware("first", lambda e, rt: order.append("first"), order=1)
    runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert order == ["first", "second"]


def test_disabled_middleware_is_skipped(runtime):
    seen = []
    mw = runtime.add_middleware("m", lambda e, rt: seen.append(1))
    mw.enabled = False
    runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert seen == []


def test_middleware_can_transform_event(runtime):
    def transform(event, rt):
        return MiddlewareResult(pass_through=True, transformed_event=RoomEvent(event_type=EventType.TILE_CREATED))

    runtime.add_middleware("m", transform)
    results = runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert len(results) == 1


def test_middleware_can_stop_pipeline(runtime):
    seen = []
    runtime.add_middleware("stop", lambda e, rt: MiddlewareResult(pass_through=False), order=1)
    runtime.add_middleware("after", lambda e, rt: seen.append(1), order=2)
    results = runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert len(results) == 1
    assert seen == []


def test_middleware_error_is_captured(runtime):
    def boom(event, rt):
        raise RuntimeError("middleware failed")

    mw = runtime.add_middleware("m", boom)
    results = runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert results[0].error == "middleware failed"
    assert mw.error_count == 1
    assert runtime.stats["errors"] == 1


def test_remove_middleware(runtime):
    runtime.add_middleware("m", lambda e, rt: None)
    assert runtime.remove_middleware("m") is True
    assert runtime.remove_middleware("m") is False


def test_hook_is_fired(runtime):
    seen = []
    runtime.on("tile_created", lambda e: seen.append(e))
    runtime.emit(RoomEvent(event_type=EventType.TILE_CREATED))
    assert len(seen) == 1


def test_off_removes_hook(runtime):
    seen = []

    def handler(e):
        seen.append(e)

    runtime.on("tile_created", handler)
    runtime.off("tile_created", handler)
    runtime.emit(RoomEvent(event_type=EventType.TILE_CREATED))
    assert seen == []


def test_failing_hook_does_not_propagate(runtime):
    def boom(e):
        raise RuntimeError("nope")

    runtime.on("tile_created", boom)
    runtime.emit(RoomEvent(event_type=EventType.TILE_CREATED))
    assert runtime.stats["events"] >= 1


def test_recent_events(runtime):
    runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert len(runtime.recent_events()) == 1


def test_events_by_type(runtime):
    runtime.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    runtime.emit(RoomEvent(event_type=EventType.TILE_CREATED))
    assert len(runtime.events_by_type(EventType.HEARTBEAT)) == 1


def test_auto_pause_on_error_threshold():
    rt = RoomRuntime(RoomConfig(room_id="room1", auto_pause_on_error=True, error_threshold=2))

    def boom(event, runtime):
        raise RuntimeError("nope")

    rt.add_middleware("m", boom)
    rt.start()
    rt.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    rt.emit(RoomEvent(event_type=EventType.HEARTBEAT))
    assert rt.phase is RoomPhase.PAUSED


def test_stats(runtime):
    runtime.start()
    runtime.join("agent1")
    stats = runtime.stats
    assert stats["room_id"] == "room1"
    assert stats["phase"] == "active"
    assert stats["agents"] == 1
    assert stats["events"] >= 1
    assert "events_by_type" in stats
