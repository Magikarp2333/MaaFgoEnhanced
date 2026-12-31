"""Read a single cropped text line using the bundled OCR model on desktop and Android."""
from functools import lru_cache
from pathlib import Path


class LineReader:
    def __init__(self, model, keys):
        from .onnx_session import create_session
        self.session = create_session(model, intra_op_num_threads=1, allow_directml=False)
        self.input_name = self.session.get_inputs()[0].name
        self.keys = Path(keys).read_text(encoding='utf-8').splitlines() + [' ']

    def read(self, image, binary=False):
        import cv2
        import numpy as np
        if binary:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            _, gray = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
            image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        height, width = image.shape[:2]
        resized_width = min(1536, max(8, round(width * 48 / height)))
        tensor = cv2.resize(image, (resized_width, 48), interpolation=cv2.INTER_CUBIC)
        tensor = (tensor[:, :, ::-1].astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)[None]
        probabilities = self.session.run(None, {self.input_name: tensor})[0][0]
        indexes = probabilities.argmax(axis=1)
        result, scores, previous = [], [], 0
        for index, score in zip(indexes, probabilities.max(axis=1)):
            if index and index != previous:
                result.append(self.keys[index-1] if index <= len(self.keys) else '?')
                scores.append(float(score))
            previous = index
        return ''.join(result), sum(scores) / len(scores) if scores else 0.0


@lru_cache(maxsize=2)
def load_reader(root, reader_type=LineReader):
    root = Path(root)
    for relative in ('resource/model/ocr', 'assets/resource/model/ocr',
                     'resource/base/model/ocr', 'assets/resource/base/model/ocr',
                     'resource/base/model/OCR', 'assets/resource/base/model/OCR'):
        directory = root / relative
        if (directory / 'rec.onnx').is_file() and (directory / 'keys.txt').is_file():
            return reader_type(directory / 'rec.onnx', directory / 'keys.txt')
    raise FileNotFoundError('缺少文字识别模型 rec.onnx 或字典 keys.txt。')
