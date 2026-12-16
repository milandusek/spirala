"""Do veřejného repa se nesmí dostat údaje z domácí instalace autora ani dokumentace výrobce."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Obecné vzory. Osobní slova (jména domén, e-maily…) patří do neverzovaného souboru
# `.private-words` (jedno slovo na řádek, je v .gitignore), aby se kontrolou samy nezveřejnily.
_PRIVATE = ROOT / ".private-words"
FORBIDDEN = ["192.168.", "energy/heating"] + (
    [w.strip().lower() for w in _PRIVATE.read_text(encoding="utf-8").splitlines() if w.strip()]
    if _PRIVATE.exists()
    else []
)
ALLOW = {
    "README.md": {"energy/heating"},
    "docs/mqtt.md": {"energy/heating"},
    "tests/data/discovery_reference.json": {"energy/heating"},
    "tests/test_ha_discovery.py": {"energy/heating"},
    "tests/test_bridge.py": {"energy/heating"},
    "tests/test_privacy.py": {"192.168.", "energy/heating"},
}


def _files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-c"], capture_output=True, text=True, cwd=ROOT, check=True)
    return [f for f in out.stdout.splitlines() if (ROOT / f).is_file()]


def test_no_private_data_in_repo():
    hits = [
        (f, w)
        for f in _files()
        for w in FORBIDDEN
        if w not in ALLOW.get(f, set())
        and w in (ROOT / f).read_text(encoding="utf-8", errors="ignore").lower()
    ]
    assert hits == []


def test_no_pdf_or_vendor_docs():
    assert [f for f in _files() if f.lower().endswith(".pdf") or "spirala.txt" in f.lower()] == []
