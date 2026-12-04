# AGENTS.md

Instructions for AI coding agents (Codex, Claude Code, etc.) working on this repo.

## Project

Cheat Clip Pro turns long videos (YouTube, Google Drive, uploads — mostly podcasts) into vertical 9:16 clips with subtitles, smart face framing, hooks and music.

- **Frontend:** React 19 + TypeScript + Vite in `src/` (port 27888)
- **Backend:** Python FastAPI in `backend/` (port 27889), rendering with ffmpeg, downloading with yt-dlp
- **Face detection:** OpenCV YuNet + SFace embeddings (`backend/video/shot_framing.py`). `face_recognition_sface_2021dec.onnx` is gitignored; without it speaker identity falls back to clothing colour.
- **AI:** external LLM providers only (9router, Gemini, OpenRouter, OpenAI-compatible, local CLIs) via `backend/services/ai_service.py` and `llm_providers_service.py`. No models are bundled.

## Running

```bash
npm run dev            # frontend + backend together
npm run dev-frontend   # vite only
npm run dev-backend    # backend only (node scripts/start-backend.js, uses venv/)
```

## Checks (run before finishing any task)

```bash
npx tsc --noEmit -p .
venv/bin/python -m unittest discover -s tests
```

Both must pass. pytest is not installed; tests use `unittest`. Add tests in `tests/` for new backend logic.

## Map

- `backend/routers/` — API endpoints (`media.py` for preview/framing, `render.py`, `analyze.py`, `downloads.py`)
- `backend/services/render_service.py` — render orchestration (cold open, moments, B-roll, outro)
- `backend/video_engine.py` — builds and runs the ffmpeg render
- `backend/video/` — per-feature video logic (`filtergraph.py`, `shot_framing.py`, `hook_intro.py`, `moments.py`, `reactions.py`, …)
- `backend/schemas/` — request models
- `src/components/ClipStudioSection.tsx` — the Studio panel (preview + render settings)
- `src/hooks/useBatchRender.ts` — sends render jobs / runs browser export
- `src/services/webcodecsRenderer.ts` — in-browser export (WebCodecs)
- `src/utils/framing.ts` — shot framing drawing shared by preview and browser export
- `src/locales/en.ts`, `src/locales/id.ts` — UI strings
- `src/types.ts` — shared types

## Rules

- **Preview must match export.** Framing/tiles are implemented three times: Python ffmpeg (`backend/video/filtergraph.py`, `shot_framing.py`), the Studio canvas preview and the browser renderer (both via `drawShotFrame` in `src/utils/framing.ts`). Changing one means changing the others the same way (e.g. `applyLayoutOverrides` exists in both Python and TS).
- **New render settings** go through the whole path: Studio state + prefs → `prefsSig` (so the "re-render" notice appears) → render payload in `useBatchRender.ts` → `backend/schemas/render.py` → `render_service.py` / `video_engine.py`.
- **UI text** must be added to both `en.ts` and `id.ts`; never hard-code strings in components.
- Keep the AI optional: features must degrade gracefully when no AI provider is configured.
- Never edit or commit `.env`, cookies, `venv/`, `node_modules/`, `exports-draft/`, `backend/temp_clips/`, or downloaded media.
- Don't add large binaries (models, fonts, videos) without saying so.
- Don't commit or push unless asked. Summarise changed files and why at the end.

## Language

The owner writes in Indonesian; reply in Indonesian unless asked otherwise. Code, comments and commit messages stay in English.
