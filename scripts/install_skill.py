"""Deploy this skill to a project without copying local CAD files or exports."""
from argparse import ArgumentParser
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
NAME = "cad-landscape-color-plan"
TARGETS = {
    "antigravity": ".agents/skills",
    "codex": ".agents/skills",
    "claude-code": ".claude/skills",
    "openclaw": ".agents/skills",
}


def plain_path(base, relative, *, directory=False):
    # A directory junction on Windows can redirect a copy outside the project.
    path = base
    for index, part in enumerate(relative.parts):
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"Refusing a linked path: {path}")
        if (directory or index < len(relative.parts) - 1) and not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(path)
    return path


def check_references(files):
    """Resolve this skill's inline Markdown links against the installed tree."""
    included = {path.as_posix() for path in files}
    if len({name.casefold() for name in included}) != len(files):
        raise ValueError("Repeated package path")
    for doc in files:
        if doc.suffix.lower() != ".md":
            continue
        fence = None
        for line in (ROOT / doc).read_text(encoding="utf-8-sig").splitlines():
            marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
            if marker and not fence:
                fence = marker[1]
            elif fence:
                if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                    fence = None
            else:
                for raw in re.findall(r"\]\(([^)\n]+)\)", line):
                    url = urlsplit(raw.strip().strip("<>"))
                    if url.scheme or url.netloc or not url.path:
                        continue
                    target = posixpath.normpath(posixpath.join(doc.parent.as_posix(), unquote(url.path)))
                    if target not in included:
                        raise ValueError(f"Missing package link in {doc}: {raw}")


def payload():
    manifest = Path("agents/skill-files.txt")
    lines = plain_path(ROOT, manifest).read_text(encoding="utf-8").splitlines()
    files = []
    for entry in lines:
        path = PurePosixPath(entry)
        if (not path.parts or path.is_absolute() or ".." in path.parts or
                "\\" in entry or ":" in entry or entry != str(path)):
            raise ValueError(f"Invalid package path: {entry!r}")
        if not plain_path(ROOT, path).is_file():
            raise FileNotFoundError(f"Missing package file: {entry}")
        files.append(path)
    if not {"SKILL.md", "agents/openai.yaml", manifest.as_posix()}.issubset(lines):
        raise ValueError("Incomplete skill manifest")
    check_references(files)
    return files


def install(workspace, agent, check_only=False):
    base = workspace.resolve(strict=True)
    if not base.is_dir():
        raise NotADirectoryError(base)
    files = payload()
    locations = dict.fromkeys(TARGETS.values()) if agent == "all" else [TARGETS[agent]]
    pending = []
    for relative in locations:
        target = plain_path(base, Path(relative) / NAME, directory=True)
        if target.exists():
            for f in files:
                current = plain_path(target, f)
                if not current.is_file() or current.read_bytes() != (ROOT / f).read_bytes():
                    raise FileExistsError(f"Local installation differs at {current}. "
                                          "Review and move the existing skill before updating.")
            print(f"Verified {target}")
        elif check_only:
            raise FileNotFoundError(f"Not installed: {target}")
        else:
            pending.append(target)

    # Preflight all locations first. Publish only complete folders on the same volume.
    for target in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent, prefix=".install-") as temp:
            stage = Path(temp) / NAME
            for f in files:
                dest = stage / f
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / f, dest)
            stage.rename(target)
        print(f"Installed {target}")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path, help="Existing project root")
    parser.add_argument("--agent", choices=["all", *TARGETS], default="all",
                        help="Antigravity, Codex and OpenClaw share .agents/skills")
    parser.add_argument("--check", action="store_true", help="Verify package files without writing")
    args = parser.parse_args()
    try:
        install(args.workspace, args.agent, args.check)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
