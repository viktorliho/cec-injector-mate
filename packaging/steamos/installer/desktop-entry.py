# Appended to the shared verifier by packaging/release/desktop.py.
import base64
from urllib.parse import unquote, urlsplit


def desktop_path(location):
    # Desktop Entry %k can expand to a local path or a file URI.
    if location.startswith("/"):
        return Path(location)
    uri = urlsplit(location)
    require(uri.scheme == "file" and uri.netloc in ("", "localhost") and
            uri.path.startswith("/") and not uri.query and not uri.fragment,
            "Save the installer locally and open it from Desktop Mode")
    return Path(unquote(uri.path))


def open_desktop(path, verify_only):
    require(os.geteuid() != 0, "Open this installer as the Desktop Mode user")
    prerequisites()
    release = json.loads(INVENTORY)
    development = release["channel"] == "development"
    expected, = [r for r in release["artifacts"] if r["component"] == "installer"]
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        public = stage / "key.pem"
        public.write_bytes(PUBLIC_KEY)
        check_key(public, FINGERPRINT)
        archive = stage / ARCHIVE
        with path.open("rb") as source, archive.open("xb") as output:
            header = source.read(64 * 1024)
            marker = b"\n# MATE PAYLOAD\n"
            require(marker in header, "Missing installer payload")
            source.seek(header.index(marker) + len(marker))
            for line in iter(lambda: source.readline(515), b""):
                require(line.startswith(b"#") and line.endswith(b"\n"), "Invalid installer payload")
                output.write(base64.b64decode(line[1:-1], validate=True))
                require(output.tell() <= expected["size"], "Oversized installer payload")
        version = verify_payload(release, archive, public, stage, development)
        print("Verified CEC Injector Mate", version, flush=True)
        if not verify_only:
            launch_verified(stage, FINGERPRINT, development)


try:
    require(sys.argv[2:] in ([], ["--verify-only"]), "Unknown installer option")
    verify_only = sys.argv[2:] == ["--verify-only"]
    open_desktop(desktop_path(sys.argv[1]), verify_only)
    if not verify_only and sys.stdin.isatty():
        input("Press Enter to close.")
except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError) as error:
    print("Installation stopped:", error, file=sys.stderr)
    if sys.stdin.isatty():
        input("Press Enter to close.")
    sys.exit(1)
