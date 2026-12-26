from pathlib import Path

import pytest

from app.evaluation import run_offline

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "pack" / "sample_conversations.jsonl"


@pytest.mark.skipif(not SAMPLES.exists(), reason="pilot pack not downloaded")
def test_sample_conversations_accuracy():
    report = run_offline(SAMPLES)
    for f in report["failures"][:10]:
        print(f["id"], f["language"], f["action"], f["detail"], f["transcript"][-2:])
    assert report["duplicate_reattempts"] == 0
    assert report["accuracy"] >= 0.95


@pytest.mark.skipif(not SAMPLES.exists(), reason="pilot pack not downloaded")
def test_accuracy_holds_on_a_flaky_tms():
    report = run_offline(SAMPLES, fail_rate=0.2, lost_rate=0.3, limit=120)
    assert report["duplicate_reattempts"] == 0
    assert report["accuracy"] >= 0.95
