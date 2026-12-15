import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path
import tempfile
import unittest

from PIL import Image
import numpy as np

from retrieval import Gallery, Index


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        for index in range(4):
            image = np.zeros((48, 48, 3), dtype=np.uint8)
            image[..., 0] = index * 50
            image[index * 8:(index + 1) * 8, :, 1] = 255
            Image.fromarray(image).save(self.folder / f'image_{index}.png')
        Image.open(self.folder / 'image_0.png').save(self.folder / 'copy.png')

    def tearDown(self):
        self.temp.cleanup()

    def test_gallery_features_rank_duplicates_and_search(self):
        gallery = Gallery.load(self.folder, 32)
        self.assertEqual(gallery.matrices['gray'].shape, (1024, 5))
        self.assertEqual(gallery.duplicates, 1)
        index = Index(gallery, 'gray')
        report = index.retrieve(self.folder / 'image_2.png', 'weighted', 0, .6, 3)
        self.assertEqual(report.hits[0][0].name, 'image_2.png')
        self.assertGreaterEqual(report.residual, 0)
        self.assertEqual(index.space.rank, 4)
        outside = np.random.default_rng(4).integers(0, 256, (32, 32, 3), dtype=np.uint8)
        query = self.folder / 'outside.png'
        Image.fromarray(outside).save(query)
        report = index.retrieve(query, 'cosine', 0, .6, 1)
        self.assertEqual(report.augmented_rank, index.space.rank + 1)
        self.assertGreater(report.residual, 1e-8)

    def test_all_metrics_return_ranked_hits(self):
        gallery = Gallery.load(self.folder, 24)
        query = self.folder / 'image_1.png'
        for kind in ('gray', 'hist', 'blocks'):
            index = Index(gallery, kind)
            for method in ('cosine', 'euclid', 'quadratic', 'weighted'):
                report = index.retrieve(query, method, 0, .5, 2)
                self.assertEqual(len(report.hits), 2)
                self.assertTrue(report.hits[0][1] >= report.hits[1][1])


if __name__ == '__main__':
    unittest.main()
