"""Run small BERT encoders with numpy alone.

Importing PyTorch and sentence-transformers takes seconds and hundreds of MB.
A one-line query needs neither. numpy uses Apple's Accelerate on macOS.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import numpy as np


def gelu(x):
    # Abramowitz and Stegun 7.1.26. Error stays below 1.5e-7, near float32 precision.
    z = np.abs(x) * np.float32(0.70710678)
    t = 1 / (1 + np.float32(0.3275911) * z)
    poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))))
    erf = 1 - poly * np.exp(-z * z)
    return (0.5 * x * (1 + np.copysign(erf, x))).astype(np.float32)


class Bert:
    def __init__(self, path, max_length):
        from safetensors.numpy import load_file
        from tokenizers import Tokenizer
        path = Path(path)
        self.config = json.loads((path / "config.json").read_text())
        if self.config["model_type"] != "bert" or self.config["hidden_act"] != "gelu":
            raise ValueError("Unsupported local model architecture.")
        self.weights = {key.removeprefix("bert."): value.astype(np.float32, copy=False)
                        for key, value in load_file(path / "model.safetensors").items()
                        if value.dtype.kind == "f"}
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length, strategy="longest_first")

    def dense(self, name, x):
        return x @ self.weights[name + ".weight"].T + self.weights[name + ".bias"]

    def norm(self, name, x):
        x = x - x.mean(-1, keepdims=True)
        x /= np.sqrt((x * x).mean(-1, keepdims=True) + self.config["layer_norm_eps"])
        return x * self.weights[name + ".weight"] + self.weights[name + ".bias"]

    def hidden(self, encodings):
        width = max(len(e.ids) for e in encodings)
        ids, types = np.zeros((2, len(encodings), width), dtype=np.int64)
        mask = np.zeros((len(encodings), width), dtype=np.float32)
        for row, e in enumerate(encodings):
            ids[row, :len(e.ids)], types[row, :len(e.ids)] = e.ids, e.type_ids
            mask[row, :len(e.ids)] = 1
        w = self.weights
        x = (w["embeddings.word_embeddings.weight"][ids]
             + w["embeddings.position_embeddings.weight"][:width]
             + w["embeddings.token_type_embeddings.weight"][types])
        x = self.norm("embeddings.LayerNorm", x)
        heads = self.config["num_attention_heads"]
        size = self.config["hidden_size"] // heads
        hide = (1 - mask)[:, None, None, :] * np.float32(-1e9)
        for i in range(self.config["num_hidden_layers"]):
            layer = f"encoder.layer.{i}."
            q, k, v = (self.dense(f"{layer}attention.self.{name}", x)
                       .reshape(len(ids), width, heads, size).transpose(0, 2, 1, 3)
                       for name in ("query", "key", "value"))
            scores = q @ k.transpose(0, 1, 3, 2) / np.float32(size ** .5) + hide
            scores = np.exp(scores - scores.max(-1, keepdims=True))
            scores /= scores.sum(-1, keepdims=True)
            y = (scores @ v).transpose(0, 2, 1, 3).reshape(x.shape)
            x = self.norm(layer + "attention.output.LayerNorm", x + self.dense(layer + "attention.output.dense", y))
            y = self.dense(layer + "output.dense", gelu(self.dense(layer + "intermediate.dense", x)))
            x = self.norm(layer + "output.LayerNorm", x + y)
        return x, mask

    def batches(self, inputs, size=8):
        """Yield (positions, hidden, mask). Sorting by length avoids wasted padding.

        numpy releases the interpreter lock, so four threads are more than twice as fast.
        """
        encodings = self.tokenizer.encode_batch(inputs)
        order = sorted(range(len(encodings)), key=lambda i: len(encodings[i].ids))
        groups = [order[start:start + size] for start in range(0, len(order), size)]
        if len(groups) == 1:  # A search query does not need threads.
            yield groups[0], *self.hidden([encodings[i] for i in groups[0]])
            return
        with ThreadPoolExecutor(4) as pool:
            # A few at a time, so finished batches do not pile up in memory.
            for start in range(0, len(groups), 16):
                some = groups[start:start + 16]
                for rows, result in zip(some, pool.map(lambda rows: self.hidden([encodings[i] for i in rows]), some)):
                    yield rows, *result
