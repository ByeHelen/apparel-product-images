#!/usr/bin/env python3
"""输出服装套图 JSON 清单，按需核对平铺目录的文件名和图像尺寸。只读，离线。"""
import argparse
import json
import re
import sys
from pathlib import Path

KINDS = dict(enumerate((
    "商品摄影图", "商品海报图", "场景展示图", "细节特写图",
    "成分解析图", "效果对比图", "规格表",
), 1))
DUAL = {1, 2, 3, 6}


def labels(words):
    cleaned = [word.strip() for word in words]
    for word in cleaned:
        if (not word or word.endswith(".") or len(word) > 64 or
                re.search(r'[/\\:*?"<>|\x00-\x1f]', word)):
            raise ValueError("名称含路径、特殊字符、空值或过长")
    if len({word.casefold() for word in cleaned}) != len(cleaned):
        raise ValueError("颜色或动作名不可重复，主色和仅摄影颜色也不能重复")
    return cleaned


def dimensions(path):
    """读取常见图片的头部，返回编码尺寸，不应用 EXIF 方向。"""
    with path.open("rb") as stream:
        data = stream.read(32)
        if (data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24
                and data[12:16] == b"IHDR"):
            return ("png", int.from_bytes(data[16:20], "big"),
                    int.from_bytes(data[20:24], "big"))
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
            if data[12:16] == b"VP8X":
                return ("webp", 1 + int.from_bytes(data[24:27], "little"),
                        1 + int.from_bytes(data[27:30], "little"))
            if data[12:16] == b"VP8L" and data[20] == 47:
                n = int.from_bytes(data[21:25], "little")
                return "webp", (n & 16383) + 1, ((n >> 14) & 16383) + 1
            if data[12:16] == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
                return ("webp", int.from_bytes(data[26:28], "little") & 16383,
                        int.from_bytes(data[28:30], "little") & 16383)
        if data[:2] == b"\xff\xd8":
            stream.seek(2)
            while stream.tell() < 8 * 1024 * 1024 and stream.read(1) == b"\xff":
                code = stream.read(1)
                while code == b"\xff" and stream.tell() < 8 * 1024 * 1024:
                    code = stream.read(1)
                if not code or code[0] in (0xD9, 0xDA):
                    break
                if code[0] == 1 or 0xD0 <= code[0] <= 0xD8:
                    continue
                length = int.from_bytes(stream.read(2), "big")
                if length < 2:
                    break
                if 0xC0 <= code[0] <= 0xCF and code[0] not in (0xC4, 0xC8, 0xCC):
                    frame = stream.read(5)
                    if length < 8 or len(frame) != 5:
                        break
                    return ("jpg", int.from_bytes(frame[3:5], "big"),
                            int.from_bytes(frame[1:3], "big"))
                stream.seek(length - 2, 1)
    raise ValueError("不能识别图像头")


def folders(kind, ratio):
    if ratio == "1x1":
        return ["1比1主图" if kind == 1 else "1比1附图"]
    return ["3比4主图", "详情"] if kind in DUAL else ["详情"]


def plan(args):
    if not re.fullmatch("[1-7]+", args.types):
        raise ValueError("--types 只接受连续书写的类目号 1 到 7")
    kinds = list(dict.fromkeys(map(int, args.types)))
    colors = labels(args.colors + args.photo_only)
    views = labels(args.views) if args.views else [""]
    sku = labels([args.sku])[0] if args.sku else ""
    skipped = []
    tasks, seen = [], set()
    for index, color in enumerate(colors):
        for kind in (kinds if index < len(args.colors) else [1]):
            if args.ratio == "1x1" and kind == 7:
                skipped.append(color + " 的规格表仅支持 3x4")
                continue
            if args.ratio != "auto":
                ratios = [args.ratio]
            elif kind in DUAL or (args.square_extra and kind in (4, 5)):
                ratios = ["3x4", "1x1"]
            else:
                ratios = ["3x4"]
            for ratio in ratios:
                for view in (views if kind == 1 else [""]):
                    parts = (sku, color, f"{kind:02d}", KINDS[kind], view, ratio)
                    name = "-".join(filter(None, parts)) + "." + args.ext
                    if len(name.encode("utf-8")) > 255 or name.casefold() in seen:
                        raise ValueError("文件名过长或重复，请缩短或区分名称")
                    seen.add(name.casefold())
                    tasks.append(dict(color=color, kind=kind, title=KINDS[kind],
                                      ratio=ratio, view=view, file=name,
                                      badge=args.badge if kind == 1 else None,
                                      folders=folders(kind, ratio)))
    return dict(total=len(tasks), skipped=skipped,
                confirm_badge=any(row["badge"] == "pending" for row in tasks),
                tasks=tasks)


def inspect(root, report, ext):
    errors = []
    for row in report["tasks"]:
        path = root / row["file"]
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError("缺文件或不是普通文件")
            codec, w, h = dimensions(path)
            row["pixels"] = [w, h]
            a, b = map(int, row["ratio"].split("x"))
            if codec != ("jpg" if ext == "jpeg" else ext):
                raise ValueError("编码格式与扩展名不符")
            if not w or not h or w * b != h * a:
                raise ValueError(f"比例不符，实际为 {w}×{h}")
        except (OSError, ValueError) as error:
            errors.append(dict(file=row["file"], error=str(error)))
    report["errors"] = errors
    return bool(errors)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--types", default="1234567", help="数字串，如 234567")
    p.add_argument("--colors", nargs="+", required=True, help="按所选类目生成的颜色")
    p.add_argument("--photo-only", nargs="+", default=[], help="额外仅做摄影的颜色")
    p.add_argument("--sku", default="", help="款号前缀")
    p.add_argument("--views", nargs="+", help="仅摄影图的多个动作名称")
    p.add_argument("--badge", default="pending",
                   choices=["pending", "none", "down90", "down", "graphene", "custom"],
                   help="摄影角标，依次为待确认、无、90%% 白鸭绒、白鸭绒、石墨烯、自定")
    p.add_argument("--ratio", choices=["auto", "3x4", "1x1"], default="auto")
    p.add_argument("--square-extra", action="store_true", help="默认比例下为 4、5 增加方图")
    p.add_argument("--ext", choices=["png", "jpg", "jpeg", "webp"], default="png")
    p.add_argument("--check", type=Path, help="核对平铺目录的预期文件与编码尺寸")
    args = p.parse_args()
    try:
        report = plan(args)
    except ValueError as error:
        p.error(str(error))
    failed = bool(report["skipped"])
    if args.check is not None:
        if not args.check.is_dir():
            p.error("--check 需要已存在的目录")
        failed |= inspect(args.check, report, args.ext)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
