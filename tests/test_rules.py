"""Run with:  python -m pytest tests -q"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import rules   # noqa: E402

PERSON = (7, 100, 100, 200, 400)          # id 7, box 100x300
HELMET_ON_HEAD = (130, 100, 170, 140, 0.9)
VEST_ON_TORSO = (100, 180, 200, 290, 0.9)


def det(helmets=(), vests=(), persons=(PERSON,)):
    return {"persons": list(persons), "helmets": list(helmets), "vests": list(vests), "ppe_model": True}


def setup_function():
    rules.reset()


def test_safe_worker_has_no_violation():
    cur = rules.current_violations(det([HELMET_ON_HEAD], [VEST_ON_TORSO]))
    assert cur[7]["types"] == set()


def test_missing_helmet_and_vest():
    cur = rules.current_violations(det())
    assert cur[7]["types"] == {"no_helmet", "no_vest"}


def test_helmet_on_ground_does_not_count():
    cur = rules.current_violations(det([(130, 380, 170, 400, 0.9)], [VEST_ON_TORSO]))
    assert "no_helmet" in cur[7]["types"]


def test_person_only_model_skips_ppe_checks():
    cur = rules.current_violations({"persons": [PERSON], "ppe_model": False})
    assert cur[7]["types"] == set()


def test_zone_uses_feet_point():
    zone_at_feet = [[[90, 380], [210, 380], [210, 420], [90, 420]]][0]
    zone_at_head = [[90, 90], [210, 90], [210, 130], [90, 130]]
    d = det([HELMET_ON_HEAD], [VEST_ON_TORSO])
    assert "zone" in rules.current_violations(d, None, [zone_at_feet])[7]["types"]
    assert "zone" not in rules.current_violations(d, None, [zone_at_head])[7]["types"]


def test_alert_only_after_persistence_and_once_per_cooldown():
    d = det([], [VEST_ON_TORSO])            # helmet missing
    fired = []
    t = 1000.0
    for step in range(50):                  # 5 seconds at 10 checks per second
        fired += [(round(t - 1000, 1), v["type"]) for v in rules.check(d, None, [], t)]
        t += 0.1
    assert len(fired) == 1
    assert fired[0][1] == "no_helmet"
    assert fired[0][0] >= config.PERSIST_SEC


def test_short_violation_is_ignored():
    t = 1000.0
    for _ in range(int(config.PERSIST_SEC * 10) - 3):     # a bit shorter than PERSIST_SEC without helmet
        assert rules.check(det([], [VEST_ON_TORSO]), None, [], t) == []
        t += 0.1
    for _ in range(40):                     # helmet back on
        assert rules.check(det([HELMET_ON_HEAD], [VEST_ON_TORSO]), None, [], t) == []
        t += 0.1


def test_negative_rule_ignores_a_missed_helmet(monkeypatch):
    """Model with NO-helmet / NO-vest classes: only what the model sees counts, so a worker
    whose helmet it simply missed (bent over, behind rebar) is not a violation."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    d = det()                                   # no helmet or vest box found on the worker...
    d["neg_classes"] = True                     # ...but the model can report bare heads
    assert rules.current_violations(d)[7]["types"] == set()
    d["no_helmets"] = [(130, 100, 170, 140, 0.8)]       # it sees a bare head on this worker
    assert rules.current_violations(d)[7]["types"] == {"no_helmet"}


def test_absence_rule_for_models_without_negative_classes(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    d = det()
    d["neg_classes"] = False
    assert rules.current_violations(d)[7]["types"] == {"no_helmet", "no_vest"}
    monkeypatch.setattr(config, "PPE_RULE", "negative")          # forced
    assert rules.current_violations(d)[7]["types"] == set()


BARE_HEAD = (130, 100, 170, 140)            # a "NO-helmet" box on worker 7's head


def neg(conf):
    d = det([], [VEST_ON_TORSO])
    d["neg_classes"] = True
    d["no_helmets"] = [(*BARE_HEAD, conf)]
    return d


def run(frames, t=1000.0, step=0.1):
    """Feed detections (one per check, 10 checks a second); return (time since start, type) of alerts."""
    fired = []
    for i, d in enumerate(frames):
        fired += [(round(i * step, 1), v["type"]) for v in rules.check(d, None, [], t + i * step)]
    return fired


def test_very_sure_bare_head_alerts_at_once(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    assert run([neg(0.9)] * 5) == [(0.1, "no_helmet")]          # second check in a row: no waiting


def test_one_sure_frame_alone_does_not_alert(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    safe = det([HELMET_ON_HEAD], [VEST_ON_TORSO])
    safe["neg_classes"] = True
    assert run([neg(0.9), safe, neg(0.9), safe, neg(0.9)] + [safe] * 20) == []


def test_less_sure_bare_head_waits_persist_sec(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    fired = run([neg(0.65)] * 30)
    assert [v for _, v in fired] == ["no_helmet"]
    assert config.PERSIST_SEC - 0.05 <= fired[0][0] <= config.PERSIST_SEC + 0.15


def test_flicker_does_not_restart_the_timer(monkeypatch):
    """The detector loses the bare head every third check: still alerts after about PERSIST_SEC."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    monkeypatch.setattr(config, "INSTANT_CONF", 1.0)            # only the timer
    empty = det([], [VEST_ON_TORSO])
    empty["neg_classes"] = True
    frames = [empty if i % 3 == 2 else neg(0.65) for i in range(30)]
    fired = run(frames)
    assert [v for _, v in fired] == ["no_helmet"]
    assert fired[0][0] <= config.PERSIST_SEC + 0.2


def test_long_gap_restarts_the_timer(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    empty = det([], [VEST_ON_TORSO])
    empty["neg_classes"] = True
    half = int(config.PERSIST_SEC * 10) - 2
    gap = int(config.PPE_GAP_SEC * 10) + 3
    assert run([neg(0.65)] * half + [empty] * gap + [neg(0.65)] * half) == []


def test_surer_helmet_beats_a_no_helmet_box(monkeypatch):
    """The model sees both a helmet (0.9) and a bare head (0.7) on the same head: trust the helmet."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    d = neg(0.7)
    d["helmets"] = [HELMET_ON_HEAD]                      # 0.9
    assert rules.current_violations(d)[7]["types"] == set()
    d["no_helmets"] = [(*BARE_HEAD, 0.95)]               # now the bare head is surer
    assert rules.current_violations(d)[7]["types"] == {"no_helmet"}


def no_helmet_seen(height=300):
    """Negative-class model, worker big enough, no helmet and no bare head found (head scarf)."""
    d = det([], [VEST_ON_TORSO], persons=[(7, 100, 100, 200, 100 + height)])
    d["neg_classes"] = True
    return d


def test_helmet_not_seen_for_seconds_is_a_violation(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    fired = run([no_helmet_seen()] * 60)
    assert [v for _, v in fired] == ["no_helmet"]
    assert config.ABSENCE_WINDOW_SEC * 0.8 - 0.05 <= fired[0][0] <= config.ABSENCE_WINDOW_SEC * 0.8 + 0.3


def test_helmet_seen_now_and_then_is_not_a_violation(monkeypatch):
    """The model finds the helmet only in every third check: still not a violation."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    tall = (7, 100, 100, 200, 400)
    with_helmet = det([HELMET_ON_HEAD], [VEST_ON_TORSO], persons=[tall])
    with_helmet["neg_classes"] = True
    frames = [with_helmet if i % 3 == 0 else no_helmet_seen() for i in range(80)]
    assert run(frames) == []


def test_small_workers_are_not_judged_by_absence(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    assert run([no_helmet_seen(height=config.ABSENCE_MIN_HEIGHT - 20)] * 60) == []


def test_absence_vote_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    monkeypatch.setattr(config, "ABSENCE_TYPES", [])
    assert run([no_helmet_seen()] * 60) == []


def test_a_weak_helmet_sign_stops_the_absence_vote(monkeypatch):
    """The model sees the helmet only weakly (0.3, below CONF): unsure, so never a 'no helmet' alarm."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    d = no_helmet_seen()
    d["helmets_any"] = [(130, 100, 170, 140, 0.3)]
    assert run([d] * 60) == []


def test_helmet_wearer_is_not_flagged_when_the_helmet_drops_out(monkeypatch):
    """Helmet clearly seen for 5 s, then the camera loses it for 4 s (glare, turned head): no alarm."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    tall = (7, 100, 100, 200, 400)
    with_helmet = det([HELMET_ON_HEAD], [VEST_ON_TORSO], persons=[tall])
    with_helmet["neg_classes"] = True
    assert run([with_helmet] * 50 + [no_helmet_seen()] * 40) == []


def test_labels_show_the_helmet_not_seen_vote(monkeypatch):
    """The video label must say 'no helmet' when the vote decided it, not only 'no vest'."""
    monkeypatch.setattr(config, "PPE_RULE", "auto")
    d = no_helmet_seen()
    d["vests"] = []                                   # no vest either: the model sees the bare torso
    d["no_vests"] = [(110, 200, 190, 300, 0.8)]
    run([d] * 40)
    assert rules.active_types()[7] == {"no_helmet", "no_vest"}
