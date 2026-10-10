"""Freshness prediction.

DEMO MODE: until you train a real model (see train.py) and save it as
ai/freshness/model.pt, this returns a clearly-marked demo answer so the rest
of the app can be built and tested. Do not present demo output as a real result.
"""
import io
import os
from PIL import Image

CLASSES = ["Fresh", "Moderately Fresh", "Potentially Spoiled"]
MODEL_PATH = os.path.join(os.path.dirname(__file__), "model.pt")


def predict_freshness(image_bytes: bytes) -> dict:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")

    if not os.path.exists(MODEL_PATH):
        # Demo answer based on average brightness only. NOT a real prediction.
        small = img.resize((32, 32))
        avg = sum(sum(p) for p in small.getdata()) / (32 * 32 * 3)
        idx = 0 if avg > 140 else 1 if avg > 90 else 2
        return {"label": CLASSES[idx], "confidence": 0.5, "demo": True,
                "note": "Demo mode: no trained model found. Train one with ai/freshness/train.py."}

    import torch
    from torchvision import transforms
    model = torch.load(MODEL_PATH, map_location="cpu", weights_only=False)
    model.eval()
    tf = transforms.Compose([
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    with torch.no_grad():
        probs = torch.softmax(model(tf(img).unsqueeze(0)), dim=1)[0]
    idx = int(probs.argmax())
    return {"label": CLASSES[idx], "confidence": float(probs[idx]), "demo": False}
