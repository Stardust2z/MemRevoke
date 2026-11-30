"""Download pinned official GGUF weights and a portable CUDA runtime into the project."""
import concurrent.futures
import argparse
import hashlib
import json
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAG = "b11778"
REPO = "Qwen/Qwen2.5-7B-Instruct-GGUF"
MODEL_REVISION = "bb5d59e06d9551d752d08b292a50eb208b07ab1f"
MODEL_FILES = [
    ("qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf", 3993201344,
     "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db"),
    ("qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf", 689872288,
     "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a"),
]
ASSETS = [
    ("llama-b11778-bin-win-cuda-12.4-x64.zip", 272054688,
     "1a6ed3f30e6f6450df31c128cbeabe68a088d1b706bea6b2e2e30de6ad5a9125"),
    ("cudart-llama-bin-win-cuda-12.4-x64.zip", 391443627,
     "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6"),
]


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(4 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def get_json(url):
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "MemRevoke-local-setup"})
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (OSError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(1)


def download(url, target, size, expected_hash):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size == size and file_hash(target) == expected_hash:
        print(f"Verified existing {target.name}", flush=True)
        return target
    part = target.with_name(target.name + ".part")
    for attempt in range(3):
        offset = part.stat().st_size if part.exists() else 0
        if offset == size:
            break
        headers = {"User-Agent": "MemRevoke-local-setup"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=45) as response:
                append = offset and response.status == 206
                count = offset if append else 0
                print(f"Downloading {target.name} at {count / 2**20:.0f}/{size / 2**20:.0f} MiB", flush=True)
                with part.open("ab" if append else "wb") as output:
                    last = count // (128 * 2**20)
                    while block := response.read(2**20):
                        output.write(block)
                        count += len(block)
                        if count // (128 * 2**20) > last:
                            print(f"  {target.name}: {count / 2**20:.0f} MiB", flush=True)
                            last = count // (128 * 2**20)
            if part.stat().st_size == size:
                break
        except (OSError, urllib.error.URLError) as exc:
            print(f"Download retry {attempt+1}: {target.name}: {type(exc).__name__}", flush=True)
            if attempt == 2:
                raise
    if part.stat().st_size != size or file_hash(part) != expected_hash:
        raise ValueError(f"Size or SHA256 mismatch: {target.name}; retained .part for inspection")
    part.replace(target)
    return target


def install_runtime():
    destination = ROOT / "runtime" / ("llama-" + TAG + "-cuda12")
    destination.mkdir(parents=True, exist_ok=True)
    for name, size, sha in ASSETS:
        archive = download(f"https://github.com/ggml-org/llama.cpp/releases/download/{TAG}/{name}",
                           ROOT / ".downloads" / name, size, sha)
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():
                resolved = (destination / member.filename).resolve()
                if destination.resolve() not in resolved.parents and resolved != destination.resolve():
                    raise ValueError("Unsafe path in release archive")
            z.extractall(destination)
    exes = list(destination.rglob("llama-server.exe"))
    if len(exes) != 1:
        raise ValueError("Cannot unambiguously locate llama-server.exe")
    manifest = {"release": TAG, "cuda": "12.4", "executable": str(exes[0].relative_to(ROOT)),
                "executable_sha256": file_hash(exes[0]),
                "archives": [{"name": n, "bytes": s, "sha256": h} for n, s, h in ASSETS]}
    (ROOT / "runtime" / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Portable runtime ready", flush=True)


def install_model():
    revision = MODEL_REVISION
    destination = ROOT / "models" / "Qwen2.5-7B-Instruct-GGUF"
    manifests = []
    for name, size, sha in MODEL_FILES:
        if Path(name).name != name:
            raise ValueError("Unexpected nested model filename")
        download(f"https://huggingface.co/{REPO}/resolve/{revision}/{name}", destination / name, size, sha)
        manifests.append({"name": name, "bytes": size, "sha256": sha})
    manifest = {"repository": REPO, "revision": revision, "quantization": "Q4_K_M", "files": manifests}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Official 7B GGUF model ready", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", help="Optional process-only HTTP proxy")
    args = parser.parse_args()
    if args.proxy:
        urllib.request.install_opener(urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": args.proxy, "https": args.proxy})))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(install_runtime), pool.submit(install_model)]
        for job in jobs:
            job.result()
