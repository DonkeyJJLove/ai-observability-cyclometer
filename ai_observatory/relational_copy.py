"""Defensive copies of observed JSON values, shared by every native observer.

Exact JSON scalar types are immutable, so copying them needs no memo lookup or
general Python object reconstruction. Lists and dictionaries still get fresh
containers, with a memo preserving repeated references and cycles. Other Python
types use the ordinary deepcopy implementation, preserving the existing input
boundary: this helper neither converts unsupported objects into JSON nor accepts
observations that the projection/canonical encoder would reject.
"""
from __future__ import annotations

from copy import deepcopy


def copy_value(value, memo=None):
    """Match deepcopy for JSON graphs without sharing mutable caller state."""
    kind = type(value)
    if kind is str or kind is int or kind is float or kind is bool or value is None:
        return value
    if kind is not dict and kind is not list:
        return deepcopy(value, memo)

    if memo is None:
        memo = {}
    identity = id(value)
    if identity in memo:
        return memo[identity]
    if kind is list:
        result = []
        memo[identity] = result
        result.extend(copy_value(item, memo) for item in value)
        return result

    result = {}
    memo[identity] = result
    for key, item in value.items():
        result[copy_value(key, memo)] = copy_value(item, memo)
    return result
