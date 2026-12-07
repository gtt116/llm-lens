"""Prometheus text exposition parsing, including histograms, for direct scrape mode."""

from __future__ import annotations

import math
import urllib.request
from dataclasses import dataclass
from typing import Optional

from prometheus_client.parser import text_string_to_metric_families


@dataclass
class Sample:
    name: str
    labels: dict[str, str]
    value: float
    timestamp: Optional[float] = None


def parse_text(text: str) -> list[Sample]:
    samples: list[Sample] = []
    for family in text_string_to_metric_families(text):
        for s in family.samples:
            samples.append(Sample(s.name, dict(s.labels), float(s.value), s.timestamp))
    return samples


def fetch(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"Accept": "text/plain"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def histogram_quantile(q: float, buckets: list[tuple[float, float]]) -> Optional[float]:
    """Prometheus-style bucket interpolation.

    `buckets` is [(upper_bound, cumulative_count)] including +Inf, sorted.
    """
    if not buckets:
        return None
    buckets = sorted(buckets, key=lambda b: b[0])
    total = buckets[-1][1]
    if total <= 0:
        return None
    rank = q * total
    prev_bound = 0.0
    prev_count = 0.0
    for bound, count in buckets:
        if math.isinf(bound):
            return prev_bound if prev_bound > 0 else None
        if count >= rank:
            if count == prev_count:
                return bound
            return prev_bound + (bound - prev_bound) * (rank - prev_count) / (count - prev_count)
        prev_bound, prev_count = bound, count
    return None
