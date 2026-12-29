"""G4 contract: every Python dependency install is hash-locked.

Direct pins live in requirements*.txt; installs use the generated
universal *.lock files with `pip install --require-hashes`, so a
replaced/tampered package file fails the hash check instead of
installing silently. pytest/pytest-cov are dev-only: they must stay
out of the production lock (Docker image + embedded Windows payload).

Regeneration commands are in the header of each requirements*.txt.

Run:  python -m pytest tests/test_requirements_hashes.py -q
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
FLEET = os.path.join(ROOT, "fleet-kit")

LOCKS = [
    os.path.join(FLEET, "requirements.lock"),
    os.path.join(FLEET, "requirements-dev.lock"),
    os.path.join(FLEET, "requirements-codex.lock"),
    os.path.join(ROOT, "prototype", "requirements.lock"),
]

# Install sites that must stay hash-verified.
CONSUMERS = [
    os.path.join(ROOT, ".github", "workflows", "fleet-kit.yml"),
    os.path.join(FLEET, "Dockerfile"),
    os.path.join(FLEET, "demo.sh"),
    os.path.join(ROOT, "prototype", "Dockerfile"),
    os.path.join(ROOT, "flutter-app", "windows", "build_hub_payload.ps1"),
]


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _lock_entries(path):
    """name -> (version, hash_count) for a uv/pip hashed lock file."""
    entries = {}
    current = None
    for line in _read(path).splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", line)
        if m:
            current = m.group(1).lower().replace("_", "-")
            entries[current] = [m.group(2), 0]
        elif current and "--hash=sha256:" in line:
            entries[current][1] += 1
    return entries


def _direct_pins(path):
    pins = {}
    for line in _read(path).splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;]+)$", line)
        if m:
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    return pins


def test_every_lock_entry_has_hashes():
    for lock in LOCKS:
        entries = _lock_entries(lock)
        assert entries, lock
        missing = [n for n, (_, h) in entries.items() if h == 0]
        assert not missing, f"{lock}: entries without hashes: {missing}"


def test_direct_pins_match_lock_versions():
    pairs = [
        ("requirements.txt", "requirements.lock"),
        ("requirements-codex.txt", "requirements-codex.lock"),
    ]
    for txt, lock in pairs:
        entries = _lock_entries(os.path.join(FLEET, lock))
        for name, version in _direct_pins(os.path.join(FLEET, txt)).items():
            assert name in entries, f"{name} missing from {lock}"
            assert entries[name][0] == version, (
                f"{name}: {txt} pins {version}, {lock} has {entries[name][0]}"
            )
    dev = _lock_entries(os.path.join(FLEET, "requirements-dev.lock"))
    for name, version in _direct_pins(
        os.path.join(FLEET, "requirements-dev.txt")
    ).items():
        assert dev[name][0] == version, name
    proto = _lock_entries(os.path.join(ROOT, "prototype", "requirements.lock"))
    for name, version in _direct_pins(
        os.path.join(ROOT, "prototype", "requirements.txt")
    ).items():
        assert proto[name][0] == version, name


def test_pytest_is_dev_only():
    prod = _lock_entries(os.path.join(FLEET, "requirements.lock"))
    assert "pytest" not in prod
    assert "pytest-cov" not in prod
    assert "pytest" not in _direct_pins(os.path.join(FLEET, "requirements.txt"))
    dev = _lock_entries(os.path.join(FLEET, "requirements-dev.lock"))
    assert "pytest" in dev and "pytest-cov" in dev
    # Shared packages keep identical versions in prod and dev locks.
    for name, (version, _) in prod.items():
        assert dev[name][0] == version, name


def test_install_sites_require_hashes():
    for path in CONSUMERS:
        text = _read(path)
        assert "--require-hashes" in text, path
        assert not re.search(r"pip install[^\n]*-r requirements\.txt", text), path
