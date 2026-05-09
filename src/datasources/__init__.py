"""Pluggable telemetry data sources.

A DataSource hides where logs / metrics / traces come from so the executor
agent can stay generic. The OpenRCA adapter reads the CSV layout published
by Microsoft's OpenRCA benchmark; additional adapters (CloudWatch, Loki,
Elastic, ...) plug in by implementing the same Protocol.
"""

from .base import DataSource, LogEntry, MetricPoint, TraceEntry
from .factory import get_datasource, register_datasource
from .openrca import OpenRCADataSource

__all__ = [
    "DataSource",
    "LogEntry",
    "MetricPoint",
    "TraceEntry",
    "OpenRCADataSource",
    "get_datasource",
    "register_datasource",
]
