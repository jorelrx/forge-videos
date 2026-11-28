"""Seleção pura de quais etapas prontas de uma run podem rodar juntas."""

from collections.abc import Callable, Sequence

from forge.domain.operacao import DEPENDENCIAS, ETAPAS, StageName, StageRun, StageStatus

Seletor = Callable[[Sequence[StageRun]], list[StageRun]]

_IMPEDEM = frozenset(
    {
        StageStatus.PAUSED,
        StageStatus.PAUSING,
        StageStatus.FAILED,
        StageStatus.INTERRUPTED,
        StageStatus.INVALIDATED,
        StageStatus.RUNNING,
    }
)


def recursos_locais(stage: StageName, *, image_provider: str) -> frozenset[str]:
    """Recursos da máquina que a etapa disputa. Vazio = só rede/nuvem."""
    if stage == StageName.AUDIO:
        return frozenset({"tts"})
    if stage == StageName.IMAGENS:
        return frozenset() if image_provider == "codex" else frozenset({"imagem"})
    return frozenset({"local"})


def etapas_prontas(stages: Sequence[StageRun]) -> list[StageRun]:
    """Etapas `pending` com dependências cumpridas, na ordem de ETAPAS.

    Qualquer etapa parada, falha ou rodando esvazia o resultado: a run não
    avança por cima dela.
    """
    atual = {s.stage: s for s in stages}
    if any(s.status in _IMPEDEM for s in stages):
        return []

    def cumprida(etapa: StageName) -> bool:
        s = atual.get(etapa)
        return s is not None and s.status == StageStatus.SUCCEEDED

    return [
        atual[e]
        for e in ETAPAS
        if e in atual
        and atual[e].status == StageStatus.PENDING
        and all(cumprida(d) for d in DEPENDENCIAS[e])
    ]


def grupo_paralelo(
    prontas: Sequence[StageRun], *, image_provider: str, ligado: bool
) -> list[StageRun]:
    """Maior prefixo de `prontas` com no máximo uma etapa que usa recurso local."""
    if not ligado:
        return list(prontas[:1])
    grupo: list[StageRun] = []
    locais = 0
    for s in prontas:
        if recursos_locais(s.stage, image_provider=image_provider):
            if locais:
                break
            locais += 1
        grupo.append(s)
    return grupo
