"""Local ONNX cross-encoder reranker ported from RAG-pipeline copy."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class OnnxReranker:
    """CPU-optimized ONNX Runtime cross-encoder reranker."""

    def __init__(self, model_dir: str | Path, tokenizer_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"):
        import onnxruntime as ort
        from transformers import AutoTokenizer

        model_path = Path(model_dir) / "model.onnx"
        if not model_path.is_file():
            raise FileNotFoundError(f"ONNX reranker model not found: {model_path}")

        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
        self._session = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])
        self._input_names = {inp.name for inp in self._session.get_inputs()}
        self._tokenizer: Any = AutoTokenizer.from_pretrained(tokenizer_name)

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        import numpy as np

        inputs = self._tokenizer(
            pairs,
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="np",
        )
        ort_inputs = {k: v for k, v in inputs.items() if k in self._input_names}
        if "token_type_ids" in self._input_names and "token_type_ids" not in ort_inputs:
            ort_inputs["token_type_ids"] = np.zeros_like(inputs["input_ids"])
        logits = self._session.run(None, ort_inputs)[0].squeeze(-1)
        if getattr(logits, "ndim", 0) == 0:
            return [float(logits)]
        return [float(x) for x in logits]
