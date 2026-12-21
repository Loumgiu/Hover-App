from app import perf


def test_les_performances_sont_completes_et_coherentes():
    perf.read()
    p = perf.read()
    assert 0 <= p["cpu"]["percent"] <= 100 and p["cpu"]["threads"] >= 1
    assert 0 < p["ram"]["used"] <= p["ram"]["total"]
    assert p["disks"] and all(0 <= d["used"] <= d["total"] for d in p["disks"])
    assert all(n["down"] >= 0 and n["up"] >= 0 for n in p["net"])
    assert p["gpu"] is None or p["gpu"]["name"]
