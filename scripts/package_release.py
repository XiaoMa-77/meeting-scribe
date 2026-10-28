"""Create a reviewable source release without caches, recordings or secrets."""

import hashlib
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
output = root / "outputs" / "meeting-scribe-web.tar.gz"
files = [root / name for name in (
    "pyproject.toml", "README.md", "LICENSE", "CHANGELOG.md", "Dockerfile",
    "compose.yaml", ".env.example", ".dockerignore", ".gitignore", ".upstream-revision",
    "THIRD_PARTY_MODELS.md", "NOTICE",
)]
for directory in ("src", "deploy", "tests", "scripts", "docs", ".github"):
    files.extend(path for path in (root / directory).rglob("*")
                 if path.is_file() and "__pycache__" not in path.parts
                 and not any(part.endswith(".egg-info") for part in path.parts))
output.parent.mkdir(exist_ok=True)
with tarfile.open(output, "w:gz") as archive:
    for path in sorted(set(files)):
        archive.add(path, arcname="meeting-scribe/" + path.relative_to(root).as_posix())
with tarfile.open(output) as archive:
    names = archive.getnames()
    assert all(name.startswith("meeting-scribe/") and ".." not in Path(name).parts for name in names)
    assert not any(Path(name).name == ".env" or ".venv" in name or name.endswith(".wav") for name in names)
digest = hashlib.sha256(output.read_bytes()).hexdigest()
output.with_suffix(output.suffix + ".sha256").write_text(f"{digest}  {output.name}\n", encoding="ascii")
print(f"{output}\n{len(names)} files, {output.stat().st_size} bytes\nSHA256 {digest}")
