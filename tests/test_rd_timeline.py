from quantumn.web.rd_timeline import timeline


def test_interruption_is_not_a_completed_checkpoint(tmp_path):
    directory = tmp_path/"trace"/"__session__"/"0"
    directory.mkdir(parents=True)
    (directory/"1_coding").write_bytes(b"saved")
    (directory/"2_running.tmp").write_bytes(b"partial")
    (directory/"4_record").touch()
    state = {"status":"cancelled", "stopped_at":"2026-12-16T16:08:41+08:00",
             "workflow_events":[{"round":1,"node":"trading","at":"2026-12-16T07:34:00Z"},
                                {"round":1,"node":"rd_research","at":"2026-12-16T07:52:00Z"}],
             "progress":{"events":[dict(round=1,stage="running",kind="start",at="2026-12-16T08:08:27Z")]}}
    t = timeline(tmp_path,state)
    assert t["current"]=="running"
    assert t["stages"][0]["duration_ms"]==1080000
    assert t["stages"][4]["duration_ms"]==14000
    assert t["stages"][4]["state"]=="cancelled"
    assert t["last_saved"]["stage"]=="coding"
    assert not t["resume_round"] and not t["resume_batches"]


def test_new_round_does_not_reuse_previous_durations(tmp_path):
    state={"status":"running","checkpoint_round":1,"workflow_events":[
        dict(round=1,node="trading",at="2026-12-16T08:00:00Z"),
        dict(round=2,node="trading",at="2026-12-16T08:01:00Z")]}
    current=timeline(tmp_path,state)
    assert current["round"]==2 and current["resume_round"]==1
    assert current["stages"][0]["duration_ms"] is None
    assert current["stages"][0]["state"]=="running"
