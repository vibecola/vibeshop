"""Экспорт facebook/dinov3-vits16 в ONNX + верификация косинуса torch vs onnx.
Запуск разовый: uv run export_onnx.py
Вектор берём из pooler_output (подтверждено разведкой: shape (1, 384)).
"""
import torch
import torch.nn as nn
import numpy as np
import onnxruntime as ort
from transformers import AutoModel
from pathlib import Path

MODEL_ID = "facebook/dinov3-vits16-pretrain-lvd1689m"
OUT = Path("models/dinov3_vits16.onnx")
OUT.parent.mkdir(parents=True, exist_ok=True)


class Embedder(nn.Module):
    """Обёртка: pixel_values -> один вектор (384) на картинку."""
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, pixel_values):
        out = self.model(pixel_values=pixel_values)
        pooled = getattr(out, "pooler_output", None)
        if pooled is None:
            pooled = out.last_hidden_state[:, 0]  # CLS-токен (fallback)
        return pooled


def main():
    model = AutoModel.from_pretrained(MODEL_ID).eval()
    embedder = Embedder(model).eval()

    dummy = torch.randn(1, 3, 224, 224)

    torch.onnx.export(
        embedder,
        (dummy,),
        OUT.as_posix(),
        input_names=["pixel_values"],
        output_names=["embedding"],
        dynamic_axes={"pixel_values": {0: "batch"}, "embedding": {0: "batch"}},
        opset_version=17,
    )
    print(f"saved: {OUT}")

    # --- верификация ---
    with torch.no_grad():
        ref = embedder(dummy).numpy()

    sess = ort.InferenceSession(OUT.as_posix(), providers=["CPUExecutionProvider"])
    got = sess.run(["embedding"], {"pixel_values": dummy.numpy()})[0]

    print("torch:", ref.shape, "onnx:", got.shape)
    a = ref[0] / np.linalg.norm(ref[0])
    b = got[0] / np.linalg.norm(got[0])
    cos = float(a @ b)
    print(f"cosine torch vs onnx: {cos:.6f}")
    assert cos >= 0.9999, f"ЭКСПОРТ КРИВОЙ: cosine={cos}"
    assert ref.shape[1] == 384, f"неожиданная размерность {ref.shape[1]}"
    print("OK")


if __name__ == "__main__":
    main()
