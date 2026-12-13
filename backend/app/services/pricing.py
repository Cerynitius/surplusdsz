"""Hourly credit rate of an instance on a machine."""

from __future__ import annotations

from typing import Any

from app.models import Machine

# Used only to estimate a slice that the node has not normalized yet.
DEFAULT_CARD_MIB = 16384
CTX_MIB = 384


def slice_frac(mem_mib: int, sm_pct: int, card_mib: int = DEFAULT_CARD_MIB, ctx_mib: int = CTX_MIB) -> float:
    """Part of a card a slice takes: the larger of its memory (with the CUDA context
    reserve) and its SM share. Same rule as the node allocator."""
    if not sm_pct:
        sm_pct = max(10, min(100, round(100 * (mem_mib + ctx_mib) / card_mib)))
    return round(min(1.0, max((mem_mib + ctx_mib) / card_mib, sm_pct / 100)), 4)


def gpu_cards(spec_or_alloc: dict[str, Any], card_mib: int = DEFAULT_CARD_MIB) -> float:
    """Whole-card equivalents: a slice of 3712 MiB / 25 % on a 16 GB card = 0.25."""
    if "gpus" in spec_or_alloc:                         # allocation reported by the node
        total = 0.0
        for g in spec_or_alloc["gpus"]:
            if g.get("frac"):
                total += float(g["frac"])
            elif g.get("mem_limit_mib") is None:
                total += 1.0
            else:
                total += (g.get("sm_limit_pct") or 100) / 100
        return round(total, 4)
    g = spec_or_alloc.get("gpu") or {}
    count = int(g.get("count", 0))
    if count <= 0:
        return 0.0
    if count > 1:
        return float(count)
    if g.get("frac"):
        return float(g["frac"])
    if g.get("mem_mib"):
        return slice_frac(int(g["mem_mib"]), int(g.get("sm_pct") or 0), card_mib)
    if g.get("share"):                                  # older n/4 form
        return min(1.0, int(g["share"]) / 4)
    return 1.0


def hourly_rate(machine: Machine, spec: dict[str, Any], gpu_mode: str = "normal",
                card_mib: int = DEFAULT_CARD_MIB) -> float:
    cards = 0.0 if gpu_mode == "none" else gpu_cards(spec, card_mib)
    return round(
        float(spec["cpus"]) * machine.price_cpu
        + float(spec["mem_gb"]) * machine.price_mem
        + cards * machine.price_gpu,
        4,
    )


def breakdown(machine: Machine, spec: dict[str, Any], gpu_mode: str = "normal",
              card_mib: int = DEFAULT_CARD_MIB) -> dict:
    cards = 0.0 if gpu_mode == "none" else gpu_cards(spec, card_mib)
    return {
        "cpu": round(float(spec["cpus"]) * machine.price_cpu, 4),
        "mem": round(float(spec["mem_gb"]) * machine.price_mem, 4),
        "gpu": round(cards * machine.price_gpu, 4),
        "gpu_cards": cards,
        "total": hourly_rate(machine, spec, gpu_mode, card_mib),
    }
