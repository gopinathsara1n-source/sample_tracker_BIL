"""
Storage for the published dataset + version history.

Layout inside the data folder (local folder or a folder of a *private GitHub data repo*):
    current.csv.gz         live dataset every visitor sees
    current.json           metadata of the live dataset
    versions/<id>.csv.gz   previous live datasets (last KEEP_VERSIONS kept)
    versions/<id>.json     their metadata

Publishing archives the current version first, so "restore" is always one click away.
"""
from __future__ import annotations

import base64
import gzip
import io
import json
from pathlib import Path

import pandas as pd
import requests

from . import config as C


class StorageError(Exception):
    pass


# ----------------------------------------------------------------- serialisation
def serialize(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(df[C.ALL_COLS].to_csv(index=False, date_format="%Y-%m-%d").encode("utf-8"))
    return buf.getvalue()


def deserialize(data: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(data), compression="gzip", dtype=str, keep_default_na=False)
    for c in C.TEXT_COLS:
        df[c] = df[c].fillna("")
    for c in C.DATE_COLS:
        df[c] = pd.to_datetime(df[c].replace("", pd.NA), errors="coerce").astype("datetime64[ns]")
    for c in C.NUM_COLS:
        df[c] = pd.to_numeric(df[c].replace("", pd.NA), errors="coerce")
    for c in C.BOOL_COLS:
        df[c] = df[c].str.lower().eq("true")
    return df[C.ALL_COLS]


# ----------------------------------------------------------------- backends
class LocalBackend:
    label = "Local folder"

    def __init__(self, root: str = "data"):
        self.root = Path(root)

    def read(self, path: str):
        p = self.root / path
        return p.read_bytes() if p.exists() else None

    def write(self, path: str, data: bytes, message: str = ""):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def delete(self, path: str):
        p = self.root / path
        if p.exists():
            p.unlink()

    def list(self, prefix: str):
        p = self.root / prefix
        return sorted(x.name for x in p.iterdir() if x.is_file()) if p.exists() else []


class GitHubBackend:
    label = "GitHub repository"

    def __init__(self, token: str, repo: str, branch: str = "main", data_dir: str = "data"):
        self.repo, self.branch, self.base = repo, branch, data_dir.strip("/")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28",
                               "User-Agent": "sample-tracker"})

    def _url(self, path: str) -> str:
        return f"https://api.github.com/repos/{self.repo}/contents/{self.base}/{path}".rstrip("/")

    def _check(self, r: requests.Response, ok=(200, 201)):
        if r.status_code not in ok:
            raise StorageError(f"GitHub API {r.status_code}: {r.text[:300]}")

    def _sha(self, path: str):
        r = self.s.get(self._url(path), params={"ref": self.branch}, timeout=30)
        if r.status_code == 404:
            return None
        self._check(r)
        return r.json().get("sha")

    def read(self, path: str):
        r = self.s.get(self._url(path), params={"ref": self.branch}, timeout=60,
                       headers={"Accept": "application/vnd.github.raw+json"})
        if r.status_code == 404:
            return None
        self._check(r)
        return r.content

    def write(self, path: str, data: bytes, message: str = "update data"):
        body = {"message": message, "branch": self.branch, "content": base64.b64encode(data).decode()}
        sha = self._sha(path)
        if sha:
            body["sha"] = sha
        self._check(self.s.put(self._url(path), json=body, timeout=120))

    def delete(self, path: str):
        sha = self._sha(path)
        if sha:
            self._check(self.s.delete(self._url(path), timeout=60,
                                      json={"message": f"remove {path}", "sha": sha, "branch": self.branch}))

    def list(self, prefix: str):
        r = self.s.get(self._url(prefix), params={"ref": self.branch}, timeout=30)
        if r.status_code == 404:
            return []
        self._check(r)
        return sorted(x["name"] for x in r.json() if x.get("type") == "file")


# ----------------------------------------------------------------- store
def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if hasattr(o, "item"):
        return o.item()
    return o


class Store:
    def __init__(self, backend):
        self.b = backend

    # -- read
    def load_current(self):
        data, meta = self.b.read("current.csv.gz"), self.b.read("current.json")
        if data is None:
            return None, None
        return deserialize(data), (json.loads(meta) if meta else {})

    def list_versions(self) -> list[dict]:
        out = []
        for name in self.b.list("versions"):
            if name.endswith(".json"):
                try:
                    out.append(json.loads(self.b.read(f"versions/{name}")))
                except Exception:
                    continue
        return sorted(out, key=lambda m: m.get("id", ""), reverse=True)

    # -- write
    def _archive_current(self):
        data, meta = self.b.read("current.csv.gz"), self.b.read("current.json")
        if data is None or not meta:
            return
        vid = json.loads(meta).get("id")
        if vid and vid not in {v.get("id") for v in self.list_versions()}:
            self.b.write(f"versions/{vid}.csv.gz", data, f"archive {vid}")
            self.b.write(f"versions/{vid}.json", meta, f"archive {vid} meta")

    def _prune(self, keep: int = C.KEEP_VERSIONS):
        ids = sorted({n.split(".")[0] for n in self.b.list("versions")}, reverse=True)
        for vid in ids[keep:]:
            for ext in ("csv.gz", "json"):
                self.b.delete(f"versions/{vid}.{ext}")

    def publish(self, df: pd.DataFrame, report: dict, user: str, note: str = "") -> dict:
        vid = pd.Timestamp.now(tz="UTC").strftime("%Y%m%dT%H%M%SZ")
        meta = _jsonable({"id": vid, "published_at": pd.Timestamp.now(tz=C.TZ).isoformat(timespec="seconds"),
                          "published_by": user, "note": note, "report": report,
                          "rows": int(len(df)), "counted_rows": int(df["counted"].sum())})
        self._archive_current()
        self.b.write("current.csv.gz", serialize(df), f"publish {vid}")
        self.b.write("current.json", json.dumps(meta, indent=1).encode(), f"publish {vid} meta")
        self._prune()
        return meta

    def restore(self, vid: str, user: str) -> dict:
        data, meta = self.b.read(f"versions/{vid}.csv.gz"), self.b.read(f"versions/{vid}.json")
        if data is None or meta is None:
            raise StorageError(f"Version {vid} not found.")
        meta = json.loads(meta)
        meta["restored_by"] = user
        meta["restored_at"] = pd.Timestamp.now(tz=C.TZ).isoformat(timespec="seconds")
        self._archive_current()
        self.b.write("current.csv.gz", data, f"restore {vid}")
        self.b.write("current.json", json.dumps(meta, indent=1).encode(), f"restore {vid} meta")
        self._prune()
        return meta
