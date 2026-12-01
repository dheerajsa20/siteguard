"""Tests for the diagnosis tools: dataset audit, per-class evaluation maths, pipeline diagnosis
and alert scoring. Each test plants a known problem and checks that the tool finds it."""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import audit_dataset  # noqa: E402

NAMES = ["Hardhat", "NO-Hardhat", "Person", "Safety Vest"]


def _image(seed):
    """A 320x320 picture with random blocks (different seeds look different)."""
    rng = np.random.default_rng(seed)
    img = np.zeros((320, 320, 3), np.uint8)
    for _ in range(12):
        x, y = rng.integers(0, 280, 2)
        img[y:y + 40, x:x + 40] = rng.integers(0, 255, 3)
    return img


def _make_dataset(root):
    """train: 3 good images + 1 with problems; valid: 1 copy of a training image (a leak)."""
    person = "2 0.5 0.5 0.3 0.8"                  # a tall person in the middle
    helmet = "0 0.5 0.15 0.1 0.06"                # on that person's head
    vest = "3 0.5 0.45 0.25 0.25"
    files = {
        ("train", "a"): (_image(1), [person, helmet, vest]),
        ("train", "b"): (_image(2), [person, helmet, vest]),
        ("train", "c"): (_image(3), [person, vest]),                              # helmet label forgotten
        ("train", "d"): (_image(4), [person, helmet, "1 0.5 0.15 0.1 0.06",       # helmet AND no-helmet
                                     vest, "7 0.5 0.5 0.1 0.1", "0 0.5 0.5"]),    # unknown class, broken line
        ("valid", "e"): (_image(1), [person, helmet, vest]),                      # copy of train/a
    }
    for (split, name), (img, lines) in files.items():
        os.makedirs(root / split / "images", exist_ok=True)
        os.makedirs(root / split / "labels", exist_ok=True)
        cv2.imwrite(str(root / split / "images" / f"{name}.jpg"), img)
        (root / split / "labels" / f"{name}.txt").write_text("\n".join(lines) + "\n")
    yaml_text = "train: ../train/images\nval: ../valid/images\nnc: 4\nnames: " + str(NAMES) + "\n"
    (root / "data.yaml").write_text(yaml_text)
    return root / "data.yaml"


def test_dataset_audit_finds_planted_problems(tmp_path, capsys):
    data = _make_dataset(tmp_path)
    r = audit_dataset.audit(str(data), out_dir=str(tmp_path / "out"))
    assert r["splits"]["train"]["instances"][2] == 4 and r["splits"]["train"]["images"] == 4
    problems = [p for _, _, p in r["problems"]]
    assert any("class 7 does not exist" in p for p in problems)
    assert any("instead of 5" in p for p in problems)
    assert any("without any helmet label" in p for p in problems)                 # image c
    assert any("helmet and no-helmet" in p for p in problems)                     # image d
    assert not any("without any vest label" in p for p in problems)               # every person has one
    leaks = [d for d in r["duplicates"] if d[0] != d[2]]
    assert len(leaks) == 1 and {leaks[0][0], leaks[0][2]} == {"train", "val"}     # valid/e = train/a
    assert os.path.exists(tmp_path / "out" / "problems.csv")
    assert "LEAK" in capsys.readouterr().out


def test_fingerprint_ignores_resizing_but_not_content():
    a = _image(5)
    same = audit_dataset.fingerprint(cv2.cvtColor(cv2.resize(a, (200, 200)), cv2.COLOR_BGR2GRAY))
    other = audit_dataset.fingerprint(cv2.cvtColor(_image(6), cv2.COLOR_BGR2GRAY))
    base = audit_dataset.fingerprint(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY))
    assert audit_dataset.hamming(base, np.stack([same]))[0] <= audit_dataset.NEAR_DUPLICATE_BITS
    assert audit_dataset.hamming(base, np.stack([other]))[0] > audit_dataset.NEAR_DUPLICATE_BITS


# ---------------------------------------------------------------- per-class evaluation
def test_matching_counts_correct_confused_missed_and_false():
    import evaluate
    truths = [(0, (0, 0, 10, 10)),            # helmet, found correctly
              (1, (50, 0, 60, 10)),           # bare head, but the model says "helmet"
              (1, (100, 0, 110, 10))]         # bare head, nothing found
    preds = [(0, 0.9, (0, 0, 10, 10)),
             (0, 0.8, (50, 0, 60, 11)),
             (1, 0.7, (200, 200, 210, 210))]  # no-helmet box where nothing is labelled
    tp, fp, found, confusion = evaluate.match_image(preds, truths)
    assert tp == {0: 1} and fp == {0: 1, 1: 1} and found == [True, False, False]
    assert confusion == {(0, 0): 1, (1, 0): 1, (1, "missed"): 1, ("background", 1): 1}
    rows = evaluate.confusion_rows(confusion, {0: "Hardhat", 1: "NO-Hardhat"})
    assert rows["NO-Hardhat"] == [("Hardhat", 1), ("missed", 1)]
    assert rows["background (nothing labelled)"] == [("NO-Hardhat", 1)]
    assert round(evaluate.f1(0.5, 1.0), 3) == 0.667


# ---------------------------------------------------------------- pipeline diagnosis
def _rows(n, **kw):
    base = {"helmet_why": "no helmet found", "vest_why": "vest seen", "helmet_weak": 0.0, "vest_weak": 0.0,
            "helmet_near": False, "vest_near": False, "zone_dist": None, "box": (100, 100, 200, 400),
            "frame_h": 720}
    return [dict(base, t=10 - 0.2 * i, **kw) for i in range(n)]


def test_alert_causes_point_at_the_right_stage():
    import diagnose
    alert = {"track_id": 4, "type": "no_helmet", "box": (100, 100, 200, 400)}
    assert diagnose.explain(alert, _rows(15), 0.0, 10.0)[0] == "model: no helmet found at any confidence"
    assert diagnose.explain(alert, _rows(15, helmet_weak=0.22), 0.0, 10.0)[0] == "threshold: helmet seen weakly"
    assert diagnose.explain(alert, _rows(15, helmet_near=True), 0.0, 10.0)[0].startswith("rule:")
    assert diagnose.explain(alert, _rows(15, helmet_why="model says no helmet"), 0.0, 10.0)[0] == \
        "model: says NO helmet"
    cause, detail = diagnose.explain(alert, _rows(15), 6.5, 10.0)                # ID only 3.5 s old
    assert "tracking: ID 4 appeared" in detail
    zone = {"track_id": 4, "type": "zone", "box": (100, 100, 200, 400)}
    assert diagnose.explain(zone, _rows(3, zone_dist=4.0), 0.0, 10.0)[0] == "zone: feet near the zone line"
    assert diagnose.explain(zone, _rows(3, zone_dist=4.0, box=(100, 300, 200, 720)), 0.0, 10.0)[0] == \
        "zone: feet cut off by picture edge"


def test_tracking_report_finds_renumbered_worker():
    import diagnose
    tracks = {1: {"first": 0.0, "last": 5.0, "first_box": (100, 100, 150, 300), "last_box": (200, 100, 250, 300)},
              2: {"first": 5.6, "last": 9.0, "first_box": (205, 100, 255, 300), "last_box": (300, 100, 350, 300)},
              3: {"first": 1.0, "last": 2.0, "first_box": (600, 100, 650, 300), "last_box": (600, 100, 650, 300)}}
    n, short, switches = diagnose.tracking_report(tracks, 12.5)
    assert n == 3 and short == [3] and switches == [(1, 2, 0.6)]


def test_zone_distance_inside_and_outside():
    import diagnose
    square = [[[0, 0], [100, 0], [100, 100], [0, 100]]]
    assert diagnose.zone_distance((50, 95), square) == 5
    assert diagnose.zone_distance((50, 110), square) == -10
    assert diagnose.zone_distance((50, 50), []) is None


# ---------------------------------------------------------------- alert scoring
def _diag_folder(root, clip, alerts, trace):
    import csv
    import json
    root.mkdir()
    (root / "run.json").write_text(json.dumps({"clip": clip}))
    with open(root / "alerts.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["clip", "time_s", "track_id", "type", "cause", "detail", "picture", "correct"])
        w.writeheader()
        for a in alerts:
            w.writerow({"clip": clip, "picture": "", "detail": "x", **a})
    with open(root / "trace.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["time_s", "track_id", "helmet_why", "vest_why", "zone_dist_px", "fall"])
        w.writeheader()
        w.writerows(trace)
    return str(root)


def test_scoring_against_real_events(tmp_path):
    import score_alerts
    trace = [{"time_s": t, "track_id": "1", "helmet_why": "no helmet found", "vest_why": "vest seen",
              "zone_dist_px": "", "fall": "0"} for t in (20, 21, 22)]
    trace += [{"time_s": t, "track_id": "2", "helmet_why": "hidden by worker in front", "vest_why": "",
               "zone_dist_px": "", "fall": "0"} for t in (50, 51)]
    folder = _diag_folder(tmp_path / "d1", "day.mp4", [
        {"time_s": "13.0", "track_id": "1", "type": "no_helmet", "cause": "model: no helmet found at any confidence", "correct": "y"},
        {"time_s": "30.0", "track_id": "5", "type": "no_helmet", "cause": "model: no helmet found at any confidence", "correct": ""},   # duplicate (new ID)
        {"time_s": "80.0", "track_id": "7", "type": "no_vest", "cause": "threshold: vest seen weakly", "correct": "n"},              # false alarm
    ], trace)
    truth = [{"clip": "day.mp4", "condition": "day", "type": "no_helmet", "start_s": "10", "end_s": "28"},
             {"clip": "day.mp4", "condition": "day", "type": "no_helmet", "start_s": "50", "end_s": "52"}]
    runs = score_alerts.load_runs([folder])
    text = "\n".join(score_alerts.score_marked(runs) + score_alerts.score_truth(runs, truth))
    assert "no_helmet  1/1 correct" in text and "no_vest    0/1 correct" in text
    assert "Duplicate alerts for one event: 1" in text
    assert "1 x threshold: vest seen weakly" in text
    assert "camera / rules: the worker could not be judged" in text           # the missed 50-52 s event
    assert score_alerts.prf(1, 1, 1) == (0.5, 0.5, 0.5)


# ---------------------------------------------------------------- training notebook
def test_notebook_copies_of_scripts_are_up_to_date():
    """The notebook writes audit_dataset.py and evaluate.py with %%writefile: they must be the
    same as the files in scripts/, and every code cell must be valid Python."""
    import ast
    import json
    nb = json.load(open(os.path.join(ROOT, "notebooks", "train_ppe.ipynb")))
    written = {}
    for cell in nb["cells"]:
        if cell["cell_type"] != "code":
            continue
        text = "".join(cell["source"])
        if text.startswith("%%writefile "):
            first, body = text.split("\n", 1)
            written[first.split()[1]] = body
            continue
        python = "\n".join("pass" if line.lstrip().startswith("!") else line for line in text.splitlines())
        ast.parse(python, feature_version=(3, 10))      # Kaggle / Colab may run Python 3.10
    for name in ("audit_dataset.py", "evaluate.py"):
        assert written[name].rstrip() == open(os.path.join(ROOT, "scripts", name)).read().rstrip(), \
            f"notebook copy of {name} is out of date: rebuild the notebook cells"
