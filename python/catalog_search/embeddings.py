"""Keep product/query embeddings compatible and record exactly what made them."""
import hashlib
import json
import os
import re
from pathlib import Path

import numpy as np

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
STOPWORDS = {"a", "an", "the", "for", "of", "and", "to", "with", "me", "something", "i", "want", "in", "my"}


def normalize_label(value: str) -> str:
    return value.translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")).strip(" \t\r\n")


def model_identity(config: dict) -> str:
    fingerprint = hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]
    return f"{config['encoder']}:{fingerprint}"


def product_text(product: dict) -> str:
    return f"{product['title']}\n{product.get('description', '')}"[:4096]


class OnnxMiniLM:
    """Query-time MiniLM without PyTorch: the official ONNX export plus mean pooling."""

    FILES = ("onnx/model.onnx", "tokenizer.json")

    def __init__(self, config: dict, model_path: str | None = None):
        import onnxruntime
        from tokenizers import Tokenizer
        if model_path is None:
            from huggingface_hub import snapshot_download
            model_path = snapshot_download(config["name"], revision=config["revision"], allow_patterns=list(self.FILES))
        root = Path(model_path)
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=config["max_seq_length"])
        self.tokenizer.enable_padding()
        options = onnxruntime.SessionOptions()
        # ponytail: one thread suits a single short query on a 0.1 CPU host; raise it for batch encoding.
        options.intra_op_num_threads = 1
        self.session = onnxruntime.InferenceSession(str(root / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def encode(self, texts: list[str]) -> np.ndarray:
        batch = self.tokenizer.encode_batch(texts)
        feed = {
            "input_ids": np.array([e.ids for e in batch], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in batch], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in batch], dtype=np.int64),
        }
        hidden = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
        mask = feed["attention_mask"][:, :, None].astype(np.float32)
        pooled = (hidden * mask).sum(axis=1) / np.clip(mask.sum(axis=1), 1e-9, None)
        return (pooled / np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None)).astype(np.float32)


class Encoder:
    BACKENDS = ("auto", "sentence-transformers", "onnx")

    def __init__(self, config: dict, *, model_path: str | None = None, backend: str | None = None):
        self.config = config
        self.model_id = model_identity(config)
        self.model = None
        self.onnx = None
        backend = backend or os.environ.get("CATALOG_ENCODER_BACKEND", "auto")
        if backend not in self.BACKENDS:
            raise ValueError(f"Unknown encoder backend {backend!r}; use one of {', '.join(self.BACKENDS)}")
        if config["encoder"] == "minilm":
            if backend == "auto":
                try:
                    import sentence_transformers  # noqa: F401
                    backend = "sentence-transformers"
                except ImportError:
                    backend = "onnx"
            if backend == "onnx":
                self.onnx = OnnxMiniLM(config, model_path)
            else:
                from sentence_transformers import SentenceTransformer
                self.model = SentenceTransformer(model_path or config["name"], revision=None if model_path else config["revision"], trust_remote_code=False)
                self.model.max_seq_length = config["max_seq_length"]
        elif config["encoder"] != "hash-fixture":
            raise ValueError("This dataset cannot encode text queries")
        self.backend = backend if config["encoder"] == "minilm" else "hash-fixture"

    def encode(self, texts: list[str]) -> np.ndarray:
        if self.onnx is not None:
            return self.onnx.encode(texts)
        if self.model is not None:
            return self.model.encode(texts, batch_size=64, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=len(texts) > 100).astype(np.float32)
        # Offline test fixture ONLY. This is lexical hashing, not semantic AI.
        vectors = np.zeros((len(texts), self.config["dimensions"]), dtype=np.float32)
        for row, text in enumerate(texts):
            tokens = [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]
            if not tokens:
                raise ValueError("Enter a query containing searchable words")
            for token in tokens:
                digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
                bucket = int.from_bytes(digest[:4], "little") % vectors.shape[1]
                vectors[row, bucket] += 1 if digest[4] & 1 else -1
            norm = np.linalg.norm(vectors[row])
            if not norm:
                raise ValueError("Query produced an empty vector")
            vectors[row] /= norm
        return vectors


def fixture_config() -> dict:
    return {"encoder": "hash-fixture", "dimensions": 384, "version": 1, "text_recipe": "title-description-4096-v1", "normalization": "l2"}


def semantic_config(revision: str | None = None) -> dict:
    # Resolve main ONCE and persist an immutable revision for queries/rebuilds.
    from huggingface_hub import model_info
    revision = model_info(MODEL_NAME, revision=revision or "main").sha
    if not revision:
        raise RuntimeError("Could not resolve model revision")
    return {"encoder": "minilm", "name": MODEL_NAME, "revision": revision, "dimensions": 384, "max_seq_length": 256, "text_recipe": "title-description-4096-v1", "normalization": "l2"}
