"""Perfil de formato da run: tudo que difere entre vídeo longo e Short.

Agentes, gates e executores leem campos do perfil; nenhum deles testa o nome
do formato. Run sem `formato` no snapshot é longa.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict

from forge.domain.roteiro import (
    ARQUITETURA,
    ARQUITETURA_SHORT,
    NarrativeSection,
    canonizar_nome,
)

if TYPE_CHECKING:
    from forge.infrastructure.config import Settings

Formato = Literal["longo", "short"]
_FORMATOS: tuple[str, ...] = ("longo", "short")


class PerfilFormato(BaseModel):
    model_config = ConfigDict(frozen=True)

    formato: Formato
    arquitetura: tuple[NarrativeSection, ...]
    palavras_minimo: int
    palavras_maximo: int | None
    palavras_aviso: int | None
    video_largura: int
    video_altura: int
    imagem_largura: int
    imagem_altura: int
    midia_alvo_segundos: int | None
    prompt_plan: str
    prompt_write: str
    prompt_review: str
    prompt_beats: str
    prompt_embalagem: str
    thumbnail: bool
    capitulos: bool
    comentario_fixado: bool
    cartoes_tela_cheia: bool
    legenda_queimada: bool
    # Frações da altura do vídeo: tamanho da fonte e distância da base.
    legenda_tamanho: float
    legenda_margem_v: float
    enviar_srt: bool
    # Segura a imagem final por `cauda_final_segundos` depois da narração.
    cauda_final: bool
    # Cauda quando a run não diz; None = a das Settings (o longo), 0.0 = sem cauda (o Short).
    cauda_padrao_segundos: float | None
    proibe_referencia_longo: bool
    duracao_maxima_segundos: float | None
    duracao_aviso_segundos: float | None
    # Só o perfil que muda as settings da run as sobrescreve; o longo as deixa como o operador pôs.
    sobrescreve_settings: bool
    # Pares (skill do longo, skill do formato): troca de nome antes de `load_skills`.
    skills: tuple[tuple[str, str], ...] = ()

    @property
    def nomes(self) -> list[str]:
        return [secao.nome for secao in self.arquitetura]

    def skills_de(self, nomes: list[str]) -> list[str]:
        """Nomes de skill do formato: o que o perfil substitui, o resto igual."""
        trocas = dict(self.skills)
        return [trocas.get(nome, nome) for nome in nomes]

    def canonizar(self, nome: str) -> str:
        return canonizar_nome(nome, self.arquitetura)

    def aplicar(self, settings: Settings) -> Settings:
        """Cópia das settings com as dimensões de imagem (e alvo de mídia) do perfil.

        O longo devolve as próprias settings: um override do operador vale.
        """
        if not self.sobrescreve_settings:
            return settings
        mudancas: dict[str, Any] = {
            "image_width": self.imagem_largura,
            "image_height": self.imagem_altura,
        }
        if self.midia_alvo_segundos is not None:
            mudancas["midia_alvo_segundos"] = self.midia_alvo_segundos
        return settings.model_copy(update=mudancas)


PERFIL_LONGO = PerfilFormato(
    formato="longo",
    arquitetura=ARQUITETURA,
    palavras_minimo=1500, palavras_maximo=None, palavras_aviso=2800,
    video_largura=1920, video_altura=1080,
    imagem_largura=1024, imagem_altura=576,
    midia_alvo_segundos=None,
    prompt_plan="plan", prompt_write="write_secao", prompt_review="review",
    prompt_beats="beats", prompt_embalagem="embalagem",
    thumbnail=True, capitulos=True, comentario_fixado=True,
    # Legenda acima do rodapé de fonte (canto inferior esquerdo, ~0,055 da
    # altura): as duas nunca se encostam.
    cartoes_tela_cheia=True, legenda_queimada=True, enviar_srt=True,
    legenda_tamanho=0.065, legenda_margem_v=0.15,
    cauda_final=True, cauda_padrao_segundos=None,
    proibe_referencia_longo=False,
    duracao_maxima_segundos=None, duracao_aviso_segundos=None,
    sobrescreve_settings=False,
)

PERFIL_SHORT = PerfilFormato(
    formato="short",
    arquitetura=ARQUITETURA_SHORT,
    palavras_minimo=100, palavras_maximo=175, palavras_aviso=None,
    video_largura=1080, video_altura=1920,
    imagem_largura=576, imagem_altura=1024,
    midia_alvo_segundos=7,
    prompt_plan="plan_short", prompt_write="write_short_secao", prompt_review="review_short",
    prompt_beats="beats_short", prompt_embalagem="embalagem_short",
    thumbnail=False, capitulos=False, comentario_fixado=False,
    # Margem alta: a interface do YouTube cobre a faixa de baixo do Short.
    cartoes_tela_cheia=False, legenda_queimada=True, enviar_srt=False,
    legenda_tamanho=0.045, legenda_margem_v=0.28,
    cauda_final=True, cauda_padrao_segundos=0.0,
    proibe_referencia_longo=True,
    duracao_maxima_segundos=180, duracao_aviso_segundos=75,
    sobrescreve_settings=True,
    skills=(("story", "story_short"), ("retention", "retention_short"), ("canal", "canal_short")),
)

_PERFIS: dict[str, PerfilFormato] = {"longo": PERFIL_LONGO, "short": PERFIL_SHORT}


def perfil_de(formato: Formato) -> PerfilFormato:
    return _PERFIS[formato]


def formato_da_run(config_snapshot: Mapping[str, Any]) -> Formato:
    """Formato gravado no snapshot; ausente é longo, desconhecido falha."""
    valor = config_snapshot.get("formato", "longo")
    if valor not in _FORMATOS:
        raise ValueError(f"formato desconhecido: {valor!r}; esperado um de {list(_FORMATOS)}")
    return valor  # type: ignore[return-value]


__all__ = [
    "Formato", "PERFIL_LONGO", "PERFIL_SHORT", "PerfilFormato", "formato_da_run", "perfil_de",
]
