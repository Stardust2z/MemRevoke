"""Fetch pinned upstream benchmark inputs; verify Git blob IDs before writing."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import requests

DATA = Path(__file__).resolve().parents[1] / "data"
STB = "aa4ed9f4737ad98bd706663f01d63623c3427812"
ARENA = "da1a37c8b19280e18627ca01cf368195a5e1d92e"
REPO = "THUNLP-MT/StableToolBench"


def get(url):
    response = requests.get(url, timeout=(10, 60))
    response.raise_for_status()
    return response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hf-host", choices=["huggingface.co", "hf-mirror.com"],
                        default="huggingface.co")
    host = parser.parse_args().hf_host
    tree = get(f"https://api.github.com/repos/{REPO}/git/trees/{STB}?recursive=1").json()
    entries = []
    for item in tree["tree"]:
        path = item["path"]
        if path.startswith("solvable_queries/test_instruction/") and path.endswith(".json"):
            url = f"https://raw.githubusercontent.com/{REPO}/{STB}/{path}"
            entries.append(("stabletoolbench/" + Path(path).name, url, item["sha"]))
    tree = get(f"https://{host}/api/datasets/ZexueHe/memoryarena/tree/{ARENA}?recursive=true").json()
    for item in tree:
        path = item["path"]
        if path.endswith("data.jsonl"):
            url = f"https://{host}/datasets/ZexueHe/memoryarena/resolve/{ARENA}/{path}"
            entries.append(("memoryarena/" + path, url, item["oid"]))
    if len(entries) != 11:
        raise RuntimeError("Unexpected pinned benchmark tree")

    def fetch(entry):
        name, url, expected = entry
        target = DATA / "upstream" / name
        content = target.read_bytes() if target.exists() else get(url).content
        header = f"blob {len(content)}".encode() + bytes([0])
        if hashlib.sha1(header + content).hexdigest() != expected:
            raise ValueError(f"Git object mismatch: {name}")
        count = (sum(1 for line in content.splitlines() if json.loads(line) is not None)
                 if name.endswith(".jsonl") else len(json.loads(content)))
        target.parent.mkdir(exist_ok=True, parents=True)
        if not target.exists():
            target.write_bytes(content)
        return dict(file=name, records=count, download=url, git_blob=expected,
                    sha256=hashlib.sha256(content).hexdigest())

    with ThreadPoolExecutor(5) as pool:
        manifest = list(pool.map(fetch, entries))
    (DATA / "upstream" / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print([(row["file"], row["records"]) for row in manifest])


if __name__ == "__main__":
    main()
