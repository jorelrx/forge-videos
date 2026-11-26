# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One operator: the owner of the YouTube channel Conquistas Cósmicas, working alone at a desktop with a large monitor. They plan the next episode, start the pipeline, step in when it pauses for an editorial decision or fails, and publish the finished video and its derived Shorts. They know the pipeline exists but should not need to remember where each control lives.

## Product Purpose

Forge Studio is the web panel of the forge-videos pipeline. It turns a theme (or a pauta closed on the creative board) into a researched, narrated, illustrated and packaged Portuguese video, then publishes it to YouTube. Success is an operator who always knows what needs them right now, decides it in one place, and gets a video from idea to published without hunting through screens.

## Positioning

Every claim in a script is backed by a citable passage from the acervo of public-domain books; there is no web search fallback. The Studio shows that provenance (sources, citations, source cards) and never lets a video ship without it.

## Operating Context

- Flow of one episode: Próximo vídeo (creative board: proposals, pauta, generation flow) → execution (pesquisa, roteiro, plano de mídia, áudio, imagens, montagem, validação) → optional editorial checkpoints (choose the cut, approve opening/thumbnail, resolve pauta conflict) → publication package → upload to YouTube → derived Shorts → performance at D+7 / D+28.
- Runs are executed by a single worker with one GPU consumer resident at a time; runs queue.
- Backend is the FastAPI app on 127.0.0.1:8765; the Next.js panel proxies `/api`. Login is Google, one account, one or more channels.

## Capabilities and Constraints

- Desktop-first. Mobile is not a target.
- Portuguese UI copy (pt-BR). Domain terms the operator already uses: pauta, roteiro, recorte, fluxo de geração, execução, etapa, acervo, Short derivado, publicação.
- Runs can be paused, resumed, and have a stage retried; editorial checkpoints pause the run until the operator decides.
- Publishing is always private or scheduled.

## Brand Commitments

- Name: Forge Studio. Channel voice is calm, second person, no hype; the panel copy follows the same restraint.
- Existing dark interface identity is kept; the work on it is UX refinement, not a visual redesign (confirmed 2026-11-24).

## Evidence on Hand

Real data lives in the running instance (channel analytics, runs, artifacts). No testimonials or external claims exist and none should be invented.

## Product Principles

1. Show what needs the operator first. A decision waiting on them is never buried below logs or outputs.
2. One place per job: plan, produce, publish, measure. The same object (an execution) is not split across unrelated screens.
3. Progress is legible at a glance; technical detail (event log, service latency) is available but out of the way.
4. Provenance stays visible: sources and citations are part of the product, not debug output.

## Accessibility & Inclusion

Keep existing keyboard and screen-reader support (aria labels, focus handling, reduced motion) intact; no regressions.
