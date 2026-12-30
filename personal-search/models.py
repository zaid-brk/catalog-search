"""Local query and passage encoders. Weights are read from disk and never downloaded."""
import json
import os
from pathlib import Path

import numpy as np
from tokenizers import Tokenizer

from bert import Bert
import chunks
import sources

HUB = Path.home() / ".cache/huggingface/hub"
NAME = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
# The packaged app carries its own copy.
BUNDLED = Path(__file__).resolve().parents[1] / "model"
DEFAULT = BUNDLED if BUNDLED.is_dir() else HUB / "models--sentence-transformers--all-MiniLM-L6-v2/snapshots" / REVISION
FILES = ("config.json", "model.safetensors", "tokenizer.json", "1_Pooling/config.json")
# Loading PyTorch costs seconds, so use it only for large batches.
BULK = 1500


class Encoder:
    def __init__(self, path, model_id):
        self.path, self.model_id = Path(path), model_id
        self.bert = Bert(path, 256)
        if not json.loads((self.path / "1_Pooling/config.json").read_text()).get("pooling_mode_mean_tokens"):
            raise ValueError("Only mean pooled sentence encoders are supported.")
        self.plain = Tokenizer.from_file(str(self.path / "tokenizer.json"))
        self.plain.no_truncation()
        self.plain.no_padding()

    def offsets(self, text):
        return self.plain.encode(text, add_special_tokens=False).offsets

    def common(self, word):
        """Ordinary words are one token. Typos and rare terms split into pieces."""
        return len(self.offsets(word)) == 1

    def shorten(self, text, limit=chunks.CONTEXT):
        offsets = self.offsets(text)
        return text if len(offsets) <= limit else text[:offsets[limit - 1][1]]

    def encode(self, texts):
        if len(texts) >= BULK:
            try:
                return self.bulk(texts)
            except ImportError:
                pass
        result = np.empty((len(texts), self.bert.config["hidden_size"]), dtype=np.float32)
        done = 0
        for rows, hidden, mask in self.bert.batches(texts):
            vectors = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
            result[rows] = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
            done += len(rows)
            sources.progress("prepare", done, len(texts))
        return result

    def bulk(self, texts):
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(str(self.path), trust_remote_code=False)
        model.max_seq_length = 256
        return model.encode(texts, batch_size=64, normalize_embeddings=True, convert_to_numpy=True,
                            show_progress_bar=False).astype(np.float32)

    def query(self, text):
        return self.encode([text])[0]
