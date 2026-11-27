# Colab 逐格代码（复制粘贴用）

> 用法：每格代码粘进一个「代码单元格」，按 **Shift + Enter** 运行，看输出再进下一格。
> 新建单元格：鼠标移到格子下方，点 **+ 代码**。

---

## 先做两件事

1. 右上角点 **连接**（或「Connect」）
2. 菜单 **运行时 → 更改运行时类型 → T4 GPU → 保存**

---

## 第 1 格 · 看有没有 GPU

```python
!nvidia-smi
```

**要看到**：一张表，里面有 `Tesla T4`。

如果报 `command not found`：GPU 没开，回上面第 2 步。

---

## 第 2 格 · 装依赖（约 1 分钟）

```python
!pip install ultralytics roboflow -q
```

**要看到**：没有红色报错，最后一两行是 `Successfully installed ...`。

---

## 第 3 格 · 测试环境

```python
import ultralytics, roboflow, torch
print("ultralytics", ultralytics.__version__)
print("torch", torch.__version__)
print("CUDA 可用:", torch.cuda.is_available())
```

**要看到**：`CUDA 可用: True`。

如果 `False`，说明 GPU 没接上，回第 1 格重来。

---

## 第 4 格 · 下载数据集

**先把这两处换成你自己的**：

- `YOUR_API_KEY` → Roboflow 后台 Settings → Roboflow API 里的 Private API Key
- `workspace` / `project` → 从 Roboflow 数据集页面复制（它给的示例代码里有）

```python
from roboflow import Roboflow
rf = Roboflow(api_key="YOUR_API_KEY")
dataset = rf.workspace("WORKSPACE_ID").project("PROJECT_ID").version(1).download("yolov8")
print(dataset.location)
```

**要看到**：一个路径，例如 `/content/crowdhuman-1`。

**最省事的做法**：在 Roboflow 页面点 **Download Dataset → YOLOv8 → 勾 Show download code**，它会给一段**已经填好 api_key 和项目名**的代码，直接整段粘进来，末尾加一行 `print(dataset.location)` 就行。

---

## 第 5 格 · 检查数据（关键，别跳过）

```python
import yaml, glob
d = dataset.location
cfg = yaml.safe_load(open(f"{d}/data.yaml"))
print("yaml 内容：")
print(open(f"{d}/data.yaml").read())
print("训练集张数:", len(glob.glob(f"{d}/train/images/*")))
print("验证集张数:", len(glob.glob(f"{d}/valid/images/*")))
```

**要满足三条**：

- `names` 里**只有一个类**，且是 person
- 训练集 ≥ 2000 张
- 验证集 > 0

不满足 → 数据集选错了，回 Roboflow 换一个纯人检测的项目。

---

## 第 6 格 · 开始训练（40–60 分钟）

```python
from ultralytics import YOLO
model = YOLO("yolov8n.pt")
model.train(
    data=f"{dataset.location}/data.yaml",
    epochs=50,
    imgsz=640,
    batch=16,
    patience=15,
    name="person_run",
)
```

**要看到**：`Epoch 1/50` 开始滚动，每轮打印 box_loss、mAP50 等。

**期间不要关这个标签页**。

报 `CUDA out of memory` → 把这行改成 `batch=8, imgsz=512` 重跑。

---

## 第 7 格 · 看训练效果

```python
from IPython.display import Image, display
display(Image("/content/runs/detect/person_run/results.png"))
display(Image("/content/runs/detect/person_run/confusion_matrix.png"))
```

**要看到**：mAP50 曲线往上走，最终 > 0.75；混淆矩阵里 person 那格颜色深。

---

## 第 8 格 · 用模型数人

```python
m = model.val()
print("mAP50:", round(m.box.map50, 3))
print("mAP50-95:", round(m.box.map, 3))

import cv2, glob as g
files = g.glob("/content/runs/detect/val/*.jpg")[:3]
for f in files:
    frame = cv2.imread(f)
    res = model(frame, classes=[0], conf=0.35, verbose=False)[0]
    print(f, "→ 人数:", len(res.boxes))
```

**要看到**：mAP 数字 + 每张图的人数。

---

## 第 9 格 · 存权重到 Drive（断了也不丢）

```python
from google.colab import drive
drive.mount("/content/drive")
import shutil, os
os.makedirs("/content/drive/MyDrive/canteen", exist_ok=True)
shutil.copy("/content/runs/detect/person_run/weights/best.pt",
            "/content/drive/MyDrive/canteen/best.pt")
print("已保存到 Drive/canteen/best.pt")
```

**要看到**：`已保存`，并让你点授权（会弹窗）。

---

## 今天就到这

做完这 9 格，你手上有：

- `best.pt`（模型文件）
- mAP50 数字
- 一张 results.png
- 一段能数人的代码

**把这些发给我**，我帮你判断模型能不能用，以及怎么接进大屏。
