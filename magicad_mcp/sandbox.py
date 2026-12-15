"""Isolated test drawings. Never write into a source tree."""

import hashlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path


def home():
    return Path(os.environ["LOCALAPPDATA"]) / "MagiCAD-MCP" / "copies"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def local_file(name, extensions):
    p = Path(name)
    if (
        not p.is_absolute()
        or p.suffix.lower() not in extensions
        or not re.fullmatch(r"[a-zA-Z]:", p.drive)
        or ":" in str(p)[2:]
    ):
        raise ValueError(f"Expected an absolute local path with extension {extensions}")
    import win32file

    if win32file.GetDriveType(p.anchor) != win32file.DRIVE_FIXED:
        raise ValueError("Only local fixed drives supported")
    p = p.resolve(strict=True)
    if (
        len(p.drive) != 2
        or ":" in str(p)[2:]
        or not p.is_file()
        or p.suffix.lower() not in extensions
        or win32file.GetDriveType(p.anchor) != win32file.DRIVE_FIXED
    ):
        raise ValueError("Only ordinary local files supported")
    return p


def prepare(dwg, epj):
    source = local_file(dwg, {".dwg"})
    project = local_file(epj, {".epj"})
    qpd = local_file(project.with_suffix(".qpd"), {".qpd"})
    files = [source, project, qpd]
    if project.with_suffix(".lin").exists():
        files.append(local_file(project.with_suffix(".lin"), {".lin"}))
    folder = home() / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    # Windows TEMP / LOCALAPPDATA can use an 8.3 alias for the user profile.
    # Store canonical paths just like local_file() will return on validation.
    folder = folder.resolve(strict=True)
    hashes = {}
    created = []
    try:
        for src in files:
            dest = folder / src.name
            before = digest(src)
            with src.open("rb") as f, dest.open("xb") as out:
                created.append(dest)
                shutil.copyfileobj(f, out)
            if digest(dest) != before or digest(src) != before:
                raise RuntimeError(f"Copy verification failed for {src.name}")
            hashes[src.name] = before
        meta = {
            "source": str(source),
            "dwg": str(folder / source.name),
            "epj": str(folder / project.name),
            "hashes": hashes,
        }
        with (folder / "copy.json").open("x", encoding="utf-8") as out:
            created.append(folder / "copy.json")
            json.dump(meta, out, ensure_ascii=False, indent=2)
    except Exception:
        for item in created:
            item.unlink(missing_ok=True)
        folder.rmdir()
        raise
    return meta


def validate_copy(dwg, project):
    path = local_file(dwg, {".dwg"})
    folder = path.parent
    if (
        folder.parent != home().resolve()
        or not re.fullmatch("[0-9a-f]{32}", folder.name)
        or path.stat().st_nlink != 1
    ):
        raise ValueError("Editing is restricted to isolated drawings from magicad_prepare_copy")
    info = json.loads((folder / "copy.json").read_text(encoding="utf-8"))
    epj = local_file(project, {".epj"})
    if (
        path != Path(info["dwg"]).resolve(strict=True)
        or epj != Path(info["epj"]).resolve(strict=True)
        or epj.parent != folder
        or path == Path(info["source"])
        or path.name not in info["hashes"]
    ):
        raise ValueError("DWG / MagiCAD project mismatch")
    for item in (epj, epj.with_suffix(".qpd")):
        if item.resolve(strict=True).parent != folder or item.stat().st_nlink != 1:
            raise ValueError("External or linked MagiCAD project")
    return info
