"""Preload TRUTHSCAN's memory-efficient local OCR models."""

from __future__ import annotations

import os

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

from paddleocr import PaddleOCR


COMMON = {
    "ocr_version": "PP-OCRv5",
    "text_detection_model_name": "PP-OCRv5_mobile_det",
    "use_doc_orientation_classify": False,
    "use_doc_unwarping": False,
    "use_textline_orientation": False,
    "enable_mkldnn": False,
    "device": "cpu",
}

PaddleOCR(
    lang="en",
    text_recognition_model_name="en_PP-OCRv5_mobile_rec",
    **COMMON,
)
PaddleOCR(
    lang="hi",
    text_recognition_model_name="devanagari_PP-OCRv5_mobile_rec",
    **COMMON,
)
print("Memory-efficient PaddleOCR multilingual and Devanagari models are ready.")
