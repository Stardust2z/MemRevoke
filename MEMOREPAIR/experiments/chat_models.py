"""Pinned GGUF profiles for the paired server experiments."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from experiments.travel_corrections import ROOT

PROFILES = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
DEFAULT_PROFILES = ("qwen7b-fp16", "qwen14b", "mistral24b")
MODELS_DIR = ROOT.parent / "models"
BGE = "bge-small-en-v1.5-q8_0"
BGE_SHA = "ec38e8da142596baa913124ae50550de284b6916bf59577ef2f0cb9660c2f514"
BGE_REPO = "CompendiumLabs/bge-small-en-v1.5-gguf"
BGE_REV = "d32f8c040ea3b516330eeb75b72bcc2d3a780ab7"


def default_server():
    import os
    if os.name == "nt":
        return ROOT.parent / "runtime/llama-b11778-cuda12/llama-server.exe"
    return Path(shutil.which("llama-server") or "llama-server")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def resolve_profile(name, models_dir, gpu_layers=99):
    profile = PROFILES[name]
    directory = models_dir / name
    extra = ["--jinja", "--split-mode", "layer", "--gpu-layers", str(gpu_layers),
             "--flash-attn", "off"]
    weights = []
    for f in profile["files"]:
        path = directory / f["name"]
        # Byte size is an optional fast check; every file must match its pinned SHA-256.
        if (not path.is_file() or ("size" in f and path.stat().st_size != f["size"])
                or digest(path) != f["sha256"]):
            raise ValueError(f"Missing or invalid pinned model file: {path}")
        if path.suffix == ".jinja":
            extra.extend(["--chat-template-file", str(path)])
        else:
            weights.append(path)
    return sorted(weights)[0], extra


def add_chat_arguments(cli):
    cli.add_argument("--chat-profile", choices=PROFILES, help="Load an exact local GGUF revision")
    cli.add_argument("--models-dir", type=Path, default=MODELS_DIR)
    cli.add_argument("--weights", type=Path, help="Custom chat GGUF (first shard if split)")
    cli.add_argument("--model", help="Custom model alias or external chat service model ID")
    cli.add_argument("--gpu-layers", type=int, help="GPU layers for a pinned local chat profile")


def chat_settings(cli, args, legacy_model):
    if args.chat_profile:
        if args.weights or args.model or getattr(args, "chat_url", None):
            cli.error("--chat-profile selects its own local weights, chat template and model ID")
        layers = 99 if args.gpu_layers is None else args.gpu_layers
        if layers < 0:
            cli.error("--gpu-layers must be nonnegative")
        try:
            weights, extra = resolve_profile(args.chat_profile, args.models_dir.resolve(), layers)
        except (OSError, ValueError) as error:
            cli.error(str(error))
        info = dict(profile=args.chat_profile, **PROFILES[args.chat_profile], gpu_layers=layers,
                    split_mode="layer", flash_attn="off", context_size=8192)
        return args.chat_profile, weights, extra, info
    if args.gpu_layers is not None:
        cli.error("--gpu-layers requires --chat-profile")
    legacy_weights = MODELS_DIR / "Qwen2.5-7B-Instruct-GGUF/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"
    return args.model or legacy_model, args.weights or legacy_weights, [], None


def download(names, directory):
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as error:
        raise SystemExit("Install the downloader: python -m pip install huggingface_hub") from error
    for name in names:
        profile = PROFILES[name]
        for entry in profile["files"]:
            hf_hub_download(repo_id=profile["repo"], revision=profile["revision"],
                            filename=entry["name"], local_dir=directory / name)
    hf_hub_download(repo_id=BGE_REPO, revision=BGE_REV, filename=BGE + ".gguf", local_dir=directory)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("download",))
    cli.add_argument("--models-dir", type=Path, default=MODELS_DIR)
    cli.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(DEFAULT_PROFILES))
    args = cli.parse_args()
    download(args.profiles, args.models_dir)


if __name__ == "__main__":
    main()
