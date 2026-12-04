"""
报告存储
- GitHubStore：存到一个私有 GitHub repo（永久保存，Streamlit Cloud 推荐）
- LocalStore：存到本机 reports/ 文件夹（本机运行用；在 Streamlit Cloud 上 app 重启后会丢失）
每份报告一个 JSON 文件，另有 index.json 记录列表。
"""
import base64
import json
from pathlib import Path

import requests


def _meta(rec):
    return {k: rec.get(k) for k in ("id", "title", "created", "vid", "model")}


class LocalStore:
    persistent = False
    label = "本机文件夹"

    def __init__(self, folder="reports"):
        self.dir = Path(folder)
        self.dir.mkdir(exist_ok=True)

    def list(self):
        p = self.dir / "index.json"
        return json.loads(p.read_text("utf-8")) if p.exists() else []

    def _write_index(self, idx):
        (self.dir / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), "utf-8")

    def get(self, rid):
        p = self.dir / f"{rid}.json"
        return json.loads(p.read_text("utf-8")) if p.exists() else None

    def save(self, rec):
        (self.dir / f"{rec['id']}.json").write_text(json.dumps(rec, ensure_ascii=False), "utf-8")
        idx = [r for r in self.list() if r["id"] != rec["id"]]
        idx.insert(0, _meta(rec))
        self._write_index(idx)

    def delete(self, rid):
        (self.dir / f"{rid}.json").unlink(missing_ok=True)
        self._write_index([r for r in self.list() if r["id"] != rid])


class GitHubStore:
    persistent = True

    def __init__(self, token, repo):
        self.repo = repo
        self.label = f"GitHub：{repo}"
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })

    def _url(self, path):
        return f"https://api.github.com/repos/{self.repo}/contents/{path}"

    def _read(self, path):
        r = self.s.get(self._url(path), timeout=20)
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        d = r.json()
        if d.get("content"):
            text = base64.b64decode(d["content"]).decode("utf-8")
        else:  # 超过 1MB 的文件要用 raw 方式读取
            text = self.s.get(self._url(path), headers={"Accept": "application/vnd.github.raw"}, timeout=20).text
        return json.loads(text), d["sha"]

    def _write(self, path, obj, sha, msg):
        body = {
            "message": msg,
            "content": base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8")).decode(),
        }
        if sha:
            body["sha"] = sha
        self.s.put(self._url(path), json=body, timeout=30).raise_for_status()

    def list(self):
        idx, _ = self._read("reports/index.json")
        return idx or []

    def get(self, rid):
        rec, _ = self._read(f"reports/{rid}.json")
        return rec

    def save(self, rec):
        _, sha = self._read(f"reports/{rec['id']}.json")
        self._write(f"reports/{rec['id']}.json", rec, sha, f"保存报告 {rec.get('title', rec['id'])}")
        idx, isha = self._read("reports/index.json")
        idx = [r for r in (idx or []) if r["id"] != rec["id"]]
        idx.insert(0, _meta(rec))
        self._write("reports/index.json", idx, isha, "更新报告列表")

    def delete(self, rid):
        _, sha = self._read(f"reports/{rid}.json")
        if sha:
            self.s.delete(self._url(f"reports/{rid}.json"),
                          json={"message": f"删除报告 {rid}", "sha": sha}, timeout=30).raise_for_status()
        idx, isha = self._read("reports/index.json")
        if idx is not None:
            self._write("reports/index.json", [r for r in idx if r["id"] != rid], isha, "更新报告列表")
