"""Workspace operations. Only execute reviewed changes from server-side pending actions."""
import difflib
import os
import signal
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("MINI_DATA", BASE / "data")).resolve()
ROOTS = [Path(p).resolve() for p in os.getenv("MINI_WORKSPACES", str(BASE / "workspace")).split(os.pathsep) if p]
LIMIT = 100_000


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    ROOTS[0].mkdir(parents=True, exist_ok=True)
    for root in ROOTS:
        if not root.is_dir() or root == DATA or DATA in root.parents or root in DATA.parents:
            raise ValueError("Use separate workspace and memory directories.")


def target(root, name):
    # Reject Windows drive paths, UNC paths, alternate data streams and junctions too.
    if not name.strip() or "\\" in name or ":" in name or Path(name).is_absolute() or "\0" in name:
        raise ValueError("Use a relative path with forward slashes.")
    path = root
    for part in Path(name).parts:
        if part == ".." or part.rstrip(" .") != part or part.lower() in {".git", ".aws", ".ssh", ".env"}:
            raise ValueError("Restricted path.")
        path /= part
        if path.is_symlink() or (os.name == "nt" and (
            (os.path.isreserved(path) if hasattr(os.path, "isreserved") else path.is_reserved()) or (path.exists() and path.lstat().st_file_attributes & 1024)
        )):
            raise ValueError("Links and special paths are disabled.")
    if not path.resolve().is_relative_to(root) or path.resolve() != path:
        raise ValueError("Outside workspace.")
    if path.exists() and not path.is_dir() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Only regular files are supported.")
    return path


def read(path):
    if not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Choose a text file up to 100 KB.")
    return path.read_bytes().decode("utf-8")


def listing(root, name="."):
    entries = []
    for child in target(root, name).iterdir():
        try:
            path = target(root, child.relative_to(root).as_posix())
            entries.append(child.name + ("/" if path.is_dir() else ""))
        except (OSError, ValueError):
            continue
        if len(entries) == 300:
            break
    return sorted(entries, key=str.lower)


def atomic_write(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(text.encode())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def terminal(root, command):
    # A shell is a separate trust boundary. Only reached after explicit approval.
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "LANG") if k in os.environ}
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(command, shell=True, cwd=root, env=env, stdin=subprocess.DEVNULL,
                              stdout=output, stderr=subprocess.STDOUT, start_new_session=os.name != "nt") as child:
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], check=False)
                    child.kill()
                else:
                    os.killpg(child.pid, signal.SIGKILL)
                return "Command timed out after 30 seconds."
            output.seek(0)
            return f"Exit {child.returncode}\n" + output.read(8000).decode(errors="replace")


SPECS = {
    "list_files": ("List directory entries. Use . for root.", ["path"]),
    "read_file": ("Read a UTF-8 text file.", ["path"]),
    "search_files": ("Find filenames containing query recursively.", ["query"]),
    "create_directory": ("Create a directory.", ["path"]),
    "create_file": ("Create a new UTF-8 file with complete content.", ["path", "content"]),
    "edit_file": ("Replace a file with complete new content after approval.", ["path", "content"]),
    "delete_file": ("Delete one file after approval.", ["path"]),
    "move_file": ("Move one file to a new destination after approval.", ["path", "destination"]),
    "run_command": ("Request approval for one shell command in the workspace.", ["command"]),
}
TOOLS = [{"type": "function", "function": {
    "name": name, "description": description,
    "parameters": {"type": "object", "properties": {k: {"type": "string"} for k in keys},
                   "required": keys, "additionalProperties": False}
}} for name, (description, keys) in SPECS.items()]


def operate(root, name, args, approved=None):
    if name not in SPECS or not isinstance(args, dict) or set(args) != set(SPECS[name][1]):
        raise ValueError("Unknown tool or invalid parameters.")
    if any(not isinstance(v, str) or len(v.encode()) > LIMIT for v in args.values()):
        raise ValueError("Invalid or oversized argument.")
    if name == "run_command":
        return terminal(root, args["command"]) if approved is not None else {"preview": args["command"]}
    if name == "search_files":
        found, stack = [], ["."]
        for _ in range(300):
            if not stack or len(found) >= 100:
                break
            folder = stack.pop()
            for entry in listing(root, folder):
                rel = (Path(folder) / entry).as_posix()
                if entry.endswith("/"):
                    stack.append(rel)
                elif args["query"].casefold() in entry.casefold():
                    found.append(rel)
        return "\n".join(found[:100]) or "No matches."
    path = target(root, args["path"])
    if name == "list_files":
        return "\n".join(listing(root, args["path"])) or "Empty directory."
    if name == "read_file":
        return read(path)
    if name in ("create_file", "create_directory"):
        if name == "create_directory":
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as handle:
                handle.write(args["content"].encode())
        return "Created " + args["path"]
    before = read(path)
    if approved is None:
        preview = before
        if name == "edit_file":
            preview = "\n".join(difflib.unified_diff(before.split("\n"), args["content"].split("\n"),
                                                      "current", "proposed", lineterm=""))
        if name == "move_file":
            target(root, args["destination"])
            preview = args["path"] + " → " + args["destination"]
        return {"before": before, "preview": preview}
    if approved["before"] != before:
        raise ValueError("File changed after preview. Request a fresh approval.")
    if name == "edit_file":
        atomic_write(path, args["content"])
    elif name == "delete_file":
        path.unlink()
    else:
        dest = target(root, args["destination"])
        if os.name == "nt":
            path.rename(dest)  # Windows refuses an existing destination.
        else:
            os.link(path, dest)
            path.unlink()
    return "Completed " + name + " on " + args["path"]
