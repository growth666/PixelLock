# -*- coding: utf-8 -*-
"""
以图搜图 · 核心算法库
--------------------------------------------------------------------------
对应《线性代数B》项目二（进阶层）：
    ① 图像库检索匹配  → 非齐次线性方程组 Ax = b 的有解判定
    ② 特征提取        → 向量组、内积
    ③ 计算矩阵的秩    → 矩阵的秩、线性相关/无关、去重降维
    ④ 投影与正交分解  → 施密特正交化、正交投影
    ⑤ 相似度与检索    → 余弦、欧氏距离、二次型
    ⑥ 加权检索优化    → 权重矩阵、加权相似度

只依赖 numpy 与 Pillow。
"""

from __future__ import annotations

import os

import numpy as np
from PIL import Image

IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".ppm", ".tif", ".tiff")

_RESAMPLE = getattr(Image, "Resampling", Image)   # 兼容 Pillow 9/10+


# ----------------------------------------------------------------- ① 特征提取
def _read_rgb(path, size):
    """读图 → 统一缩放到 size×size → 返回 [0,1] 浮点数组（H×W×3）。"""
    img = Image.open(path).convert("RGB").resize((size, size), _RESAMPLE.BILINEAR)
    return np.asarray(img, dtype=np.float64) / 255.0


def extract_feature(path, k=64):
    """把一张图片变成一个向量（更准确地说：两个向量）。

    结构特征：k×k 灰度图展平，零均值 + 单位化      —— 描述"形状、轮廓"
    颜色特征：RGB 三通道各 16 个直方图 bin            —— 描述"颜色分布"

    返回 (结构特征 struct, 颜色特征 color)。
    """
    rgb = _read_rgb(path, k)

    gray = rgb @ np.array([0.299, 0.587, 0.114])          # 加权灰度
    struct = gray.ravel().astype(np.float64)
    struct -= struct.mean()                               # 中心化
    norm = np.linalg.norm(struct)
    if norm > 1e-12:                                      # 单位化 → 内积即余弦
        struct /= norm

    color = np.concatenate([
        np.histogram(rgb[..., c], bins=16, range=(0.0, 1.0))[0] for c in range(3)
    ]).astype(np.float64)
    color /= max(color.sum(), 1e-12)
    return struct, color


def load_gallery(folder, k=64):
    """载入整个图像库。

    返回 (文件名列表, 结构特征矩阵 A, 颜色特征矩阵 C)。
    A 的每一列是一个样本向量 —— 这正是"向量组" a1, a2, ..., an 的矩阵形式，
    所以 A 是 d×n 的矩阵（d = k² 维特征，n = 图片张数）。
    """
    names, structs, colors = [], [], []
    for fn in sorted(os.listdir(folder)):
        if fn.lower().endswith(IMG_EXT):
            s, c = extract_feature(os.path.join(folder, fn), k)
            names.append(fn)
            structs.append(s)
            colors.append(c)
    if not names:
        raise RuntimeError(f"图像库里没有图片：{folder}")
    return names, np.stack(structs, axis=1), np.stack(colors, axis=1)


# ----------------------------------------------------------------- ③ 矩阵的秩
def matrix_rank(M, tol=1e-9):
    """用行阶梯形求秩：统计非零主元的个数。"""
    A = np.array(M, dtype=np.float64, copy=True)
    rows, cols = A.shape
    scale = float(np.abs(A).max()) if A.size else 0.0
    if scale == 0.0:
        return 0
    thresh = tol * scale

    r = 0
    for c in range(cols):
        if r >= rows:
            break
        pivot = r + int(np.argmax(np.abs(A[r:, c])))       # 选列主元
        if abs(A[pivot, c]) <= thresh:
            continue                                      # 该列全零，换下一列
        A[[r, pivot]] = A[[pivot, r]]                      # 交换两行
        A[r] = A[r] / A[r, c]                              # 主元归一
        factors = A[:, c].copy()
        factors[r] = 0.0
        A -= np.outer(factors, A[r])                       # 消去该列其余元素
        r += 1
    return r


def consistency(A, b):
    """非齐次线性方程组 Ax = b 的有解判定：r(A) 与 r(A|b) 是否相等。

    相等 → 有解（查询向量能由库中样本线性表示）
    不等 → 无解（只能求最小二乘/正交投影意义下的"最接近"表示）
    """
    r_a = matrix_rank(A)
    r_ab = matrix_rank(np.column_stack([A, b]))
    return r_a, r_ab, r_a == r_ab


# ----------------------------------------------------------------- ④ 正交投影
def gram_schmidt(A, eps=1e-10):
    """施密特正交化：把 A 的列向量变成一组标准正交基 Q（d×r）。"""
    d, n = A.shape
    Q = np.zeros((d, 0))
    for j in range(n):
        v = A[:, j].astype(np.float64).copy()
        for i in range(Q.shape[1]):                        # 逐个减去已有方向上的分量
            v -= float(Q[:, i] @ v) * Q[:, i]
        nv = float(np.linalg.norm(v))
        if nv > eps:
            Q = np.column_stack([Q, v / nv])
    return Q


def projection(A, b):
    """把查询向量 b 投影到 A 的列空间，做正交分解：b = 投影 + 残差。

    返回 (Q, 系数, 投影向量, 残差向量)。
    """
    Q = gram_schmidt(A)
    if Q.shape[1] == 0:
        return Q, np.zeros(0), np.zeros_like(b), b.astype(np.float64).copy()
    coef = Q.T @ b
    proj = Q @ coef
    return Q, coef, proj, b - proj


# ----------------------------------------------------------------- ⑤ 相似度
def cosine_sim(query, A):
    """余弦相似度：夹角越小越相似。struct 已单位化，内积即余弦。"""
    q = query / max(float(np.linalg.norm(query)), 1e-12)
    return q @ A


def euclid_sim(query, A):
    """欧氏距离相似度：距离越小越相似，压到 (0, 1]。"""
    dist = np.linalg.norm(A - query[:, None], axis=0)
    return 1.0 / (1.0 + dist)


def quadratic_sim(query, A, center_gain=0.5):
    """二次型度量：dist² = (a-b)ᵀ M (a-b)，M = diag(w) 是对角正定矩阵。

    权重 w 在画面中心更大、边缘更小 —— 相当于"更相信画面中间的物体"。
    """
    d = A.shape[0]
    k = int(round(np.sqrt(d)))
    yy, xx = np.mgrid[0:k, 0:k]
    cy = cx = (k - 1) / 2.0
    gauss = np.exp(-(((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * (k / 4.0) ** 2)))
    w = 1.0 + center_gain * gauss.ravel()

    diff = A - query[:, None]
    dist2 = np.einsum("ij,ij->j", diff * w[:, None], diff)  # 二次型 xᵀMx
    return 1.0 / (1.0 + np.sqrt(dist2))


def weighted_sim(struct_sims, color_sims, alpha=0.6):
    """⑥ 加权检索：相似度 = α·颜色 + (1-α)·结构。α 越大越看重颜色。"""
    return alpha * color_sims + (1.0 - alpha) * struct_sims


def top_k(sims, k=3):
    """按相似度从大到小取前 k 个下标。"""
    return np.argsort(-sims)[:k]
