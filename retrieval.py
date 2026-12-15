"""Column-oriented gallery and truncated orthogonal projection."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image, ImageOps

from search import IMG_EXT, euclid_sim, quadratic_sim, weighted_sim


EXTENSIONS = (*IMG_EXT, '.webp', '.gif')


def features(path, k=64):
    with Image.open(path) as image:
        rgb = ImageOps.exif_transpose(image).convert('RGB')
        digest = sha256(str(rgb.size).encode() + rgb.tobytes()).digest()
        pixels = np.asarray(rgb.resize((k, k), Image.Resampling.BILINEAR))
    gray = pixels @ np.array([0.299, 0.587, 0.114]) / 255
    block_side = max(1, k // 8)
    reduced = gray[:block_side * 8, :block_side * 8]
    blocks = reduced.reshape(8, block_side, 8, block_side).mean(axis=(1, 3))
    hist = np.concatenate([np.bincount(channel.ravel() // 16, minlength=16)
                           for channel in pixels.transpose(2, 0, 1)]) / (3 * k * k)
    return {'gray': gray.ravel(), 'hist': hist, 'blocks': blocks.ravel()}, digest


@dataclass
class Gallery:
    paths: list[Path]
    matrices: dict[str, np.ndarray]
    skipped: int
    duplicates: int
    feature_size: int

    @classmethod
    def load(cls, folder, k=64):
        paths, columns, seen = [], [], set()
        skipped = 0
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in EXTENSIONS or not path.is_file():
                continue
            try:
                vectors, digest = features(path, k)
            except (OSError, ValueError, Image.DecompressionBombError):
                skipped += 1
                continue
            paths.append(path)
            columns.append(vectors)
            seen.add(digest)
        if not paths:
            raise ValueError('empty')
        matrices = {key: np.column_stack([v[key] for v in columns]) for key in columns[0]}
        return cls(paths, matrices, skipped, len(paths) - len(seen), k)


class Space:
    def __init__(self, matrix):
        self.matrix = matrix
        u, s, _ = np.linalg.svd(matrix, full_matrices=False)
        tolerance = s[0] * max(matrix.shape) * np.finfo(float).eps
        self.rank = int(np.count_nonzero(s > tolerance))
        self.basis = u[:, :self.rank]

    def project(self, query, k):
        basis = self.basis[:, :k or self.rank]
        projected = basis @ (basis.T @ query)
        return projected, query - projected

    def score(self, query, k, method, kind):
        projected, residual = self.project(query, k)
        matrix = self.matrix
        if method == 'euclid':
            scores = euclid_sim(projected, matrix)
        elif method == 'quadratic' and kind != 'hist':
            scores = quadratic_sim(projected, matrix)
        elif method == 'quadratic':
            # RGB bins have no spatial center. Weight by channel luminance.
            scale = np.sqrt(np.repeat([0.299, 0.587, 0.114], 16))
            scores = euclid_sim(scale * projected, scale[:, None] * matrix)
        else:
            norms = np.linalg.norm(matrix, axis=0)
            denom = np.linalg.norm(projected) * norms
            scores = np.divide(projected @ matrix, denom, out=np.zeros_like(norms),
                               where=denom > 1e-14).clip(-1, 1)
            if not np.any(query):
                scores[norms == 0] = 1
        ratio = np.linalg.norm(residual) / max(np.linalg.norm(query), 1e-14)
        return scores, float(ratio)


@dataclass
class Report:
    hits: list[tuple[Path, float]]
    residual: float
    milliseconds: float
    augmented_rank: int


class Index:
    def __init__(self, gallery, kind):
        self.gallery = gallery
        self.kind = kind
        self.space = Space(gallery.matrices[kind])
        self.color = Space(gallery.matrices['hist']) if kind != 'hist' else self.space

    def retrieve(self, path, method, k, alpha, limit):
        start = perf_counter()
        vectors, _ = features(path, self.gallery.feature_size)
        scores, residual = self.space.score(vectors[self.kind], 0, method, self.kind)
        if method == 'weighted':
            color, _ = self.color.score(vectors['hist'], 0, 'cosine', 'hist')
            scores = weighted_sim(scores, color, alpha)
        order = np.argsort(-scores, kind='stable')[:limit]
        hits = [(self.gallery.paths[i], float(scores[i])) for i in order]
        augmented_rank = self.space.rank + int(residual > 1e-8)
        return Report(hits, residual, (perf_counter() - start) * 1000, augmented_rank)
