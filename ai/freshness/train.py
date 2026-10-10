"""Train the freshness classifier (EfficientNet-B0, transfer learning).

Install first:  pip install torch torchvision
Put images in folders like this (folder names are the classes):
    dataset/Fresh/*.jpg
    dataset/Moderately Fresh/*.jpg
    dataset/Potentially Spoiled/*.jpg
Run:  python train.py
"""
import torch
from torch import nn
from torch.utils.data import DataLoader, random_split
from torchvision import datasets, transforms, models

DATA_DIR = "dataset"
EPOCHS = 8

tf = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.RandomHorizontalFlip(),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

data = datasets.ImageFolder(DATA_DIR, transform=tf)
# Folders are sorted A-Z: Fresh, Moderately Fresh, Potentially Spoiled
# This must match CLASSES in predict.py
print("Classes found:", data.classes)
n_val = int(0.2 * len(data))
train_set, val_set = random_split(data, [len(data) - n_val, n_val])
train_dl = DataLoader(train_set, batch_size=16, shuffle=True)
val_dl = DataLoader(val_set, batch_size=16)

model = models.efficientnet_b0(weights="DEFAULT")
model.classifier[1] = nn.Linear(model.classifier[1].in_features, len(data.classes))
opt = torch.optim.Adam(model.parameters(), lr=1e-3)
loss_fn = nn.CrossEntropyLoss()

for epoch in range(EPOCHS):
    model.train()
    for x, y in train_dl:
        opt.zero_grad()
        loss_fn(model(x), y).backward()
        opt.step()
    model.eval()
    correct = 0
    with torch.no_grad():
        for x, y in val_dl:
            correct += (model(x).argmax(1) == y).sum().item()
    print(f"Epoch {epoch + 1}/{EPOCHS}  validation accuracy: {correct / max(1, len(val_set)):.3f}")

torch.save(model, "model.pt")
print("Saved model.pt  (move it into ai/freshness/)")
