"""Индекс папки фото товаров в память + поиск похожих по фото-запросу.
Только onnxruntime + PIL/numpy (без torch и transformers). Запрос целиком, без кропа.
  uv run search.py --catalog products --query foto.jpg --topk 5
"""
import argparse
from pathlib import Path
import numpy as np
import onnxruntime as ort
from PIL import Image

ONNX = "models/dinov3_vits16.onnx"
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# Препроцессинг DINOv3 (повторяет DINOv3ViTImageProcessor):
# resize 224x224 bilinear -> /255 -> нормализация ImageNet. Без center-crop.
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)


def preprocess(path: Path) -> np.ndarray:
    img = Image.open(path).convert("RGB").resize((224, 224), Image.BILINEAR)
    arr = np.asarray(img, dtype=np.float32) / 255.0   # HWC, [0,1]
    arr = np.transpose(arr, (2, 0, 1))                # CHW
    arr = (arr - MEAN) / STD
    return arr[None].astype(np.float32)               # (1,3,224,224)


def make_session():
    so = ort.SessionOptions()
    so.enable_cpu_mem_arena = False
    so.intra_op_num_threads = 1
    so.inter_op_num_threads = 1
    return ort.InferenceSession(ONNX, so, providers=["CPUExecutionProvider"])


def embed(sess, path: Path) -> np.ndarray:
    vec = sess.run(["embedding"], {"pixel_values": preprocess(path)})[0][0]
    return vec / (np.linalg.norm(vec) + 1e-12)  # L2-норма


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", default="products")
    ap.add_argument("--query", required=True)
    ap.add_argument("--topk", type=int, default=5)
    args = ap.parse_args()

    sess = make_session()

    files = sorted(p for p in Path(args.catalog).iterdir() if p.suffix.lower() in EXTS)
    if not files:
        raise SystemExit(f"нет фото в {args.catalog}")

    print(f"индексирую {len(files)} фото...")
    matrix = np.stack([embed(sess, p) for p in files])  # [N, 384]

    q = embed(sess, Path(args.query))
    scores = matrix @ q  # косинус (всё нормировано)
    order = np.argsort(-scores)[: args.topk]

    print(f"\nзапрос: {args.query}")
    for rank, i in enumerate(order, 1):
        print(f"{rank:>2}. {files[i].name:<40} {scores[i]:.4f}")


if __name__ == "__main__":
    main()
