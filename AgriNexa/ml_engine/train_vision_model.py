"""Train MobileNetV3 on real, labelled crop-leaf field images.

Preferred layout::

    data/leaf_disease/train/<class_name>/*.jpg
    data/leaf_disease/val/<class_name>/*.jpg
    data/leaf_disease/test/<class_name>/*.jpg

A single ``data/leaf_disease/<class_name>`` tree is also accepted and is split
stratified into 70/15/15 sets. Validation and test images are never augmented.
"""
from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATASET_DIR = ROOT / "data" / "leaf_disease"
MODEL_PATH = ROOT / "models" / "leaf_disease_mobilenet.pt"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def train(epochs: int = 12, batch_size: int = 16, pretrained: bool = False, workers: int = 0) -> dict:
    try:
        import torch
        from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, recall_score
        from sklearn.model_selection import train_test_split
        from torch import nn
        from torch.utils.data import DataLoader, Subset
        from torchvision import datasets, models, transforms
    except ImportError as exc:
        raise RuntimeError(
            "Vision training requires torch, torchvision and scikit-learn in a supported Python environment"
        ) from exc

    image_count = sum(1 for path in DATASET_DIR.rglob("*") if path.suffix.lower() in IMAGE_EXTENSIONS)
    if image_count < 100:
        raise ValueError(f"At least 100 labelled images are required; found {image_count} under {DATASET_DIR}")

    train_transform = transforms.Compose([
        transforms.RandomResizedCrop(224, scale=(0.75, 1.0)),
        transforms.RandomHorizontalFlip(), transforms.RandomVerticalFlip(p=0.15),
        transforms.RandomRotation(15),
        transforms.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.1),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    eval_transform = transforms.Compose([
        transforms.Resize(256), transforms.CenterCrop(224), transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    train_dir = DATASET_DIR / "train"
    val_dir = DATASET_DIR / "val"
    if not val_dir.exists():
        val_dir = DATASET_DIR / "validation"
    test_dir = DATASET_DIR / "test"
    split_name: str

    if train_dir.exists() and val_dir.exists():
        training = datasets.ImageFolder(train_dir, transform=train_transform)
        validation = datasets.ImageFolder(val_dir, transform=eval_transform)
        testing = datasets.ImageFolder(test_dir, transform=eval_transform) if test_dir.exists() else None
        classes = training.classes
        expected = training.class_to_idx
        for name, dataset in [("validation", validation), ("test", testing)]:
            if dataset is not None and dataset.class_to_idx != expected:
                raise ValueError(f"{name} class folders do not match training class folders")
        train_targets = training.targets
        split_name = "provided_train_val_test" if testing is not None else "provided_train_val"
    else:
        plain = datasets.ImageFolder(DATASET_DIR)
        classes = plain.classes
        counts = Counter(plain.targets)
        if len(classes) < 2:
            raise ValueError("At least two disease/healthy class folders are required")
        if min(counts.values()) < 5:
            raise ValueError(f"Every class needs at least five images for a stratified split; counts={dict(counts)}")
        all_indices = list(range(len(plain)))
        train_indices, remaining = train_test_split(
            all_indices, test_size=0.30, random_state=42, stratify=plain.targets
        )
        remaining_targets = [plain.targets[index] for index in remaining]
        val_indices, test_indices = train_test_split(
            remaining, test_size=0.50, random_state=42, stratify=remaining_targets
        )
        training = Subset(datasets.ImageFolder(DATASET_DIR, transform=train_transform), train_indices)
        validation = Subset(datasets.ImageFolder(DATASET_DIR, transform=eval_transform), val_indices)
        testing = Subset(datasets.ImageFolder(DATASET_DIR, transform=eval_transform), test_indices)
        train_targets = [plain.targets[index] for index in train_indices]
        split_name = "stratified_seed42_70_15_15"

    if len(classes) < 2:
        raise ValueError("At least two disease/healthy classes are required")
    train_loader = DataLoader(training, batch_size=batch_size, shuffle=True, num_workers=workers)
    validation_loader = DataLoader(validation, batch_size=batch_size, num_workers=workers)
    test_loader = DataLoader(testing, batch_size=batch_size, num_workers=workers) if testing is not None else None

    model_weights = models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
    model = models.mobilenet_v3_small(weights=model_weights)
    model.classifier[3] = nn.Linear(model.classifier[3].in_features, len(classes))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="max", patience=2, factor=0.3)
    class_counts = torch.bincount(torch.tensor(train_targets), minlength=len(classes)).float()
    class_weights = class_counts.sum() / (len(classes) * class_counts.clamp_min(1))
    criterion = nn.CrossEntropyLoss(weight=class_weights.to(device))

    def evaluate(loader: DataLoader) -> tuple[list[int], list[int], float]:
        model.eval()
        actual: list[int] = []
        predicted: list[int] = []
        total_loss = 0.0
        with torch.no_grad():
            for images, labels in loader:
                images, labels = images.to(device), labels.to(device)
                logits = model(images)
                total_loss += float(criterion(logits, labels)) * len(labels)
                actual.extend(labels.cpu().tolist())
                predicted.extend(logits.argmax(dim=1).cpu().tolist())
        return actual, predicted, total_loss / max(len(actual), 1)

    best_state = copy.deepcopy(model.state_dict())
    best_accuracy = -1.0
    history: list[dict] = []
    for epoch in range(max(1, epochs)):
        model.train()
        running_loss = 0.0
        for images, labels in train_loader:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()
            loss = criterion(model(images), labels)
            loss.backward()
            optimizer.step()
            running_loss += float(loss) * len(labels)
        actual, predicted, validation_loss = evaluate(validation_loader)
        validation_accuracy = accuracy_score(actual, predicted)
        scheduler.step(validation_accuracy)
        history.append({
            "epoch": epoch + 1,
            "train_loss": round(running_loss / max(len(training), 1), 5),
            "validation_loss": round(validation_loss, 5),
            "validation_accuracy": round(float(validation_accuracy), 5),
        })
        print(json.dumps(history[-1]), flush=True)
        if validation_accuracy > best_accuracy:
            best_accuracy = float(validation_accuracy)
            best_state = copy.deepcopy(model.state_dict())

    model.load_state_dict(best_state)
    validation_actual, validation_predicted, _ = evaluate(validation_loader)
    test_actual: list[int] = []
    test_predicted: list[int] = []
    if test_loader is not None:
        test_actual, test_predicted, _ = evaluate(test_loader)
    metadata = {
        "classes": classes,
        "validation_accuracy": round(float(accuracy_score(validation_actual, validation_predicted)), 4),
        "validation_macro_f1": round(float(f1_score(validation_actual, validation_predicted, average="macro")), 4),
        "validation_recall_by_class": {
            name: round(float(value), 4) for name, value in zip(
                classes, recall_score(validation_actual, validation_predicted, average=None, labels=range(len(classes)), zero_division=0)
            )
        },
        "validation_confusion_matrix": confusion_matrix(
            validation_actual, validation_predicted, labels=range(len(classes))
        ).tolist(),
        "test_accuracy": round(float(accuracy_score(test_actual, test_predicted)), 4) if test_actual else None,
        "test_macro_f1": round(float(f1_score(test_actual, test_predicted, average="macro")), 4) if test_actual else None,
        "training_images": len(training), "validation_images": len(validation),
        "test_images": len(testing) if testing is not None else 0,
        "class_counts_training": {classes[index]: int(count) for index, count in enumerate(class_counts.tolist())},
        "split": split_name, "pretrained_imagenet": pretrained, "device": str(device),
        "trained_at": datetime.now(timezone.utc).isoformat(), "architecture": "mobilenet_v3_small",
        "history": history,
    }
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.cpu().state_dict(), **metadata}, MODEL_PATH)
    (MODEL_PATH.parent / "vision_training_report.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--pretrained", action="store_true")
    parser.add_argument("--workers", type=int, default=0, help="Use 0 on Windows unless multiprocessing is configured")
    args = parser.parse_args()
    print(json.dumps(train(args.epochs, args.batch_size, args.pretrained, args.workers), indent=2))
