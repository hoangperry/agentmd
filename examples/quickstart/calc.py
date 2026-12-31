"""Tiny arithmetic helpers for the offline agentmd quickstart demo."""

from __future__ import annotations


def add(a: float, b: float) -> float:
    return a + b


def sub(a: float, b: float) -> float:
    return a - b


def safe_div(numerator: float, denominator: float) -> float:
    if denominator == 0:
        raise ValueError("denominator must be non-zero")
    return numerator / denominator


def clamp(value: float, low: float, high: float) -> float:
    if low > high:
        raise ValueError("low must be <= high")
    return max(low, min(high, value))
