"""Freshness prediction.

Order of use:
 1. model.onnx  (small and fast, used on the cloud server; needs onnxruntime)
 2. model.pt    (PyTorch model, used on your PC; needs torch)
 3. demo answer (clearly marked) if no model can be loaded
"""
import io
import os

import numpy as np
from PIL import Image

CLASSES = ["Fresh", "Moderately Fresh", "Potentially Spoiled"]
HERE = os.path.dirname(__file__)
ONNX_PATH = os.path.join(HERE, "model.onnx")
MODEL_PATH = os.path.join(HERE, "model.pt")

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
_session = None


def _prepare(img):
    a = np.asarray(img.resize((224, 224), Image.BILINEAR), dtype=np.float32) / 255.0
    a = (a - MEAN) / STD
    return a.transpose(2, 0, 1)[None].astype(np.float32)


def _result(probs):
    idx = int(np.argmax(probs))
    return {"label": CLASSES[idx], "confidence": float(probs[idx]), "demo": False}


def _try_onnx(img):
    global _session
    if not os.path.exists(ONNX_PATH):
        return None
    try:
        import onnxruntime as ort
    except ImportError:
        return None
    if _session is None:
        _session = ort.InferenceSession(ONNX_PATH, providers=["CPUExecutionProvider"])
    logits = _session.run(None, {_session.get_inputs()[0].name: _prepare(img)})[0][0]
    e = np.exp(logits - logits.max())
    return _result(e / e.sum())


def _try_torch(img):
    if not os.path.exists(MODEL_PATH):
        return None
    try:
        import torch
    except ImportError:
        return None
    model = torch.load(MODEL_PATH, map_location="cpu", weights_only=False)
    model.eval()
    with torch.no_grad():
        probs = torch.softmax(model(torch.from_numpy(_prepare(img))), dim=1)[0].numpy()
    return _result(probs)


def predict_freshness(image_bytes: bytes) -> dict:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    for attempt in (_try_onnx, _try_torch):
        result = attempt(img)
        if result is not None:
            return result
    # Demo answer based on brightness only. NOT a real prediction.
    small = img.resize((32, 32))
    avg = sum(sum(p) for p in small.getdata()) / (32 * 32 * 3)
    idx = 0 if avg > 140 else 1 if avg > 90 else 2
    return {"label": CLASSES[idx], "confidence": 0.5, "demo": True,
            "note": "Demo mode: no trained model found (model.onnx or model.pt)."}
