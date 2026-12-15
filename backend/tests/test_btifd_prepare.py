import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from scripts.prepare_btifd_dataset import prepare


class BTIFDPreparationTests(unittest.TestCase):
    def test_only_paired_lwir_and_vis_are_published(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            for modality in ('LWIR', 'VIS', 'NIR'):
                directory = source / modality
                directory.mkdir(parents=True)
                for index in range(1, 31):
                    Image.new('L', (8, 6), index).save(directory / f'{index}_ori_{modality}.png')
            report = prepare(source, root)
            output = root / 'btifd-prepared'
            self.assertEqual(report['paired_test_samples'], 30)
            self.assertEqual(len(list((output / 'test/btifd/inf').glob('*.png'))), 30)
            self.assertEqual(len(list((output / 'test/btifd/vis').glob('*.png'))), 30)
            self.assertFalse(list(output.rglob('*NIR*')))
            config = json.loads((output / 'dataset-import.json').read_text())
            self.assertEqual(config['protocol']['allowed_metrics'], ['fusion', 'iqa'])
            with (output / 'source-map.csv').open(encoding='utf-8-sig') as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 30)

    def test_mismatched_pairs_are_rejected(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'LWIR').mkdir()
            (root / 'VIS').mkdir()
            Image.new('L', (8, 6)).save(root / 'LWIR/1_ori_LWIR.png')
            with self.assertRaisesRegex(ValueError, 'matching BTIFD'):
                prepare(root, root)
