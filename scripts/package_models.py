"""Bundle cached models for the small native server without downloading weights."""

import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
hub = Path.home() / ".cache" / "huggingface" / "hub" / "models--Systran--faster-whisper-base"
snapshot = hub / "snapshots" / (hub / "refs" / "main").read_text().strip()
destination = root / "outputs" / "lecture-models.tar.gz"
with tarfile.open(destination, "w:gz", compresslevel=1, dereference=True) as archive:
    for folder, name in ((snapshot, "whisper-base"), (root / "outputs" / "opus-en-zh-int8-ct46", "opus-en-zh-int8")):
        for path in sorted(folder.iterdir()):
            if path.is_file() and not path.name.startswith("."):
                archive.add(path, arcname=f"models/{name}/{path.name}")
print(f"{destination}: {destination.stat().st_size} bytes")
