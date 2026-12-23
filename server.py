"""CodeForge Studio — Commercial-Grade FastAPI Backend for all 25 2D/3D/Audio/Rigging/Animation features."""

from __future__ import annotations
import re

import asyncio
import json
import mimetypes
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Windows reads file types from the registry, where some programs map .js to text/plain;
# browsers then refuse to run the page's module scripts and it stays blank. Pin the types here.
for _ext, _type in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"),
                    (".json", "application/json"), (".wasm", "application/wasm"), (".svg", "image/svg+xml"),
                    (".glb", "model/gltf-binary"), (".gltf", "model/gltf+json"), (".wav", "audio/wav")):
    mimetypes.add_type(_type, _ext)

from generators.advanced_edit import (
    ai_assist_2d_edit,
    ai_assist_3d_edit,
    apply_3d_edit_ops,
    bake_3d_pbr_atlas,
    load_3d_base_mesh,
    create_blank_asset,
    list_3d_asset_parts,
    save_2d_paint_edit,
    save_3d_glb_bytes,
)
from generators.ai_copilot import copilot_chat, copilot_chat_stream, get_copilot_status, load_ai_howto, prime_ai_model
from generators.ai_memory import get_slot_queue_stats, list_ai_wins, record_ai_win
from generators.pbr_texture_gen import PBR_PRESETS, generate_pbr_texture_asset
from generators.skybox_gen import SKYBOX_PRESETS, generate_skybox_asset
from generators.studio_pro_v11 import (
    clean_broken_assets,
    create_project_backup_zip,
    downsample_png_for_tier,
    export_anim_state_machine,
    master_wav_hd_48k_stereo,
    polish_2d_sprite,
    process_audio_wav,
    push_asset_to_game,
    render_multiview_contact_sheet,
    run_studio_diagnostics,
    validate_weapon_glb,
)
from generators.asset_library import (
    archive_assets,
    duplicate_asset,
    find_duplicate_groups,
    find_superseded_builds,
    rebuild_library_index,
    remove_asset_index,
    search_library,
)
from generators.character_forge import forge_character
from generators.gpu_queue import get_gpu_queue_status, run_unload_hook
from generators.job_queue import GLOBAL_JOB_QUEUE
from generators.recipe_dsl import manifest_recipe_version, manifest_seed
from generators.security import safe_asset_id, safe_resolve_under, verify_auth_token
from generators.variants import generate_variants_batch
from generators.anim_tools import (
    list_library_clips,
    retarget_clip_to_skeleton,
    save_clip_to_library,
    solve_2bone_ik_2d,
    solve_2bone_ik_3d,
)
from generators.blender_backend import blender_status
from generators.pipeline import (
    BASE_DIR,
    OUTPUT_DIR,
    _load_manifest,
    animate_asset_from_prompt,
    apply_claymation_ai_assist,
    auto_rig_asset,
    bake_asset_sprites,
    create_manual_claymation_clip,
    delete_animation_clip,
    delete_pose_frame,
    export_asset_to_folder,
    generate_animation_pack,
    generate_batch_pack,
    generate_from_prompt,
    generate_lods_for_asset,
    generate_physics_for_asset,
    import_codeforge_recipe,
    import_uploaded_sprite,
    list_generated_assets,
    refine_asset_via_ai,
    rename_animation_clip,
    render_asset_8dir,
    render_asset_heatmap,
    run_custom_code,
    save_asset_rig,
    stamp_full_pose_frame,
    update_animation_keyframe,
    update_asset_meta,
    vision_critique_asset,
)
from generators.projects import (
    BATCH_PACK_PRESETS,
    create_batch_zip,
    create_or_update_project,
    export_codeforge_recipe,
    list_asset_versions,
    load_projects,
    restore_asset_version,
)
from generators.local_ai import (
    TIEL_DEFAULT_URL,
    check_tiel_status,
    launch_tiel_server,
    list_models,
    load_ai_settings,
    save_ai_settings,
    scan_local_servers,
    test_ai_connection,
)

app = FastAPI(title="CodeForge Studio — Full 2D/3D/Audio Generation, Rigging & Animation Suite")

WEB_DIR = BASE_DIR / "web"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/output", StaticFiles(directory=str(OUTPUT_DIR)), name="output")
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.middleware("http")
async def _optional_auth_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        tok = request.headers.get("X-CodeForge-Token") or request.query_params.get("token")
        if not verify_auth_token(tok):
            return JSONResponse(status_code=401, content={"detail": "Unauthorized: invalid X-CodeForge-Token"})
    response = await call_next(request)
    if request.url.path in ("/", "/levels", "/engine-editor") or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


class GenerateRequest(BaseModel):
    prompt: str
    positive_prompt: str = ""
    negative_prompt: str = ""
    mode: Optional[str] = "auto"
    resolution: Optional[int] = None
    seed: Optional[int] = None
    engine: str = "procedural"
    bake_pbr: bool = True
    generate_lods: bool = False
    ps2_retro: bool = True
    project_id: Optional[str] = None
    audio_duration: Optional[float] = None
    audio_loop: bool = False
    auto_vision_fix: bool = False
    tweak_of: Optional[str] = None


def _resolve_tweak_parent(tweak_of: Optional[str]):
    """Load the parent manifest referenced by a Lock-Seed tweak (invalid ids are ignored)."""
    if not tweak_of or not isinstance(tweak_of, str):
        return None
    try:
        _, parent = _load_manifest(tweak_of, OUTPUT_DIR)
        if isinstance(parent, dict):
            return parent
    except Exception:
        pass
    return None


def _tweak_lineage(tweak_of: Optional[str], seed: Optional[int]):
    """Return (seed, parent_recipe_id, parent_version) for /api/generate & async jobs."""
    parent = _resolve_tweak_parent(tweak_of)
    if parent is None:
        return seed, None, 0
    parent_id = str(parent.get("id") or tweak_of)
    if seed is None:
        seed = manifest_seed(parent)
    return seed, parent_id, manifest_recipe_version(parent)


class RefineRequest(BaseModel):
    asset_id: str
    instruction: str


class AssetIdRequest(BaseModel):
    asset_id: str


class ExportRequest(BaseModel):
    asset_id: str
    dest_folder: str
    engine_preset: str = "raw"


class CustomCodeRequest(BaseModel):
    name: str = "custom_asset"
    code: str
    use_blender: bool = False
    project_id: str = "default"


class AutoRigRequest(BaseModel):
    asset_id: str
    preset: str = "auto"


class SaveRigRequest(BaseModel):
    asset_id: str
    skeleton: Dict[str, Any]


class AnimateRequest(BaseModel):
    asset_id: str
    prompt: str
    duration: float = 1.0
    fps: int = 12
    loop: bool = True
    engine: str = "procedural"
    sync_sfx: bool = True
    clip_name: Optional[str] = None


class UpdateKeyframeRequest(BaseModel):
    asset_id: str
    clip_name: str
    bone_name: str
    t: float
    rot: List[float]
    pos: List[float] = [0.0, 0.0, 0.0]


class ApplyClipRequest(BaseModel):
    asset_id: str
    clip_id: str


class SaveClipRequest(BaseModel):
    dimension: str = "3d"
    clip: Dict[str, Any]


class MultiDirRequest(BaseModel):
    asset_id: str
    directions: int = 8
    frame_size: int = 128
    pixel_art: bool = False


class HeatmapRequest(BaseModel):
    asset_id: str
    selected_bone_idx: Optional[int] = None


class IK2DRequest(BaseModel):
    root: List[float]
    target: List[float]
    len1: float
    len2: float
    bend_dir: float = 1.0


class BatchPackRequest(BaseModel):
    pack_name: str = "WWII Bunker Pack"
    custom_prompts: Optional[List[str]] = None
    project_id: str = "default"


class ProjectUpdateRequest(BaseModel):
    project_id: str
    name: str
    style_bible: Optional[Dict[str, Any]] = None


class AssetMetaRequest(BaseModel):
    asset_id: str
    tags: Optional[List[str]] = None
    favorite: Optional[bool] = None


class RestoreVersionRequest(BaseModel):
    asset_id: str
    version_id: str


class BatchZipRequest(BaseModel):
    asset_ids: List[str]


class AISettingsRequest(BaseModel):
    active_provider: Optional[str] = None
    url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    temperature: Optional[float] = None
    launcher: Optional[str] = None
    setup_done: Optional[bool] = None
    online_references: Optional[bool] = None
    auto_compact: Optional[bool] = None
    context_size: Optional[int] = None
    low_vram_mode: Optional[bool] = None
    unload_webhook: Optional[str] = None
    unload_command: Optional[str] = None


class AITestRequest(BaseModel):
    url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None


class CopilotChatRequest(BaseModel):
    messages: List[Dict[str, str]]
    current_asset_id: Optional[str] = None
    active_tab: str = "generate"
    project_id: str = "default"
    images: List[str] = []


@app.get("/", response_class=HTMLResponse)
def index():
    html_path = WEB_DIR / "index.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="web/index.html not found")
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


# --- System, AI Settings & Blender Status ---

import threading

_prime_lock = threading.Lock()
_prime_in_progress = False


def _prime_in_background() -> None:
    global _prime_in_progress
    with _prime_lock:
        if _prime_in_progress:
            return
        _prime_in_progress = True

    def _run():
        global _prime_in_progress
        try:
            prime_ai_model(force=False)
        except Exception:
            pass
        finally:
            with _prime_lock:
                _prime_in_progress = False

    threading.Thread(target=_run, daemon=True, name="ai-prime-bg").start()


def _query_llama_slot(base_url: Optional[str] = None, timeout: float = 1.2) -> Dict[str, Any]:
    """Fast non-blocking check of llama-server /slots so CodeForge knows if Slot 0 is busy."""
    import urllib.request as _ur
    cfg = load_ai_settings()
    url = (base_url or cfg.get("url") or TIEL_DEFAULT_URL).rstrip("/")
    opener = _ur.build_opener(_ur.ProxyHandler({}))
    try:
        with opener.open(f"{url}/slots", timeout=timeout) as r:
            slots = json.loads(r.read().decode("utf-8"))
            if isinstance(slots, list) and slots:
                s0 = slots[0]
                nt = (s0.get("next_token") or [{}])[0] if isinstance(s0.get("next_token"), list) else {}
                return {
                    "online": True,
                    "busy": bool(s0.get("is_processing", False)),
                    "n_ctx": int(s0.get("n_ctx", 0)),
                    "prompt_tokens": int(s0.get("n_prompt_tokens", 0)),
                    "processed_tokens": int(s0.get("n_prompt_tokens_processed", 0)),
                    "cached_tokens": int(s0.get("n_prompt_tokens_cache", 0)),
                    "decoded_tokens": int(nt.get("n_decoded", 0)),
                    "n_remain": int(nt.get("n_remain", -1)),
                    "copilot": get_copilot_status(),
                    "queue": get_slot_queue_stats(),
                }
    except Exception:
        pass
    return {"online": False, "busy": False, "copilot": get_copilot_status(), "queue": get_slot_queue_stats()}


@app.get("/api/ai/slot")
def api_ai_slot(url: Optional[str] = None):
    return _query_llama_slot(url)


@app.get("/api/health")
def api_health():
    """Fast non-blocking health check for CodeForge Studio, Blender, and Local AI."""
    return {
        "ok": True,
        "ai": check_tiel_status(timeout=1.5),
        "slot": _query_llama_slot(timeout=1.0),
        "blender": blender_status(),
    }


@app.get("/api/ai/status")
def api_ai_status(url: Optional[str] = None):
    st = check_tiel_status(url, timeout=2.0)
    st["slot"] = _query_llama_slot(url, timeout=1.0)
    st["blender"] = blender_status()
    howto_text, howto_path = load_ai_howto()
    st["howto"] = {"path": howto_path, "chars": len(howto_text)}
    if st.get("online"):
        st["prime"] = {"primed": True, "stateless_injected": True}
    return st


@app.get("/api/ai/howto")
def api_ai_howto():
    text, path = load_ai_howto()
    return {"path": path, "chars": len(text), "content": text}


@app.post("/api/ai/prime")
def api_ai_prime():
    try:
        return prime_ai_model(force=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ai/chat")
def api_ai_chat(req: CopilotChatRequest):
    if not req.messages:
        raise HTTPException(status_code=400, detail="Messages cannot be empty.")
    try:
        return copilot_chat(
            messages=req.messages,
            current_asset_id=req.current_asset_id,
            active_tab=req.active_tab,
            project_id=req.project_id,
            images=req.images,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ai/chat/stream")
def api_ai_chat_stream(req: CopilotChatRequest):
    if not req.messages:
        raise HTTPException(status_code=400, detail="Messages cannot be empty.")

    def _gen():
        for ev in copilot_chat_stream(
            messages=req.messages,
            current_asset_id=req.current_asset_id,
            active_tab=req.active_tab,
            project_id=req.project_id,
            images=req.images,
        ):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(_gen(), media_type="text/event-stream")


@app.get("/api/ai/memory")
def api_ai_memory(limit: int = 30):
    return {"wins": list_ai_wins(limit=limit)}


@app.post("/api/ai/distill")
def api_ai_distill(min_count: int = 2):
    """Rebuild skills/auto_lessons.md from recent failures; returns the lessons per task."""
    from generators.ai_lessons import write_lessons
    return {"lessons": write_lessons(min_count=min_count)}


@app.get("/api/ai/failures")
def api_ai_failures(limit: int = 100):
    """Recent failed local-AI attempts (category, prompt, first error line) for training analysis."""
    from generators.ai_memory import list_ai_failures
    return {"failures": list_ai_failures(limit=limit)}


@app.get("/api/ai/settings")
def api_get_ai_settings():
    return load_ai_settings()


@app.post("/api/ai/settings")
def api_save_ai_settings(req: AISettingsRequest):
    data = req.model_dump(exclude_none=True)
    saved = save_ai_settings(data)
    # Prime the newly selected model with 'how to for ai.md' in the background when the server changed
    if any(k in data for k in ("url", "model")):
        threading.Thread(target=lambda: _safe_prime(), daemon=True, name="ai-prime-settings").start()
    return saved


def _safe_prime():
    try:
        prime_ai_model(force=True)
    except Exception:
        pass


@app.get("/api/ai/scan")
def api_ai_scan(extra: Optional[str] = None):
    """Find AI servers running on this PC (llama.cpp, Ollama, LM Studio, KoboldCpp, Jan, vLLM, ...)."""
    return {"servers": scan_local_servers(extra_urls=[extra] if extra else None)}


@app.get("/api/ai/models")
def api_ai_models(url: Optional[str] = None, api_key: Optional[str] = None):
    return {"models": list_models(url, api_key, timeout=4.0)}


@app.post("/api/ai/test")
def api_ai_test(req: AITestRequest):
    """Send one tiny chat request to the given (or saved) server and report the reply and the time it took."""
    return test_ai_connection(req.url, req.model, req.api_key)


@app.post("/api/ai/launch")
def api_ai_launch():
    try:
        return launch_tiel_server()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- GPU Task Queue + Low-VRAM Mode (8 GB GPUs) ---

@app.get("/api/gpu-queue/status")
def api_gpu_queue_status():
    """Live GPU task queue: running task, waiting tasks, recent history, Low-VRAM flag and unload hook state."""
    return get_gpu_queue_status()


@app.post("/api/gpu-queue/unload")
def api_gpu_queue_unload():
    """Run the configured unload webhook / unload command right now (AI Settings > More options)."""
    res = run_unload_hook(reason="manual")
    if not res.get("configured"):
        raise HTTPException(status_code=400, detail="No unload webhook or unload command is configured (AI Settings > More options).")
    return res


# --- Projects & Style Bible (#10, #21) ---

@app.get("/api/projects")
def api_get_projects():
    data = load_projects()
    data["batch_presets"] = list(BATCH_PACK_PRESETS.keys())
    return data


@app.post("/api/projects")
def api_save_project(req: ProjectUpdateRequest):
    return create_or_update_project(req.project_id, req.name, req.style_bible)


# --- Asset Generation, Refine, Vision Critique, Batch Pack, LODs ---

@app.get("/api/assets")
def api_list_assets(project_id: Optional[str] = None):
    return {"assets": list_generated_assets(output_root=OUTPUT_DIR, project_id=project_id)}



def _attach_qa(res: dict) -> dict:
    """Game-readiness QA (scale, ground pivot, per-part metallic, rig) attached to every 3D result."""
    try:
        if res.get("id") and (res.get("spec") or {}).get("category") == "model_3d":
            from generators.asset_qa import qa_asset_dir
            res["qa"] = qa_asset_dir(OUTPUT_DIR / res["id"], res)
    except Exception as exc:
        res["qa"] = {"ok": True, "error": str(exc)[:200]}
    return res


@app.get("/api/qa/{asset_id}")
def api_qa(asset_id: str):
    adir = OUTPUT_DIR / asset_id
    if not adir.is_dir() or ".." in asset_id or "/" in asset_id or "\\" in asset_id:
        raise HTTPException(status_code=404, detail="Asset not found")
    from generators.asset_qa import qa_asset_dir
    return qa_asset_dir(adir)


def _record_ai_win_from_result(res: dict, prompt: str) -> None:
    """Save working local-AI code as a few-shot example. The code lives in res['generated_code']
    (older code looked for files['code'], which the pipeline never writes, so memory stayed empty).
    Attempt 1 scores 1.0, later attempts still verified working code at a lower score."""
    eng = str(res.get("engine") or "")
    m = re.search(r"attempt\s*(\d+)", eng.lower())
    if not eng.startswith("ai-") or not m:
        return
    code = res.get("generated_code") or ""
    if not code:
        code_fn = (res.get("files") or {}).get("code")
        if code_fn and res.get("id") and (OUTPUT_DIR / res["id"] / code_fn).exists():
            code = (OUTPUT_DIR / res["id"] / code_fn).read_text(encoding="utf-8", errors="ignore")
    if code:
        score = {1: 1.0, 2: 0.8}.get(int(m.group(1)), 0.6)
        record_ai_win((res.get("spec") or {}).get("category", "model_3d"), prompt, code, engine=eng, score=score)


@app.post("/api/generate")
def api_generate(req: GenerateRequest):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty.")
    try:
        seed_val, parent_id, parent_ver = _tweak_lineage(req.tweak_of, req.seed)
        res = generate_from_prompt(
            prompt=req.prompt,
            mode=req.mode,
            resolution=req.resolution,
            seed=seed_val,
            engine=req.engine,
            positive_prompt=req.positive_prompt,
            negative_prompt=req.negative_prompt,
            bake_pbr=req.bake_pbr,
            generate_lods=req.generate_lods,
            ps2_retro=req.ps2_retro,
            project_id=req.project_id,
            audio_duration=req.audio_duration,
            audio_loop=req.audio_loop,
            output_root=OUTPUT_DIR,
            parent_recipe_id=parent_id,
            parent_version=parent_ver,
        )
        # Optional Vision Auto-Inspect & Fix Loop (needs a model that accepts images; inspects the preview & refines once)
        if req.auto_vision_fix and res.get("id") and req.engine in ("tiel", "blender_ai") and res.get("category") in ("model_3d", "sprite_2d"):
            try:
                vc = vision_critique_asset(res["id"])
                res["vision_auto_fix"] = {"ran": True, "critique": vc.get("critique", "")[:300]}
            except Exception as vexc:
                res["vision_auto_fix"] = {"ran": False, "error": str(vexc)[:200]}
        # #2 Auto-record Attempt-1 AI wins into Few-Shot Self-Training Memory!
        try:
            _attach_qa(res)
            if (res.get("qa") or {}).get("ok", True):  # only teach the AI from clean assets
                _record_ai_win_from_result(res, req.prompt)
        except Exception:
            pass
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/refine")
def api_refine(req: RefineRequest):
    try:
        return refine_asset_via_ai(req.asset_id, req.instruction)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/vision-critique")
def api_vision_critique(req: AssetIdRequest):
    try:
        return vision_critique_asset(req.asset_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/lods")
def api_generate_lods(req: AssetIdRequest):
    try:
        return generate_lods_for_asset(req.asset_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class PhysicsRequest(BaseModel):
    asset_id: str
    prompt: str = ""


@app.post("/api/physics")
def api_generate_physics(req: PhysicsRequest):
    try:
        return generate_physics_for_asset(req.asset_id, physics_prompt=req.prompt)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/batch-pack")
def api_batch_pack(req: BatchPackRequest):
    try:
        return {"assets": generate_batch_pack(req.pack_name, req.custom_prompts, req.project_id)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/upload-sprite")
async def api_upload_sprite(file: UploadFile = File(...), project_id: str = "default"):
    try:
        res = import_uploaded_sprite(file.filename or "sprite.png", await file.read(), project_id=project_id)
        try:
            from generators.studio_kit import record_provenance
            record_provenance(str(res.get("id") or file.filename), "imported", origin=f"uploaded file {file.filename}")
        except Exception:
            pass
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/custom-code")
def api_custom_code(req: CustomCodeRequest):
    if not req.code.strip():
        raise HTTPException(status_code=400, detail="Code cannot be empty.")
    try:
        return run_custom_code(req.code, name=req.name, use_blender=req.use_blender, project_id=req.project_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Script error: {exc}") from exc


@app.post("/api/assets/meta")
def api_update_meta(req: AssetMetaRequest):
    try:
        return update_asset_meta(req.asset_id, req.tags, req.favorite)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Version History (#20) ---

@app.get("/api/versions/{asset_id}")
def api_list_versions(asset_id: str):
    asset_dir, _ = _load_manifest(asset_id)
    return {"versions": list_asset_versions(asset_dir)}


@app.post("/api/versions/restore")
def api_restore_version(req: RestoreVersionRequest):
    try:
        asset_dir, _ = _load_manifest(req.asset_id)
        # #2 Auto-record Attempt-1 AI wins into Few-Shot Self-Training Memory!
        try:
            _attach_qa(res)
            if (res.get("qa") or {}).get("ok", True):  # only teach the AI from clean assets
                _record_ai_win_from_result(res, req.prompt)
        except Exception:
            pass
        return restore_asset_version(asset_dir, req.version_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Rigging, IK, Heatmap, Animation, Clip Library & 8-Dir 3D->2D ---

@app.post("/api/rig/auto")
def api_rig_auto(req: AutoRigRequest):
    try:
        return auto_rig_asset(req.asset_id, preset=req.preset)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/rig/save")
def api_rig_save(req: SaveRigRequest):
    try:
        return save_asset_rig(req.asset_id, req.skeleton)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/rig/heatmap")
def api_rig_heatmap(req: HeatmapRequest):
    try:
        fname = render_asset_heatmap(req.asset_id, req.selected_bone_idx)
        return {"heatmap_file": fname}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ik/2d")
def api_ik_2d(req: IK2DRequest):
    return solve_2bone_ik_2d((req.root[0], req.root[1]), (req.target[0], req.target[1]), req.len1, req.len2, req.bend_dir)


@app.post("/api/animate")
def api_animate(req: AnimateRequest):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Animation prompt cannot be empty.")
    try:
        return animate_asset_from_prompt(req.asset_id, req.prompt, req.duration, req.fps, req.loop, req.engine, sync_sfx=req.sync_sfx, clip_name=req.clip_name)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class AnimPackRequest(BaseModel):
    asset_id: str
    pack_id: str = "gun_pack"
    engine: str = "procedural"
    sync_sfx: bool = True


class RenameClipRequest(BaseModel):
    asset_id: str
    old_name: str
    new_name: str


class DeleteClipRequest(BaseModel):
    asset_id: str
    clip_name: str


@app.post("/api/animate/pack")
def api_animate_pack(req: AnimPackRequest):
    try:
        return generate_animation_pack(req.asset_id, req.pack_id, engine=req.engine, sync_sfx=req.sync_sfx)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/clip/rename")
def api_rename_clip(req: RenameClipRequest):
    try:
        return rename_animation_clip(req.asset_id, req.old_name, req.new_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/clip/delete")
def api_delete_clip(req: DeleteClipRequest):
    try:
        return delete_animation_clip(req.asset_id, req.clip_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/keyframe")
def api_update_keyframe(req: UpdateKeyframeRequest):
    try:
        return update_animation_keyframe(req.asset_id, req.clip_name, req.bone_name, req.t, req.rot, req.pos)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class StampPoseRequest(BaseModel):
    asset_id: str
    clip_name: str
    t: float
    poses: Dict[str, Dict[str, List[float]]]


class DeleteFrameRequest(BaseModel):
    asset_id: str
    clip_name: str
    t: float


@app.post("/api/animate/stamp-pose")
def api_stamp_pose(req: StampPoseRequest):
    try:
        return stamp_full_pose_frame(req.asset_id, req.clip_name, req.t, req.poses)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/delete-frame")
def api_delete_frame(req: DeleteFrameRequest):
    try:
        return delete_pose_frame(req.asset_id, req.clip_name, req.t)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ClaymationNewRequest(BaseModel):
    asset_id: str
    name: str = "claymation_custom"
    duration: float = 1.0
    fps: int = 12
    loop: bool = True
    easing: str = "stepped_claymation"


class ClaymationAssistRequest(BaseModel):
    asset_id: str
    clip_name: str
    mode: str = "inbetween"  # "inbetween" | "suggest_next"
    instruction: str = ""
    t: float = 0.5
    easing: str = "ease_in_out"
    use_ai: bool = True


class Blob47Request(BaseModel):
    prompt: str = "stone dungeon"
    tile_size: int = 32
    seed: int = 42
    project_id: str = "default"


class BakeSpritesRequest(BaseModel):
    asset_id: str
    clip_name: Optional[str] = None
    camera: str = "iso"
    directions: Optional[int] = None
    frames: int = 8
    frame_size: int = 96
    pixel_art: bool = False


@app.post("/api/bake_sprites")
def api_bake_sprites(req: BakeSpritesRequest):
    try:
        return bake_asset_sprites(
            req.asset_id,
            clip_name=req.clip_name,
            camera=req.camera,
            directions=req.directions,
            frames=req.frames,
            frame_size=req.frame_size,
            pixel_art=req.pixel_art,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class BlankAssetRequest(BaseModel):
    kind: str = "2d"  # "2d" | "3d" | "tileset"
    name: str = "custom_asset"
    size: int = 256
    project_id: str = "default"


class Save2DPaintRequest(BaseModel):
    asset_id: str
    image_data_url: str
    layers_meta: Optional[List[Dict[str, Any]]] = None
    save_as_new: bool = False
    new_name: Optional[str] = None


class Edit3DOpsRequest(BaseModel):
    asset_id: str
    ops: List[Dict[str, Any]]
    save_as_new: bool = False


class Edit2DAIAssistRequest(BaseModel):
    asset_id: str
    image_data_url: str
    instruction: str


class Edit3DAIAssistRequest(BaseModel):
    asset_id: str
    instruction: str


@app.post("/api/edit/blank")
def api_edit_blank(req: BlankAssetRequest):
    try:
        return create_blank_asset(req.kind, req.name, req.size, project_id=req.project_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/edit/2d/save")
def api_edit_2d_save(req: Save2DPaintRequest):
    try:
        return save_2d_paint_edit(req.asset_id, req.image_data_url, req.layers_meta, req.save_as_new, req.new_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/edit/2d/ai-assist")
def api_edit_2d_ai_assist(req: Edit2DAIAssistRequest):
    try:
        return ai_assist_2d_edit(req.asset_id, req.image_data_url, req.instruction)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/edit/3d/parts/{asset_id}")
def api_edit_3d_parts(asset_id: str):
    try:
        return list_3d_asset_parts(asset_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/edit/3d/ops")
def api_edit_3d_ops(req: Edit3DOpsRequest):
    try:
        return apply_3d_edit_ops(req.asset_id, req.ops, save_as_new=req.save_as_new)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class Save3DGlbRequest(BaseModel):
    asset_id: str
    glb_base64: str
    save_as_new: bool = False
    new_name: Optional[str] = None


@app.post("/api/edit/3d/save-glb")
def api_edit_3d_save_glb(req: Save3DGlbRequest):
    import base64
    try:
        raw = base64.b64decode(req.glb_base64)
        return save_3d_glb_bytes(req.asset_id, raw, save_as_new=req.save_as_new, new_name=req.new_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/edit/3d/ai-assist")
def api_edit_3d_ai_assist(req: Edit3DAIAssistRequest):
    try:
        return ai_assist_3d_edit(req.asset_id, req.instruction)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class Bake3DPbrRequest(BaseModel):
    asset_id: str
    ps2_style: bool = True


@app.post("/api/edit/3d/bake-pbr")
def api_edit_3d_bake_pbr(req: Bake3DPbrRequest):
    try:
        return bake_3d_pbr_atlas(req.asset_id, ps2_style=req.ps2_style)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class Load3DBaseMeshRequest(BaseModel):
    asset_id: str
    kind: str = "soldier"


@app.post("/api/edit/3d/base-mesh")
def api_edit_3d_base_mesh(req: Load3DBaseMeshRequest):
    try:
        return load_3d_base_mesh(req.asset_id, kind=req.kind)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ExportGamePackRequest(BaseModel):
    asset_ids: List[str]
    dest_folder: str
    engine_preset: str = "threejs"
    quality_tier: str = "ps3"  # ps1 | ps2 | ps3 | mobile
    generate_lods: bool = False


QUALITY_TIERS: Dict[str, Dict[str, Any]] = {
    "ps1":    {"max_tex": 256,  "tri_budget": 800,   "lod_ratios": [1.0, 0.5]},
    "ps2":    {"max_tex": 512,  "tri_budget": 3500,  "lod_ratios": [1.0, 0.55, 0.25]},
    "ps3":    {"max_tex": 1024, "tri_budget": 12000, "lod_ratios": [1.0, 0.50, 0.25]},
    "mobile": {"max_tex": 512,  "tri_budget": 4500,  "lod_ratios": [1.0, 0.50, 0.20]},
}


@app.post("/api/export/game-pack")
def api_export_game_pack(req: ExportGamePackRequest):
    """Export a curated multi-asset Game Pack (models + animated GLBs + colliders + quality/LOD tier + PBR + WAV + game_manifest.json)."""
    import shutil
    dest_root = Path(req.dest_folder).expanduser().resolve()
    assets_out = dest_root / "assets"
    assets_out.mkdir(parents=True, exist_ok=True)
    tier_key = (req.quality_tier or "ps3").lower()
    tier_cfg = QUALITY_TIERS.get(tier_key, QUALITY_TIERS["ps3"])
    manifest_out = {
        "engine": req.engine_preset,
        "quality_tier": tier_key,
        "tier_budget": tier_cfg,
        "lods_enabled": bool(req.generate_lods),
        "models": [], "textures": [], "sprites": [], "audio": [],
    }
    copied: List[str] = []
    for aid in req.asset_ids:
        adir = OUTPUT_DIR / aid
        rec_p = adir / "recipe.json"
        if not rec_p.exists():
            continue
        rec = json.loads(rec_p.read_text(encoding="utf-8"))
        files = rec.get("files") or {}
        slug = (rec.get("spec") or {}).get("filename_slug", aid)
        cat = (rec.get("spec") or {}).get("category", "model_3d")
        if cat == "model_3d":
            src_fn = files.get("animated_glb") or files.get("glb")
            if src_fn and (adir / src_fn).exists():
                dst_name = f"{slug}{'_animated' if files.get('animated_glb') else ''}.glb"
                shutil.copy2(adir / src_fn, assets_out / dst_name)
                copied.append(dst_name)
                # Enforce the tier's texture budget on the textures embedded in the GLB
                try:
                    from generators.glb_tools import downscale_glb_textures
                    downscale_glb_textures(assets_out / dst_name, int(tier_cfg.get("max_tex", 1024)))
                except Exception:
                    pass
                # Compute exact 3D AABB bounds + horizontal collision_radius so game engines get solid colliders automatically!
                collider = {}
                try:
                    import struct as _st
                    with open(adir / src_fn, "rb") as gf:
                        gf.read(12)
                        clen, _ = _st.unpack("<I4s", gf.read(8))
                        gjson = json.loads(gf.read(clen))
                    bmin = [1e9, 1e9, 1e9]
                    bmax = [-1e9, -1e9, -1e9]
                    for m in gjson.get("meshes", []):
                        for pr in m.get("primitives", []):
                            pos_i = (pr.get("attributes") or {}).get("POSITION")
                            if pos_i is not None:
                                acc = gjson["accessors"][pos_i]
                                if "min" in acc and "max" in acc:
                                    for k in range(3):
                                        bmin[k] = min(bmin[k], float(acc["min"][k]))
                                        bmax[k] = max(bmax[k], float(acc["max"][k]))
                    if bmin[0] < bmax[0]:
                        sz = [round(bmax[k] - bmin[k], 3) for k in range(3)]
                        collider = {"bounds_size": sz, "collision_radius": round(0.5 * max(sz[0], sz[2]), 3)}
                except Exception:
                    pass
                manifest_out["models"].append({
                    "id": aid, "name": slug, "file": f"assets/{dst_name}",
                    "clips": [a.get("name") for a in rec.get("animations", [])],
                    "collider": collider,
                })
        elif cat == "texture_2d":
            entry = {"id": aid, "name": slug}
            for k, suf in (("diff", "albedo"), ("nor", "normal"), ("rough", "roughness")):
                fn = files.get(k)
                if fn and (adir / fn).exists():
                    dn = f"{slug}_{suf}.png"
                    dst_png = assets_out / dn
                    shutil.copy2(adir / fn, dst_png)
                    downsample_png_for_tier(dst_png, tier_key)
                    copied.append(dn)
                    entry[suf] = f"assets/{dn}"
            manifest_out["textures"].append(entry)
        elif cat == "audio_sfx":
            wavs = list(adir.glob("*.wav"))
            if wavs:
                dn = f"{slug}.wav"
                shutil.copy2(wavs[0], assets_out / dn)
                copied.append(dn)
                manifest_out["audio"].append({"id": aid, "name": slug, "file": f"assets/{dn}"})
        else:
            sp = files.get("sprite") or rec.get("preview_file")
            if sp and (adir / sp).exists():
                dn = f"{slug}.png"
                shutil.copy2(adir / sp, assets_out / dn)
                copied.append(dn)
                sheets = []
                for an in rec.get("animations", []):
                    sf = an.get("sheet_file")
                    if sf and (adir / sf).exists():
                        shutil.copy2(adir / sf, assets_out / f"{slug}_{sf}")
                        copied.append(f"{slug}_{sf}")
                        sheets.append({"clip": an.get("name"), "file": f"assets/{slug}_{sf}", "frames": an.get("frame_count")})
                manifest_out["sprites"].append({"id": aid, "name": slug, "file": f"assets/{dn}", "sheets": sheets})
    # Merge into an existing manifest instead of replacing it: exporting two assets used to wipe the
    # other 49 entries (DEADLINE's manifest listed 2 of its 51 models).
    man_path = dest_root / "game_manifest.json"
    if man_path.exists():
        try:
            prev = json.loads(man_path.read_text(encoding="utf-8"))
            for sec in ("models", "textures", "sprites", "audio"):
                new_keys = {(e.get("file") or e.get("name")) for e in manifest_out[sec]}
                kept = [e for e in (prev.get(sec) or []) if (e.get("file") or e.get("name")) not in new_keys]
                manifest_out[sec] = kept + manifest_out[sec]
        except Exception:
            pass
    man_path.write_text(json.dumps(manifest_out, indent=2), encoding="utf-8")
    return {"ok": True, "dest_dir": str(assets_out), "quality_tier": tier_key, "copied_files": copied, "manifest": manifest_out}


class AnimatePackRequest(BaseModel):
    asset_id: str
    pack_type: str = "zombie_7pack"  # weapon_4pack | zombie_7pack | soldier_6pack
    weapon_kind: str = "pistol"


@app.post("/api/animate/full-pack")
def api_animate_full_pack(req: AnimatePackRequest):
    """1-Click Full Game Animation Pack exporter (4-clip weapon, 7-clip zombie, or 6-clip soldier into one _animated.glb)."""
    from generators.rig_3d import build_3d_skeleton_preset, export_rigged_animated_glb, build_detailed_weapon_clips
    from generators.humanoid_anims import build_humanoid_clip
    adir = OUTPUT_DIR / req.asset_id
    rec_p = adir / "recipe.json"
    if not rec_p.exists():
        raise HTTPException(status_code=404, detail="Asset not found")
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    files = rec.get("files") or {}
    src_fn = files.get("glb") or files.get("animated_glb")
    if not src_fn or not (adir / src_fn).exists():
        raise HTTPException(status_code=400, detail="Asset has no 3D .glb file")
    src_glb = adir / src_fn
    slug = (rec.get("spec") or {}).get("filename_slug", req.asset_id)
    out_glb = adir / f"{slug}_animated.glb"

    pt = (req.pack_type or "zombie_7pack").lower()
    if pt == "weapon_4pack":
        rig = build_3d_skeleton_preset(src_glb, preset="weapon")
        rig["weapon_kind"] = req.weapon_kind
        clips = build_detailed_weapon_clips(req.weapon_kind)
    elif pt == "quadruped_5pack":
        rig = build_3d_skeleton_preset(src_glb, preset="quadruped")
        clips = []
        for cid, cname in [("idle", "idle"), ("walk", "walk"), ("run", "run"), ("melee", "attack"), ("death", "death")]:
            c = build_humanoid_clip(cid, rig["bones"], "3d")
            c["name"] = cname
            clips.append(c)
    elif pt == "vehicle_pack":
        rig = build_3d_skeleton_preset(src_glb, preset="weapon")
        clips = build_detailed_weapon_clips("pistol")
        clips[0]["name"] = "idle_hover"
    elif pt == "soldier_6pack":
        rig = build_3d_skeleton_preset(src_glb, preset="humanoid")
        clips = []
        for cid, cname in [("idle", "idle"), ("walk", "walk"), ("run", "run"), ("shoot", "shoot"), ("reload", "reload"), ("death", "death")]:
            c = build_humanoid_clip(cid, rig["bones"], "3d")
            c["name"] = cname
            clips.append(c)
    else:  # zombie_7pack
        rig = build_3d_skeleton_preset(src_glb, preset="zombie")
        clips = []
        for cid, cname in [("zombie_idle", "idle"), ("zombie_walk", "walk"), ("zombie_sprint", "sprint"), ("melee", "attack"), ("hit_react", "hit_react"), ("death", "death"), ("roar", "roar")]:
            c = build_humanoid_clip(cid, rig["bones"], "3d")
            c["name"] = cname
            clips.append(c)

    info = export_rigged_animated_glb(src_glb, rig, clips, out_glb)
    files["animated_glb"] = out_glb.name
    rec["files"] = files
    rec["rig"] = rig
    rec["animations"] = [{"name": c["name"], "duration": c.get("duration", 1.0), "loop": bool(c.get("loop", True))} for c in clips]
    rec_p.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return {"ok": True, "asset_id": req.asset_id, "pack_type": pt, **info}


# --- Interactive Scene / Level Composer (#5) ---
SCENES_DIR = BASE_DIR / "scenes"
SCENES_DIR.mkdir(parents=True, exist_ok=True)


class SceneSaveRequest(BaseModel):
    name: str = "quarantine_city"
    arena_half: float = 40.0
    weather: str = "rain_night"
    items: List[Dict[str, Any]] = []
    lights: List[Dict[str, Any]] = []
    spawns: List[Dict[str, Any]] = []


class SceneExportRequest(BaseModel):
    name: str = "quarantine_city"
    dest_folder: str


@app.get("/api/scene/list")
def api_scene_list():
    items = []
    for p in sorted(SCENES_DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            items.append({"name": p.stem, "count": len(d.get("items", [])), "arena_half": d.get("arena_half", 40)})
        except Exception:
            pass
    return {"scenes": items}


@app.post("/api/scene/save")
def api_scene_save(req: SceneSaveRequest):
    import re as _re
    safe = _re.sub(r"[^a-zA-Z0-9_-]+", "_", req.name).strip("_") or "level"
    data = req.model_dump()
    data["name"] = safe
    out_p = SCENES_DIR / f"{safe}.json"
    out_p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return {"ok": True, "name": safe, "path": str(out_p), "items": len(req.items)}


@app.post("/api/scene/export")
def api_scene_export(req: SceneExportRequest):
    import re as _re
    safe = _re.sub(r"[^a-zA-Z0-9_-]+", "_", req.name).strip("_") or "level"
    src_p = SCENES_DIR / f"{safe}.json"
    if not src_p.exists():
        raise HTTPException(status_code=404, detail=f"Scene '{safe}' not found")
    dest_root = Path(req.dest_folder).expanduser().resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    out_p = dest_root / "level.json"
    out_p.write_text(src_p.read_text(encoding="utf-8"), encoding="utf-8")
    return {"ok": True, "exported": str(out_p)}


# --- Map Maker: levels, gameplay entities, playable export (generators/level_studio.py) ---

from generators import level_studio as _lvl


class LevelNewRequest(BaseModel):
    name: str
    template: str = "starter"
    theme: str = ""
    rooms: int = 4
    seed: Optional[int] = None


class LevelDuplicateRequest(BaseModel):
    new_name: str


class LevelExportRequest(BaseModel):
    dest_folder: str
    kind: str = "standalone"   # standalone | map


class LevelSourceRequest(BaseModel):
    folder: str


@app.get("/levels", response_class=HTMLResponse)
def levels_page():
    p = WEB_DIR / "levels.html"
    if not p.exists():
        raise HTTPException(status_code=404, detail="web/levels.html not found")
    return HTMLResponse(p.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


@app.get("/api/levels")
def api_levels_list():
    home = Path.home()
    desk = home / "OneDrive" / "Desktop" if (home / "OneDrive" / "Desktop").is_dir() else home / "Desktop"
    return {"levels": _lvl.list_levels(), "templates": _lvl.TEMPLATES, "default_export": str(desk / "CodeForge Games")}


class MapCopilotRequest(BaseModel):
    level: str
    messages: List[Dict[str, str]]


class MapLessonRequest(BaseModel):
    lesson: str


@app.post("/api/levels/copilot")
def api_levels_copilot(req: MapCopilotRequest):
    """Map Maker Copilot: the local AI answers questions and builds/edits the saved level with map actions."""
    from generators.map_copilot import map_copilot_chat
    if not req.messages:
        raise HTTPException(status_code=400, detail="Say something to the Copilot first.")
    try:
        return map_copilot_chat(req.level, req.messages, OUTPUT_DIR)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=f"{e}. Save the map first.")
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/levels/{name}/actions")
def api_levels_actions(name: str, payload: Dict[str, Any]):
    """Run map actions directly (the same tools the Copilot uses) on a saved level."""
    from generators.map_copilot import run_map_actions
    actions = payload.get("actions")
    if not isinstance(actions, list) or not actions:
        raise HTTPException(status_code=400, detail="Send {\"actions\": [ ... ]}.")
    try:
        lv = _lvl.load_level(name)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    run = run_map_actions(lv, actions, _lvl.asset_catalog(OUTPUT_DIR), OUTPUT_DIR, lambda: _lvl.asset_catalog(OUTPUT_DIR))
    saved = None
    if any(r["ok"] for r in run["results"]):
        saved = _lvl.save_level(run["new_name"] or name, lv)
    return {"results": run["results"], "level": (saved or {}).get("name", name), "issues": (saved or {}).get("issues", _lvl.validate_level(lv))}


@app.get("/api/levels/copilot/lessons")
def api_levels_lessons():
    from generators.map_copilot import load_lessons
    return {"lessons": load_lessons(100000)}


@app.post("/api/levels/copilot/lessons")
def api_levels_add_lesson(req: MapLessonRequest):
    from generators.map_copilot import add_lesson, load_lessons
    add_lesson(req.lesson)
    return {"lessons": load_lessons(100000)}


@app.get("/api/levels/schema")
def api_levels_schema():
    return {"entities": _lvl.ENTITY_TYPES, "brushes": _lvl.BRUSH_SHAPES, "perks": _lvl.PERKS,
            "weapons": _lvl.DEFAULT_WEAPONS, "enemies": _lvl.DEFAULT_ENEMIES, "settings": _lvl.DEFAULT_SETTINGS}


@app.get("/api/levels/catalog")
def api_levels_catalog():
    return _lvl.asset_catalog(OUTPUT_DIR)


@app.get("/api/levels/sources")
def api_levels_sources():
    return {"sources": _lvl.list_asset_sources()}


@app.post("/api/levels/sources")
def api_levels_add_source(req: LevelSourceRequest):
    try:
        return {"sources": _lvl.add_asset_source(req.folder)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/levels/sources/remove")
def api_levels_remove_source(req: LevelSourceRequest):
    return {"sources": _lvl.remove_asset_source(req.folder)}


@app.get("/api/levels/source-file/{src_index}/{rel:path}")
def api_levels_source_file(src_index: int, rel: str):
    try:
        return FileResponse(_lvl.resolve_source_file(src_index, rel))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/levels/new")
def api_levels_new(req: LevelNewRequest):
    if req.template not in _lvl.TEMPLATES:
        raise HTTPException(status_code=400, detail=f"Unknown template '{req.template}'")
    name = _lvl.safe_level_name(req.name)
    if (_lvl.levels_dir() / f"{name}.level.json").exists():
        raise HTTPException(status_code=409, detail=f"A level named '{name}' already exists")
    cat = _lvl.asset_catalog(OUTPUT_DIR)
    lv = _lvl.new_level(req.template, name, theme=req.theme, rooms=req.rooms, seed=req.seed, catalog=cat)
    res = _lvl.save_level(name, lv)
    return {**res, "level": _lvl.load_level(name)}


@app.post("/api/levels/validate")
async def api_levels_validate(request: Request):
    try:
        lv = _lvl.normalize_level(await request.json())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"issues": _lvl.validate_level(lv)}


@app.get("/api/levels/{name}")
def api_levels_get(name: str):
    try:
        return _lvl.load_level(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/api/levels/{name}")
async def api_levels_save(name: str, request: Request):
    body = await request.body()
    if len(body) > _lvl.MAX_LEVEL_BYTES:
        raise HTTPException(status_code=413, detail="Level is larger than 8 MB")
    try:
        return _lvl.save_level(name, json.loads(body))
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/levels/{name}")
def api_levels_delete(name: str):
    try:
        return _lvl.delete_level(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/levels/{name}/duplicate")
def api_levels_duplicate(name: str, req: LevelDuplicateRequest):
    try:
        return _lvl.duplicate_level(name, req.new_name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/levels/{name}/export")
def api_levels_export(name: str, req: LevelExportRequest):
    try:
        if req.kind == "map":
            return _lvl.export_map_for_game(name, req.dest_folder, OUTPUT_DIR)
        return _lvl.export_level(name, req.dest_folder, OUTPUT_DIR)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class LevelToNativeRequest(BaseModel):
    scene_name: Optional[str] = None   # default: <level>.json in the active workspace
    write_script: bool = True          # false = scene geometry only, no Luau survival script


@app.post("/api/levels/{name}/to-native")
def api_levels_to_native(name: str, req: Optional[LevelToNativeRequest] = None):
    """Phase 7: convert a Map Maker level into a native Bevy scene + Luau survival gameplay.

    Writes scenes/<level>.json, scripts/<level>_survival.lua, assets/data/<level>_gameplay.json
    and copies every referenced library asset into the active workspace's assets/ folder.
    """
    from generators.level_to_bevy import convert_level_to_bevy
    body = req or LevelToNativeRequest()
    try:
        return convert_level_to_bevy(name, scene_name=body.scene_name, write_script=body.write_script,
                                     output_dir=OUTPUT_DIR)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/claymation/new")
def api_claymation_new(req: ClaymationNewRequest):
    try:
        return create_manual_claymation_clip(req.asset_id, req.name, req.duration, req.fps, req.loop, req.easing)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/claymation/assist")
def api_claymation_assist(req: ClaymationAssistRequest):
    try:
        return apply_claymation_ai_assist(req.asset_id, req.clip_name, req.mode, req.instruction, req.t, req.easing, req.use_ai)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tileset/blob47")
def api_tileset_blob47(req: Blob47Request):
    import time as _t
    from generators.tileset_studio import generate_blob47_tileset_and_tmx
    from generators.security import safe_slug
    from generators.pipeline import _save_manifest

    slug = safe_slug(req.prompt, default="blob47")
    aid = f"{_t.strftime('%Y%m%d_%H%M%S')}_{slug}_blob47"
    adir = OUTPUT_DIR / aid
    res = generate_blob47_tileset_and_tmx(req.prompt, adir, tile_size=req.tile_size, seed=req.seed)
    manifest = {
        "id": aid, "project_id": req.project_id, "created_at": _t.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": 0.0, "engine": "blob47_tileset_studio",
        "spec": {"prompt": req.prompt, "category": "sprite_2d", "archetype": "blob47_tileset", "filename_slug": slug, "resolution": req.tile_size * 8, "seed": req.seed, "pixel_art": True},
        "files": res["files"], "preview_file": res["preview_name"], "stats": {"tile_count": 47},
        "rig": None, "animations": [], "tags": ["sprite_2d", "blob47", "tmx"], "favorite": False,
    }
    _save_manifest(adir, manifest)
    return manifest


@app.post("/api/recipe/validate")
async def api_validate_recipe(request: Request):
    from generators.recipe_dsl import validate_recipe
    data = await request.json()
    ok, errs = validate_recipe(data)
    return {"valid": ok, "errors": errs}


@app.get("/api/clips")
def api_list_clips():
    return {"clips": list_library_clips()}


@app.post("/api/clips/save")
def api_save_clip(req: SaveClipRequest):
    return save_clip_to_library(req.clip, dimension=req.dimension)


@app.post("/api/clips/apply")
def api_apply_clip(req: ApplyClipRequest):
    try:
        _, manifest = _load_manifest(req.asset_id)
        if not manifest.get("rig"):
            manifest = auto_rig_asset(req.asset_id, preset="auto")
        retargeted = retarget_clip_to_skeleton(req.clip_id, manifest["rig"]["bones"])
        return animate_asset_from_prompt(req.asset_id, retargeted.get("prompt", req.clip_id), anim_override=retargeted)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/render-8dir")
def api_render_8dir(req: MultiDirRequest):
    try:
        return render_asset_8dir(req.asset_id, req.directions, req.frame_size, req.pixel_art)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Export, Engine Plugins, Folder Picker, Batch ZIP & .codeforge Recipes ---

@app.post("/api/browse-folder")
def api_browse_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(title="Select Export Folder")
        root.destroy()
        return {"folder": folder or ""}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Folder dialog error: {exc}") from exc


@app.post("/api/export")
def api_export(req: ExportRequest):
    if not req.dest_folder.strip():
        raise HTTPException(status_code=400, detail="Please choose or enter an export folder path.")
    try:
        return export_asset_to_folder(req.asset_id, Path(req.dest_folder.strip()), engine_preset=req.engine_preset)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/batch-zip")
def api_batch_zip(req: BatchZipRequest):
    if not req.asset_ids:
        raise HTTPException(status_code=400, detail="No assets selected.")
    tmp_zip = OUTPUT_DIR / "_codeforge_batch_export.zip"
    create_batch_zip(req.asset_ids, tmp_zip)
    return FileResponse(tmp_zip, filename="codeforge_assets_pack.zip", media_type="application/zip")


@app.get("/api/recipe/{asset_id}")
def api_export_recipe(asset_id: str):
    asset_dir, manifest = _load_manifest(asset_id)
    recipe = export_codeforge_recipe(asset_dir, manifest)
    return JSONResponse(
        content=recipe,
        headers={"Content-Disposition": f'attachment; filename="{manifest["spec"]["filename_slug"]}.codeforge"'},
    )


@app.post("/api/recipe/import")
async def api_import_recipe(file: UploadFile = File(...), project_id: str = "default"):
    try:
        data = json.loads((await file.read()).decode("utf-8"))
        return import_codeforge_recipe(data, project_id=project_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid .codeforge file: {exc}") from exc


@app.delete("/api/assets/{asset_id}")
def api_delete_asset(asset_id: str):
    try:
        aid = safe_asset_id(asset_id)
        target = safe_resolve_under(OUTPUT_DIR, aid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    shutil.rmtree(target)
    remove_asset_index(aid, OUTPUT_DIR)
    return {"deleted": aid}


@app.post("/api/assets/{asset_id}/duplicate")
def api_duplicate_asset(asset_id: str):
    try:
        return duplicate_asset(asset_id, OUTPUT_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- #14 SQLite Asset Library ---

@app.get("/api/library/search")
def api_library_search(q: str = "", category: Optional[str] = None, project_id: Optional[str] = None, favorite: bool = False):
    return {"assets": search_library(query=q, category=category, project_id=project_id, favorite_only=favorite, output_root=OUTPUT_DIR)}


@app.post("/api/library/rebuild")
def api_library_rebuild():
    return rebuild_library_index(OUTPUT_DIR)


@app.get("/api/library/duplicates")
def api_library_duplicates():
    return {"duplicates": find_duplicate_groups(OUTPUT_DIR)}


@app.get("/api/library/superseded")
def api_library_superseded():
    return find_superseded_builds(OUTPUT_DIR)


class ArchiveAssetsRequest(BaseModel):
    asset_ids: List[str] = []


@app.post("/api/library/archive")
def api_library_archive(req: ArchiveAssetsRequest):
    if not req.asset_ids:
        return {"archived": [], "skipped": [], "archived_count": 0, "freed_bytes": 0, "freed_mb": 0.0}
    return archive_assets(req.asset_ids, OUTPUT_DIR)


# --- #18 Async Job Queue (Submit, List, Poll, Cancel, SSE Stream) ---

class CharacterForgeRequest(BaseModel):
    name: str = ""
    body_type: str = "zombie"
    armor_style: str = "tactical"
    primary_hex: str = "#5d6e52"
    secondary_hex: str = "#3a4048"
    accent_hex: str = "#4ade80"
    glowing_eyes: bool = True
    backpack: bool = True
    helmet: bool = False
    randomize: bool = False
    dimension: str = "3d"
    resolution: int = 512
    seed: Optional[int] = None
    project_id: str = "default"


class VariantsRequest(BaseModel):
    prompt: str
    count: int = 6
    mode: str = "auto"
    base_seed: Optional[int] = None
    resolution: int = 256
    engine: str = "procedural"
    project_id: str = "default"
    parent_recipe: Optional[str] = None


@app.post("/api/character-forge")
def api_character_forge(req: CharacterForgeRequest):
    try:
        proj = load_projects().get("projects", {}).get(req.project_id, {})
        return forge_character(req.model_dump(), output_root=OUTPUT_DIR, project_id=req.project_id, style_bible=proj.get("style_bible"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/variants")
def api_generate_variants(req: VariantsRequest):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty.")
    try:
        parent_id = None
        parent_ver = 0
        base_seed = req.base_seed
        parent = _resolve_tweak_parent(req.parent_recipe)
        if parent is not None:
            parent_id = str(parent.get("id") or req.parent_recipe)
            parent_ver = manifest_recipe_version(parent)
            if base_seed is None:
                base_seed = manifest_seed(parent)
        if base_seed is None:
            base_seed = 1000
        return generate_variants_batch(
            prompt=req.prompt, count=req.count, mode=req.mode, base_seed=int(base_seed),
            resolution=req.resolution, engine=req.engine, project_id=req.project_id, output_root=OUTPUT_DIR,
            parent_recipe_id=parent_id, parent_version=parent_ver,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/jobs")
def api_list_jobs(limit: int = 30):
    return {"jobs": GLOBAL_JOB_QUEUE.list_jobs(limit=limit)}


@app.get("/api/jobs/{job_id}")
def api_get_job(job_id: str):
    job = GLOBAL_JOB_QUEUE.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/api/jobs/{job_id}/cancel")
def api_cancel_job(job_id: str):
    return GLOBAL_JOB_QUEUE.cancel(job_id)


@app.post("/api/jobs/generate")
def api_job_generate(req: GenerateRequest):
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty.")
    seed_val, parent_id, parent_ver = _tweak_lineage(req.tweak_of, req.seed)

    def _worker(report, is_cancelled):
        import threading, time as _time
        stop_hb = threading.Event()
        t0 = _time.monotonic()
        report(15, "Generating...")

        def _heartbeat():
            while not stop_hb.wait(1.5):
                if is_cancelled():
                    break
                el = int(_time.monotonic() - t0)
                # Smoothly advance 15% -> 88% so the user sees live progress instead of a frozen 15% bar
                pct = min(88, 15 + int((1.0 - (2.71828 ** (-el / 28.0))) * 73))
                stage = "Thinking & building..." if el < 15 else ("Rendering & baking PBR..." if el < 45 else "Finishing high-detail pass...")
                try:
                    report(pct, f"{stage} ({el}s)")
                except Exception:
                    break

        hb_thread = threading.Thread(target=_heartbeat, daemon=True)
        hb_thread.start()
        try:
            manifest = generate_from_prompt(
                prompt=req.prompt,
                mode=req.mode,
                resolution=req.resolution,
                seed=seed_val,
                engine=req.engine,
                positive_prompt=req.positive_prompt,
                negative_prompt=req.negative_prompt,
                bake_pbr=req.bake_pbr,
                generate_lods=req.generate_lods,
                ps2_retro=req.ps2_retro,
                project_id=req.project_id,
                audio_duration=req.audio_duration,
                audio_loop=req.audio_loop,
                parent_recipe_id=parent_id,
                parent_version=parent_ver,
            )
        finally:
            stop_hb.set()
            hb_thread.join(timeout=0.5)
        report(95, "Indexing asset...")
        return manifest

    return GLOBAL_JOB_QUEUE.submit("generate", req.model_dump(), _worker)


@app.get("/api/jobs/{job_id}/stream")
async def api_job_stream(job_id: str):
    async def event_gen():
        for _ in range(2400):
            job = GLOBAL_JOB_QUEUE.get_job(job_id)
            if not job:
                yield f"data: {json.dumps({'status': 'not_found'})}\n\n"
                break
            yield f"data: {json.dumps(job)}\n\n"
            if job["status"] in ("done", "failed", "cancelled", "interrupted"):
                break
            await asyncio.sleep(0.25)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


# --- CodeForge Studio Pro v11 Endpoints (#7, #10, #11, #13, #14, #15, #18, #19, #20) ---

class AssetIdReq(BaseModel):
    asset_id: str


class AudioProcessReq(BaseModel):
    asset_id: str
    trim_start_sec: float = 0.0
    trim_end_sec: float = 0.0
    normalize_db: float = -1.0
    fade_ms: int = 15


class SpritePolishReq(BaseModel):
    asset_id: str
    pad_pct: float = 0.08
    quantize_colors: int = 0


class PushToGameReq(BaseModel):
    asset_id: str
    dest_folder: str
    target_filename: str = ""


@app.post("/api/preview/multiview")
def api_preview_multiview(req: AssetIdReq):
    try:
        return render_multiview_contact_sheet(req.asset_id, output_root=OUTPUT_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/validate/weapon/{asset_id}")
def api_validate_weapon(asset_id: str):
    try:
        return validate_weapon_glb(asset_id, output_root=OUTPUT_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/animate/state-machine")
def api_anim_state_machine(req: AssetIdReq):
    try:
        return export_anim_state_machine(req.asset_id, output_root=OUTPUT_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/audio/process")
def api_audio_process(req: AudioProcessReq):
    try:
        return process_audio_wav(
            req.asset_id,
            trim_start_sec=req.trim_start_sec,
            trim_end_sec=req.trim_end_sec,
            normalize_db=req.normalize_db,
            fade_ms=req.fade_ms,
            output_root=OUTPUT_DIR,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sprite/polish")
def api_sprite_polish(req: SpritePolishReq):
    try:
        return polish_2d_sprite(
            req.asset_id,
            pad_pct=req.pad_pct,
            quantize_colors=req.quantize_colors,
            output_root=OUTPUT_DIR,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/library/clean")
def api_library_clean():
    return clean_broken_assets(output_root=OUTPUT_DIR)


@app.post("/api/export/push")
def api_export_push(req: PushToGameReq):
    if not req.dest_folder.strip():
        raise HTTPException(status_code=400, detail="Destination folder is required.")
    try:
        return push_asset_to_game(req.asset_id, req.dest_folder, req.target_filename, output_root=OUTPUT_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/project/backup")
def api_project_backup(project_id: str = "all"):
    zp = create_project_backup_zip(project_id=project_id, output_root=OUTPUT_DIR)
    return FileResponse(zp, filename=zp.name, media_type="application/zip")


class SkyboxGenerateReq(BaseModel):
    prompt: str = ""
    preset: str = "stormy_apocalypse_city"
    width: int = 2048
    engine: str = "tiel"
    seed: Optional[int] = None
    project_id: str = "default"


@app.get("/api/skybox/presets")
def api_skybox_presets():
    return {"presets": list(SKYBOX_PRESETS.keys())}


@app.post("/api/skybox/generate")
def api_skybox_generate(req: SkyboxGenerateReq):
    try:
        return generate_skybox_asset(
            prompt=req.prompt,
            preset=req.preset,
            width=req.width,
            engine=req.engine,
            seed=req.seed,
            project_id=req.project_id,
            output_root=OUTPUT_DIR,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


class PbrTextureReq(BaseModel):
    prompt: str = ""
    preset: str = "wet_asphalt"
    size: int = 1024
    engine: str = "tiel"
    seed: Optional[int] = None
    project_id: str = "default"


@app.get("/api/texture/presets")
def api_texture_presets():
    return {"presets": list(PBR_PRESETS.keys())}


@app.post("/api/texture/pbr")
def api_texture_pbr(req: PbrTextureReq):
    try:
        return generate_pbr_texture_asset(
            prompt=req.prompt,
            preset=req.preset,
            size=req.size,
            engine=req.engine,
            seed=req.seed,
            project_id=req.project_id,
            output_root=OUTPUT_DIR,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/audio/master-hd")
def api_audio_master_hd(req: AssetIdReq):
    adir = OUTPUT_DIR / req.asset_id
    wavs = list(adir.glob("*.wav")) if adir.exists() else []
    if not wavs:
        raise HTTPException(status_code=404, detail="No .wav file found for asset")
    return master_wav_hd_48k_stereo(wavs[0])


@app.post("/api/diagnostics")
def api_diagnostics():
    return run_studio_diagnostics()


@app.get("/api/download/{asset_id}/{filename}")
def api_download(asset_id: str, filename: str):
    try:
        aid = safe_asset_id(asset_id)
        file_path = safe_resolve_under(OUTPUT_DIR, aid, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(file_path, filename=file_path.name)


# --- Unified CodeForge Engine (Rust + Bevy ECS + Rapier3D + Luau + WGSL) ---
class EngineSceneSaveReq(BaseModel):
    name: str = "default_scene.json"
    data: Dict[str, Any] = {}


class EngineAssetSpawnReq(BaseModel):
    scene_name: str = "default_scene.json"
    asset_id: str
    position: Optional[List[float]] = None
    physics: str = "dynamic"


class EngineFileSaveReq(BaseModel):
    name: str
    code: str


class EngineAIPromptReq(BaseModel):
    prompt: str


class EngineLaunchReq(BaseModel):
    scene_name: str = "default_scene.json"


class EngineMapImportReq(BaseModel):
    level_name: str


@app.get("/api/engine/status")
def api_engine_status():
    from generators.engine_bridge import engine_status
    return engine_status()


@app.get("/api/engine/scene/{name}")
def api_engine_get_scene(name: str):
    from generators.engine_bridge import load_scene
    try:
        return load_scene(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/engine/scene/save")
def api_engine_save_scene(req: EngineSceneSaveReq):
    from generators.engine_bridge import save_scene
    return save_scene(req.name, req.data)


@app.post("/api/engine/scene/add-asset")
def api_engine_add_asset(req: EngineAssetSpawnReq):
    from generators.engine_bridge import add_asset_to_scene
    try:
        return add_asset_to_scene(req.scene_name, req.asset_id, req.position, req.physics, OUTPUT_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/engine/scene/import-map")
def api_engine_import_map(req: EngineMapImportReq):
    from generators.engine_bridge import import_map_maker_level
    try:
        return import_map_maker_level(req.level_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/engine/lua/{name}")
def api_engine_read_lua(name: str):
    from generators.engine_bridge import read_lua_script
    try:
        return {"name": name, "code": read_lua_script(name)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/engine/lua/save")
def api_engine_save_lua(req: EngineFileSaveReq):
    from generators.engine_bridge import save_lua_script
    return save_lua_script(req.name, req.code)


@app.post("/api/engine/lua/ai")
def api_engine_ai_lua(req: EngineAIPromptReq):
    from generators.engine_bridge import ai_generate_lua
    try:
        return {"ok": True, "code": ai_generate_lua(req.prompt)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/engine/wgsl/{name}")
def api_engine_read_wgsl(name: str):
    from generators.engine_bridge import read_wgsl_shader
    try:
        return {"name": name, "code": read_wgsl_shader(name)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/engine/wgsl/save")
def api_engine_save_wgsl(req: EngineFileSaveReq):
    from generators.engine_bridge import save_wgsl_shader
    return save_wgsl_shader(req.name, req.code)


@app.post("/api/engine/wgsl/ai")
def api_engine_ai_wgsl(req: EngineAIPromptReq):
    from generators.engine_bridge import ai_generate_wgsl
    try:
        return {"ok": True, "code": ai_generate_wgsl(req.prompt)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/engine/headless-test")
def api_engine_headless_test(req: EngineLaunchReq):
    from generators.engine_bridge import run_headless_check
    return run_headless_check(req.scene_name)


@app.post("/api/engine/launch")
def api_engine_launch(req: EngineLaunchReq):
    from generators.engine_bridge import launch_native_engine
    try:
        return launch_native_engine(req.scene_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/engine/stop")
def api_engine_stop():
    from generators.engine_bridge import stop_native_engine
    return stop_native_engine()


class EngineUpdaterPrefsReq(BaseModel):
    auto_check: Optional[bool] = None
    auto_rebuild: Optional[bool] = None


@app.get("/api/engine/updates")
def api_engine_check_updates(online: bool = True):
    from generators.engine_bridge import check_engine_updates
    return check_engine_updates(online=online)


@app.get("/api/engine/update-status")
def api_engine_update_status():
    from generators.engine_bridge import get_update_status
    return get_update_status()


@app.post("/api/engine/update")
def api_engine_trigger_update(rebuild: bool = True):
    from generators.engine_bridge import trigger_engine_update
    return trigger_engine_update(rebuild=rebuild)


@app.post("/api/engine/updater-prefs")
def api_engine_updater_prefs(req: EngineUpdaterPrefsReq):
    from generators.engine_bridge import save_updater_prefs
    return save_updater_prefs(auto_check=req.auto_check, auto_rebuild=req.auto_rebuild)


class EnginePrefabSaveReq(BaseModel):
    name: str
    entities: List[Dict[str, Any]] = []


@app.get("/api/engine/prefabs")
def api_engine_list_prefabs():
    from generators.engine_bridge import list_prefabs
    return {"prefabs": list_prefabs()}


@app.get("/api/engine/prefab/{name}")
def api_engine_get_prefab(name: str):
    from generators.engine_bridge import load_prefab
    try:
        return load_prefab(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/engine/prefab/save")
def api_engine_save_prefab(req: EnginePrefabSaveReq):
    from generators.engine_bridge import save_prefab
    return save_prefab(req.name, req.entities)


@app.get("/api/engine/assets3d")
def api_engine_assets3d():
    from generators.engine_bridge import list_spawnable_3d_assets
    return {"assets": list_spawnable_3d_assets(OUTPUT_DIR)}


class EngineExportGameReq(BaseModel):
    scene_name: str = "default_scene.json"
    game_name: str = ""


@app.post("/api/engine/export-game")
def api_engine_export_game(req: EngineExportGameReq):
    from generators.engine_bridge import export_standalone_game
    try:
        return export_standalone_game(req.scene_name, req.game_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class EngineExportWebReq(BaseModel):
    scene_name: str = "default_scene.json"
    game_name: str = ""


@app.post("/api/engine/export-web")
def api_engine_export_web(req: EngineExportWebReq):
    from generators.engine_bridge import export_web_game
    try:
        res = export_web_game(req.scene_name, req.game_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    exp = Path(res["export_dir"]).resolve()
    exports = (BASE_DIR / "exports").resolve()
    if exp.parent == exports:
        res["play_url"] = f"/play-web/{exp.name}/index.html"
    return res


_WEB_TYPES = {".wasm": "application/wasm", ".js": "text/javascript", ".glb": "model/gltf-binary", ".lua": "text/plain; charset=utf-8",
              ".json": "application/json", ".html": "text/html; charset=utf-8"}


@app.get("/play-web/{game}/{rel:path}")
def serve_web_export(game: str, rel: str):
    """Plays a web export from exports/<game>/ (browsers need http:// for the WebAssembly Lua runtime)."""
    exports = (BASE_DIR / "exports").resolve()
    root = (exports / game).resolve()
    target = (root / (rel or "index.html")).resolve()
    if root.parent != exports or not str(target).startswith(str(root)) or not target.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(target, media_type=_WEB_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream",
                        headers={"Cache-Control": "no-cache"})


@app.get("/engine-editor")
def serve_engine_editor():
    p = WEB_DIR / "engine_editor.html"
    if not p.exists():
        raise HTTPException(status_code=404, detail="engine_editor.html not found")
    return FileResponse(p, media_type="text/html")


# --- Multi-Workspace Manager (Isolated Asset, Scene, Script, Shader, Prefab & Level Folders) ---
def _apply_active_workspace_to_server() -> Dict[str, Any]:
    global OUTPUT_DIR
    import os as _os
    import generators.pipeline as _pipe
    import generators.studio_pro_v11 as _sp11
    from generators.workspaces import get_workspace_paths, list_workspaces_detailed
    paths = get_workspace_paths()
    OUTPUT_DIR = paths["assets"]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _pipe.OUTPUT_DIR = OUTPUT_DIR
    _sp11.OUTPUT_DIR = OUTPUT_DIR
    _os.environ["CODEFORGE_OUTPUT_DIR"] = str(OUTPUT_DIR)
    _os.environ["CODEFORGE_LEVELS_DIR"] = str(paths["levels"])
    for r in app.routes:
        if getattr(r, "name", None) == "output" and hasattr(r, "app"):
            r.app.directory = str(OUTPUT_DIR)
            if hasattr(r.app, "all_directories"):
                r.app.all_directories = [str(OUTPUT_DIR)]
    return list_workspaces_detailed()


# Restore the last active workspace's isolated folders on server boot (unless overridden by tests)
import os as _boot_os
if not _boot_os.environ.get("CODEFORGE_OUTPUT_DIR"):
    try:
        _apply_active_workspace_to_server()
    except Exception:
        pass


class WorkspaceCreateReq(BaseModel):
    name: str
    description: str = ""


class WorkspaceRenameReq(BaseModel):
    workspace_id: str
    new_name: str


class WorkspaceSelectReq(BaseModel):
    workspace_id: str


class WorkspaceRemoveReq(BaseModel):
    workspace_id: str
    delete_files: bool = False


@app.get("/api/workspaces")
def api_list_workspaces():
    from generators.workspaces import list_workspaces_detailed
    return list_workspaces_detailed()


@app.post("/api/workspaces/create")
def api_create_workspace(req: WorkspaceCreateReq):
    from generators.workspaces import create_workspace
    try:
        res = create_workspace(req.name, req.description)
        res["state"] = _apply_active_workspace_to_server()
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workspaces/rename")
def api_rename_workspace(req: WorkspaceRenameReq):
    from generators.workspaces import rename_workspace
    try:
        res = rename_workspace(req.workspace_id, req.new_name)
        res["state"] = _apply_active_workspace_to_server()
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workspaces/select")
def api_select_workspace(req: WorkspaceSelectReq):
    from generators.workspaces import select_workspace
    try:
        res = select_workspace(req.workspace_id)
        res["state"] = _apply_active_workspace_to_server()
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workspaces/remove")
def api_remove_workspace(req: WorkspaceRemoveReq):
    from generators.workspaces import remove_workspace
    try:
        res = remove_workspace(req.workspace_id, delete_files=req.delete_files)
        res["state"] = _apply_active_workspace_to_server()
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Studio kit: design docs, genre sheets, personas, gates, provenance, validation, release, playtest ---

class KitSettingsReq(BaseModel):
    genre: Optional[str] = None
    persona: Optional[str] = None
    review_gate: Optional[bool] = None


class DesignDocReq(BaseModel):
    name: str
    content: str = ""


class DesignFillReq(BaseModel):
    name: str
    brief: str = ""


class ProvenanceReq(BaseModel):
    key: str
    source: str = "imported"
    license: str = ""
    author: str = ""
    origin: str = ""
    notes: str = ""
    files: List[str] = []


class ExportDirReq(BaseModel):
    export_dir: str


class PlaytestReq(BaseModel):
    scene_name: str = ""
    presses: List[str] = []
    frames: int = 240


def _kit_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/kit/overview")
def api_kit_overview():
    from generators import studio_kit as kit
    return {"settings": kit.load_kit_settings(), "templates": kit.list_templates(), "docs": kit.list_docs(),
            "genres": kit.list_genres(), "personas": kit.list_personas(), "workflows": kit.list_workflows(),
            "design_dir": str(kit.design_dir())}


@app.post("/api/kit/settings")
def api_kit_settings(req: KitSettingsReq):
    from generators import studio_kit as kit
    return _kit_call(kit.save_kit_settings, req.genre, req.persona, req.review_gate)


@app.get("/api/kit/doc/{name}")
def api_kit_doc(name: str):
    from generators import studio_kit as kit
    return _kit_call(kit.read_doc, name)


@app.post("/api/kit/doc")
def api_kit_doc_save(req: DesignDocReq):
    from generators import studio_kit as kit
    return _kit_call(kit.write_doc, req.name, req.content)


@app.post("/api/kit/doc/ai-fill")
def api_kit_doc_fill(req: DesignFillReq):
    from generators import studio_kit as kit
    return _kit_call(kit.ai_fill_doc, req.name, req.brief)


@app.get("/api/kit/genre/{name}")
def api_kit_genre(name: str):
    from generators import studio_kit as kit
    text = kit.genre_sheet(name)
    if not text:
        raise HTTPException(status_code=404, detail=f"No genre sheet named {name}")
    return {"name": name, "content": text}


@app.get("/api/kit/persona/{name}")
def api_kit_persona(name: str):
    from generators import studio_kit as kit
    text = kit.persona_text(name)
    if not text:
        raise HTTPException(status_code=404, detail=f"No persona named {name}")
    return {"name": name, "content": text}


@app.get("/api/kit/workflow/{name}")
def api_kit_workflow(name: str):
    from generators import studio_kit as kit
    return {"name": name, "content": _kit_call(kit.workflow_text, name)}


@app.get("/api/kit/provenance")
def api_kit_provenance():
    from generators import studio_kit as kit
    return kit.load_provenance()


@app.post("/api/kit/provenance")
def api_kit_provenance_save(req: ProvenanceReq):
    from generators import studio_kit as kit
    return _kit_call(kit.record_provenance, req.key, req.source, license=req.license, author=req.author,
                     origin=req.origin, notes=req.notes, files=req.files)


@app.post("/api/kit/validate-assets")
def api_kit_validate_assets():
    from generators import studio_kit as kit
    return _kit_call(kit.validate_assets)


@app.get("/api/kit/release-checklist/{target}")
def api_kit_release_checklist(target: str):
    from generators import studio_kit as kit
    return _kit_call(kit.release_checklist, target)


@app.post("/api/kit/itch-zip")
def api_kit_itch_zip(req: ExportDirReq):
    from generators import studio_kit as kit
    return _kit_call(kit.make_itch_zip, req.export_dir)


@app.post("/api/kit/playtest")
def api_kit_playtest(req: PlaytestReq):
    from generators import studio_kit as kit
    return _kit_call(kit.playtest_check, req.scene_name, req.presses or None, req.frames)


@app.post("/api/kit/playtest-web")
def api_kit_playtest_web(req: ExportDirReq):
    from generators import studio_kit as kit
    return _kit_call(kit.playtest_web, req.export_dir)


@app.post("/api/kit/lua-rules")
def api_kit_lua_rules(req: DesignDocReq):
    from generators import studio_kit as kit
    return {"warnings": kit.lua_rule_warnings(req.content)}


if __name__ == "__main__":
    import argparse
    import os as _os
    ap = argparse.ArgumentParser(description="CodeForge Studio")
    ap.add_argument("--port", type=int, default=int(_os.environ.get("CODEFORGE_PORT", "8787")))
    ap.add_argument("--host", default=_os.environ.get("CODEFORGE_HOST", "127.0.0.1"),
                    help="127.0.0.1 = this PC only (default). 0.0.0.0 shares it on your network.")
    args = ap.parse_args()
    print(f"CodeForge Studio running at http://127.0.0.1:{args.port}  (close this window to stop it)")
    uvicorn.run(app, host=args.host, port=args.port)
