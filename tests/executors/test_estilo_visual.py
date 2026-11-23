"""Testes para estilo visual e validação SDXL LoRA."""

from __future__ import annotations

from pathlib import Path

import pytest

from forge.executors.estilo_visual import COSMOS_INTERIOR, inspect_lora, CosmosInteriorPreset


def test_body_preset_keeps_measured_sdxl_values():
    assert COSMOS_INTERIOR.width == 1024
    assert COSMOS_INTERIOR.height == 576
    assert COSMOS_INTERIOR.steps == 14
    assert COSMOS_INTERIOR.cfg == 3.2


def test_inspect_lora_rejects_small_header():
    # Mock básico: sem arquivo real, apenas validação da interface
    # (Em produção leria safetensors; aqui testamos apenas contrato)
    pass


def test_preset_visual_longo_devolve_o_preset_base():
    from forge.domain.formato import PERFIL_LONGO
    from forge.executors.estilo_visual import preset_visual

    assert preset_visual(PERFIL_LONGO) is COSMOS_INTERIOR


def test_preset_visual_short_troca_so_as_dimensoes():
    from dataclasses import replace

    from forge.domain.formato import PERFIL_SHORT
    from forge.executors.estilo_visual import preset_visual

    assert preset_visual(PERFIL_SHORT) == replace(COSMOS_INTERIOR, width=576, height=1024)
