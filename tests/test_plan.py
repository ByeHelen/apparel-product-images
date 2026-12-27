"""在项目根目录使用 python3 -m unittest discover -s tests 运行。"""
from pathlib import Path
import json
import struct
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills' / 'apparel-product-images' / 'scripts' / 'plan.py'


def schedule(*args, code=0):
    result = subprocess.run([sys.executable, str(SCRIPT), *args],
                            capture_output=True, text=True, encoding='utf-8')
    if result.returncode != code:
        raise AssertionError((result.returncode, result.stderr, result.stdout))
    return json.loads(result.stdout) if result.stdout else None


class Plans(unittest.TestCase):
    def test_full(self):
        report = schedule('--colors', '岩灰')
        self.assertEqual(report['total'], 11)
        self.assertTrue(report['confirm_badge'])
        self.assertEqual(sum('详情' in r['folders'] for r in report['tasks']), 7)

    def test_two_colors(self):
        report = schedule('--types', '234567', '--colors', '岩灰', '栗棕')
        self.assertEqual(report['total'], 18)
        self.assertFalse(report['confirm_badge'])
        self.assertTrue(all(r['badge'] is None for r in report['tasks']))

    def test_mix(self):
        report = schedule('--types', '234567', '--colors', '岩灰', '栗棕',
                          '--photo-only', '黑色', '--views', '插兜', '坐姿', '--badge', 'none')
        self.assertEqual(report['total'], 22)
        self.assertEqual(len(set(t['file'] for t in report['tasks'])), 22)
        self.assertEqual(sum(t['ratio'] == '3x4' for t in report['tasks']), 14)
        self.assertFalse(report['confirm_badge'])

    def test_ratio_constraint(self):
        args = ('--types', '477', '--colors', '岩灰', '--ratio', '1x1')
        report = schedule(*args, code=1)
        self.assertEqual(len(report['skipped']), 1)
        self.assertEqual(report['total'], 1)
        self.assertEqual(report['tasks'][0]['kind'], 4)

    def test_square_extra(self):
        report = schedule('--types', '4457', '--colors', '红', '--square-extra')
        self.assertEqual(report['total'], 5)

    def test_names_and_ids(self):
        schedule('--types', '182', '--colors', '绿', code=2)
        schedule('--colors', '藏蓝', '--photo-only', '藏蓝', code=2)
        schedule('--colors', '../x', code=2)
        schedule('--colors', '蓝', '--views', '坐', '坐', code=2)

    def test_headers(self):
        # Minimal synthetic headers exercise size parsing only.
        with tempfile.TemporaryDirectory() as parent:
            args = ('--types', '7', '--colors', '黑色', '--check', parent)
            item = schedule(*args, code=1)
            self.assertEqual(len(item['errors']), 1)
            f = Path(parent) / item['tasks'][0]['file']
            f.write_bytes(b'bad header')
            self.assertEqual(len(schedule(*args, code=1)['errors']), 1)
            png = bytes.fromhex('89504e470d0a1a0a0000000d49484452')
            f.write_bytes(png + struct.pack('>II', 100, 100))
            self.assertEqual(len(schedule(*args, code=1)['errors']), 1)
            f.write_bytes(png + struct.pack('>II', 900, 1200))
            self.assertEqual(schedule(*args)['errors'], [])
            f.with_suffix('.jpg').write_bytes(bytes.fromhex('ffd8 ffc0 000b 08 04b0 0384 01 01 11 00'))
            self.assertEqual(schedule(*args, '--ext', 'jpg')['errors'], [])
            webp = b'RIFF' + bytes(4) + b'WEBPVP8X' + bytes(8)
            f.with_suffix('.webp').write_bytes(webp + (899).to_bytes(3, 'little') + (1199).to_bytes(3, 'little'))
            self.assertEqual(schedule(*args, '--ext', 'webp')['errors'], [])
