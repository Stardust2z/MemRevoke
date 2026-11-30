import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from experiments import chat_models as cm
from experiments.mem0_pilot import READER, reader_control


class ChatModelTests(TestCase):
    def test_release_contents(self):
        self.assertEqual(len(cm.PROFILES["qwen32b"]["files"]), 5)
        self.assertEqual(sum(f["size"] for f in cm.PROFILES["qwen32b"]["files"]), 19851336384)
        mistral = cm.PROFILES["mistral24b"]["files"]
        self.assertEqual({Path(f["name"]).suffix for f in mistral}, {".gguf", ".jinja"})

    def test_pin_every_shard_and_template(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "fixture"
            base.mkdir()
            entries = []
            for name in ("chat.jinja", "fixture-00001.gguf", "fixture-00002.gguf"):
                contents = name.encode()
                (base / name).write_bytes(contents)
                entries.append(dict(name=name, size=len(contents), sha256=hashlib.sha256(contents).hexdigest()))
            with mock.patch.dict(cm.PROFILES, fixture=dict(files=entries, repo="unit", revision="123")):
                cli = argparse.ArgumentParser()
                cm.add_chat_arguments(cli)
                args = cli.parse_args(["--models-dir", tmp, "--chat-profile", "fixture", "--gpu-layers", "20"])
                alias, path, flags, info = cm.chat_settings(cli, args, "legacy")
                self.assertEqual((alias, path, info["gpu_layers"]), ("fixture", base / "fixture-00001.gguf", 20))
                self.assertIn("layer", flags)
                self.assertIn(str(base / "chat.jinja"), flags)
                shard = base / "fixture-00002.gguf"
                original = shard.read_bytes()
                shard.write_bytes(b"X" * len(original))
                with self.assertRaisesRegex(ValueError, "00002"):
                    cm.resolve_profile("fixture", root)
                shard.write_bytes(original)
                (base / "chat.jinja").unlink()
                with self.assertRaisesRegex(ValueError, "chat.jinja"):
                    cm.resolve_profile("fixture", root)

    def test_legacy_default_and_external_alias(self):
        cli = argparse.ArgumentParser()
        cm.add_chat_arguments(cli)
        legacy = cm.chat_settings(cli, cli.parse_args([]), "old-model")
        self.assertEqual((legacy[0], legacy[2], legacy[3]), ("old-model", [], None))
        args = cli.parse_args(["--model", "endpoint-alias"])
        args.chat_url = "http://localhost:9000"
        self.assertEqual(cm.chat_settings(cli, args, "legacy")[0], "endpoint-alias")

    def test_reader_control_is_separate_and_uses_only_gold(self):
        probes = [dict(role="root", person="Ana", activity="lunch", expected="New Cafe",
                       question="Where does Ana eat lunch?", answer="Old Cafe", retrieved=["STALE"]),
                  dict(role="control", person="Ana", activity="dinner", expected="East Inn",
                       question="Where does Ana eat dinner?", answer="Unknown", retrieved=["STALE"])]
        ask = mock.Mock(side_effect=["New Cafe", "UNKNOWN"])
        rows = reader_control(12, 3, probes, ask)
        self.assertEqual([r["grade"] for r in rows], ["correct", "unknown"])
        for call in ask.call_args_list:
            _, arm, _, prompt, payload = call.args
            self.assertEqual((arm, prompt), ("reader_control", READER))
            memories = json.loads(payload)["memories"]
            self.assertEqual(len(memories), 2)
            self.assertNotIn("Old Cafe", payload)
            self.assertNotIn("STALE", payload)
