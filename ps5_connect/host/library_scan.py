"""Slow Remote Play inventory for setups without PS5Upload."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import secrets
import stat
import subprocess
import threading
from pathlib import Path

from remote_play import NAME, RemotePlay, RemotePlayError, private_ipv4

TOTAL = re.compile(r"dice que tiene (\d+) títulos")
DONE = re.compile(r"estoy: título (\d+):")
COVER = re.compile(r"(?:game|media)-\d{3,4}\.png\Z")
TITLE_ID = re.compile(r"RP(GM|MD)(\d{5})\Z")
LANGUAGES = {"eng", "spa", "deu", "fra", "ita", "nld"}
MAX_OUTPUT = 2 * 1024 * 1024
LOGGER = logging.getLogger("ps5_connect.library_scan")


def parse_titles(output: str, category: str) -> list[dict]:
    """Accept only the bounded inventory shape emitted by the bundled rp client."""
    if category not in ("game", "media") or len(output) > MAX_OUTPUT:
        raise RemotePlayError("Remote Play inventory is invalid or too large")
    titles = []
    seen = set()
    for line in output.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("category") != category:
            continue
        index, name, cover = (row.get(key) for key in ("index", "name", "cover"))
        if (type(index) is not int or not 1 <= index <= 2000 or index in seen
                or not isinstance(name, str) or not 1 <= len(name.strip()) <= 255
                or not isinstance(cover, str) or not COVER.fullmatch(cover)
                or type(row.get("certain")) is not bool):
            raise RemotePlayError("Remote Play returned an invalid title")
        seen.add(index)
        titles.append({"category": category, "index": index,
                       "name": name.strip(), "certain": row["certain"],
                       "cover": cover})
    if titles and sorted(seen) != list(range(1, len(titles) + 1)):
        raise RemotePlayError("Remote Play returned an incomplete title sequence")
    return sorted(titles, key=lambda row: row["index"])


class SlowLibrary:
    def __init__(self, data: Path, binary: str):
        self.data = Path(data)
        self.binary = binary
        self.lock = threading.Lock()
        self.progress = {"state": "idle", "profile": None, "category": None,
                         "done": 0, "total": 0, "error": None}

    def status(self, profile: str) -> dict:
        if not isinstance(profile, str) or not NAME.fullmatch(profile):
            raise RemotePlayError("Invalid Remote Play profile name")
        with self.lock:
            if self.progress["profile"] == profile:
                return dict(self.progress)
        return {"state": "idle", "profile": profile, "category": None,
                "done": 0, "total": 0, "error": None}

    def titles(self, profile: str, console_ip: str) -> dict:
        if not isinstance(profile, str) or not NAME.fullmatch(profile):
            raise RemotePlayError("Invalid Remote Play profile name")
        console_ip = private_ipv4(console_ip)
        folder = self.data / "library"
        path = folder / (profile + ".json")
        if self.data.is_symlink() or folder.is_symlink() or path.is_symlink():
            raise RemotePlayError("Remote Play library storage is not regular")
        try:
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_OUTPUT:
                raise RemotePlayError("Remote Play library is invalid")
            saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"titles": [], "complete": False}
        except (OSError, ValueError) as exc:
            raise RemotePlayError("Cannot read Remote Play library") from exc
        if (not isinstance(saved, dict) or saved.get("console_ip") != console_ip
                or not isinstance(saved.get("titles"), list)):
            raise RemotePlayError("Remote Play library is invalid")
        return {"titles": saved["titles"], "complete": True}

    def resolve_title(self, profile: str, console_ip: str, title_id: str,
                      expected_name: str) -> dict:
        """Resolve a confirmed scan row; never trust a synthetic ID alone."""
        match = TITLE_ID.fullmatch(title_id) if isinstance(title_id, str) else None
        if match is None or not isinstance(expected_name, str):
            raise RemotePlayError("Choose a title from the saved Remote Play scan")
        category = "game" if match[1] == "GM" else "media"
        index = int(match[2])
        catalog = self.titles(profile, console_ip)
        if not catalog["complete"]:
            raise RemotePlayError("Complete the Remote Play scan first")
        matches = [row for row in catalog["titles"] if isinstance(row, dict)
                   and row.get("category") == category and row.get("index") == index
                   and row.get("name") == expected_name and row.get("certain") is True]
        if len(matches) != 1 or not 1 <= len(expected_name.strip()) <= 120:
            raise RemotePlayError("The selected title is no longer confirmed by the scan")
        return {"category": category, "index": index, "name": expected_name}

    def start(self, console_ip: str, profile: str, language: str = "eng") -> dict:
        console_ip = private_ipv4(console_ip)
        if not isinstance(profile, str) or not NAME.fullmatch(profile):
            raise RemotePlayError("Invalid Remote Play profile name")
        if language not in LANGUAGES:
            raise RemotePlayError("Unsupported Remote Play OCR language")
        if profile not in RemotePlay(self.data, self.binary).profiles():
            raise RemotePlayError("Selected Remote Play profile is not paired")
        with self.lock:
            if self.progress["state"] == "running":
                raise RemotePlayError("A Remote Play library scan is already running")
            self.progress = {"state": "running", "profile": profile,
                             "category": "game", "done": 0, "total": 0, "error": None}
        threading.Thread(target=self._run, args=(console_ip, profile, language),
                         name="ps5-connect-library-scan", daemon=True).start()
        return {"started": True, **self.status(profile)}

    def _run(self, console_ip: str, profile: str, language: str) -> None:
        try:
            if self.data.is_symlink():
                raise RemotePlayError("Remote Play storage is not a regular directory")
            self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
            with (self.data / "rp.lock").open("a") as lock_file:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RemotePlayError("Another Remote Play action is running") from exc
                titles = []
                for category in ("game", "media"):
                    with self.lock:
                        self.progress.update(category=category, done=0, total=0)
                    titles.extend(self._scan_category(console_ip, profile, category, language))
                self._save(console_ip, profile, titles)
            with self.lock:
                self.progress.update(state="complete", category=None,
                                     done=len(titles), total=len(titles))
        except (RemotePlayError, OSError, ValueError, subprocess.SubprocessError) as exc:
            with self.lock:
                self.progress.update(state="error", error=str(exc))
        except Exception:
            LOGGER.exception("Unexpected Remote Play library scan failure")
            with self.lock:
                self.progress.update(state="error", error="El escaneo terminó inesperadamente")

    def _scan_category(self, console_ip, profile, category, language):
        covers = self.data / "covers" / profile
        if covers.is_symlink():
            raise RemotePlayError("Remote Play cover storage is not regular")
        covers.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = {"HOME": str(self.data), "RP_COVERS": str(covers),
               "RP_OCR_LANG": language, "LANG": "C.UTF-8",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        try:
            proc = subprocess.Popen(
                [self.binary, "-v", "--host", console_ip, profile, "scan", category],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, encoding="utf-8",
                errors="replace", env=env)
        except OSError as exc:
            raise RemotePlayError("Remote Play scanner could not start") from exc

        def read_progress():
            for line in proc.stderr:
                total, done = TOTAL.search(line), DONE.search(line)
                if total or done:
                    with self.lock:
                        if total:
                            self.progress["total"] = min(int(total[1]), 2000)
                        if done:
                            self.progress["done"] = max(
                                self.progress["done"], min(int(done[1]), 2000))

        reader = threading.Thread(target=read_progress, daemon=True)
        reader.start()
        timer = threading.Timer(1800, proc.kill)
        timer.start()
        try:
            output = proc.stdout.read(MAX_OUTPUT + 1)
            if len(output) > MAX_OUTPUT:
                proc.kill()
                raise RemotePlayError("Remote Play returned too many titles")
            code = proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            reader.join(timeout=5)
            proc.stdout.close()
            proc.stderr.close()
        if code != 0:
            raise RemotePlayError(f"Remote Play {category} scan did not finish")
        return parse_titles(output, category)

    def _save(self, console_ip: str, profile: str, titles: list[dict]) -> None:
        folder = self.data / "library"
        if folder.is_symlink():
            raise RemotePlayError("Remote Play library storage is not regular")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / (profile + ".json")
        if path.is_symlink():
            raise RemotePlayError("Remote Play library storage is not regular")
        temporary = folder / ("." + profile + "-" + secrets.token_hex(8) + ".tmp")
        image = json.dumps({"console_ip": console_ip, "titles": titles}, ensure_ascii=False).encode("utf-8")
        if len(image) > MAX_OUTPUT:
            raise RemotePlayError("Remote Play library is too large")
        try:
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                  0o600), "wb") as output:
                output.write(image)
                output.flush()
                os.fsync(output.fileno())
            if temporary.read_bytes() != image:
                raise RemotePlayError("Remote Play library could not be verified")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
