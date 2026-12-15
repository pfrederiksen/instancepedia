"""Sorting options for instance list"""

from enum import Enum
from src.models.instance_type import InstanceType


def _price_or_missing(inst: InstanceType) -> float:
    """On-demand price, or infinity when the price has not loaded yet."""
    if inst.pricing is None or inst.pricing.on_demand_price is None:
        return float("inf")
    return inst.pricing.on_demand_price


def _price_high_key(inst: InstanceType) -> tuple:
    """Priced instances first, most expensive at the top. Unpriced stay last."""
    if inst.pricing is None or inst.pricing.on_demand_price is None:
        return (1, 0.0, inst.instance_type)
    return (0, -inst.pricing.on_demand_price, inst.instance_type)


class SortOption(Enum):
    """Available sort options"""
    DEFAULT = ("Instance Type (A-Z)", lambda inst: inst.instance_type.lower())
    PRICE_LOW_HIGH = ("Price (Low-High)", lambda inst: (_price_or_missing(inst), inst.instance_type))
    PRICE_HIGH_LOW = ("Price (High-Low)", _price_high_key)
    VCPU_LOW_HIGH = ("vCPU (Low-High)", lambda inst: (inst.vcpu_info.default_vcpus, inst.instance_type))
    VCPU_HIGH_LOW = ("vCPU (High-Low)", lambda inst: (-inst.vcpu_info.default_vcpus, inst.instance_type))
    MEMORY_LOW_HIGH = ("Memory (Low-High)", lambda inst: (inst.memory_info.size_in_gb, inst.instance_type))
    MEMORY_HIGH_LOW = ("Memory (High-Low)", lambda inst: (-inst.memory_info.size_in_gb, inst.instance_type))

    def __init__(self, display_name: str, key_func):
        self.display_name = display_name
        self.key_func = key_func

    def sort(self, instances: list[InstanceType]) -> list[InstanceType]:
        """Sort instances according to this option"""
        return sorted(instances, key=self.key_func)

    @classmethod
    def get_next(cls, current: 'SortOption') -> 'SortOption':
        """Get the next sort option in the cycle"""
        options = list(cls)
        current_index = options.index(current)
        next_index = (current_index + 1) % len(options)
        return options[next_index]
