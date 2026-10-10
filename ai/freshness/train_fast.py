"""Faster freshness training that shows progress.

Put this file in ai\freshness (next to train.py) and run:  python train_fast.py
It trains only the last layer first (much faster on a laptop without a graphics card),
prints a progress line every 20 steps, and saves model.pt after every round,
so you never lose your work.
"""
import time
import torch
from torch import nn
from torch.utils.data import DataLoader, random_split
from torchvision import datasets, transforms, models

DATA_DIR = "dataset"
EPOCHS = 4
BATCH = 32

tf = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.RandomHorizontalFlip(),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

data = datasets.ImageFolder(DATA_DIR, transform=tf)
print("Classes found:", data.classes, "| images:", len(data), flush=True)

torch.manual_seed(0)
n_val = int(0.2 * len(data))
train_set, val_set = random_split(data, [len(data) - n_val, n_val])
train_dl = DataLoader(train_set, batch_size=BATCH, shuffle=True)
val_dl = DataLoader(val_set, batch_size=BATCH)

model = models.efficientnet_b0(weights="DEFAULT")
for p in model.features.parameters():      # keep the pretrained part fixed = faster
    p.requires_grad = False
model.classifier[1] = nn.Linear(model.classifier[1].in_features, len(data.classes))

opt = torch.optim.Adam(model.classifier.parameters(), lr=1e-3)
loss_fn = nn.CrossEntropyLoss()
total_steps = len(train_dl)

for epoch in range(EPOCHS):
    model.train()
    start = time.time()
    for i, (x, y) in enumerate(train_dl, 1):
        opt.zero_grad()
        loss = loss_fn(model(x), y)
        loss.backward()
        opt.step()
        if i % 20 == 0 or i == total_steps:
            print(f"  round {epoch + 1}: step {i}/{total_steps}  ({time.time() - start:.0f} s)", flush=True)

    model.eval()
    correct = 0
    with torch.no_grad():
        for x, y in val_dl:
            correct += (model(x).argmax(1) == y).sum().item()
    print(f"Epoch {epoch + 1}/{EPOCHS}  validation accuracy: {correct / max(1, len(val_set)):.3f}", flush=True)
    torch.save(model, "model.pt")
    print("  saved model.pt", flush=True)

print("Finished.")
