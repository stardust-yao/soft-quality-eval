# -*- coding: utf-8 -*-
"""Plain-language readability review：prepare、validate、report。"""
from .report.review import validate_review
from .workflow import prepare_case

__version__ = "0.2.0"
__all__ = ["prepare_case", "validate_review"]
