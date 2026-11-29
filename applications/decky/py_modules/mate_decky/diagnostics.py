"""Write one private, bounded status report. Paths never come from RPC."""
import json
import os


def export(home, snapshot):
    status = snapshot.get("status", {})
    version = snapshot.get("version", {})
    report = {"schema": 1, "service": snapshot["state"],
              "mate": {k: version.get(k) for k in ("product", "api", "sha")},
              "status": {k: status.get(k) for k in ("connected", "session", "physical", "logical",
                                                      "count", "wake", "wake_configured")}}
    data = json.dumps(report, ensure_ascii=True, indent=2).encode()
    if len(data) > 4096:
        return {"result": "unavailable"}
    directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    filename = "CEC Injector Mate diagnostics.json"
    try:
        parent = os.open(home, directory)
        try:
            documents = os.open("Documents", directory, dir_fd=parent)
        finally:
            os.close(parent)
        try:
            temp = ".cec-mate-" + os.urandom(12).hex()
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=documents)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                os.link(temp, filename, src_dir_fd=documents, dst_dir_fd=documents, follow_symlinks=False)
            finally:
                try:
                    os.unlink(temp, dir_fd=documents)
                except FileNotFoundError:
                    pass
        finally:
            os.close(documents)
    except FileExistsError:
        return {"result": "exists"}
    except OSError:
        return {"result": "unavailable"}
    return {"result": "success"}
