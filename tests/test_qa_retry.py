"""QA feedback retry: AI code that builds a wrong-scale asset gets one retry with the measured problem.
Runs offline with a fake AI (no LLM needed); needs Blender for the build."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import generators.pipeline as pl  # noqa: E402
import generators.ai_memory as mem  # noqa: E402

# Never write test failures/wins into the real skills/ memory the local model learns from
_TMP_MEM = Path(tempfile.mkdtemp(prefix="cf_mem_"))
mem.FAILURE_FILE = _TMP_MEM / "ai_failures.jsonl"
mem.MEMORY_FILE = _TMP_MEM / "learned_wins.json"

GIANT = 'obj, vspec = build_ps2_weapon(kind="pistol")\nobj.scale = (10, 10, 10)\nimport bpy\nbpy.context.view_layer.objects.active = obj\nobj.select_set(True)\nbpy.ops.object.transform_apply(scale=True)\n'
NORMAL = 'obj, vspec = build_ps2_weapon(kind="pistol")\n'


def main():
    calls = []

    def fake_ai(**kw):
        calls.append(kw.get("error_feedback"))
        return GIANT if len(calls) == 1 else NORMAL

    pl.generate_asset_code_with_tiel = fake_ai
    pl.check_color_match = lambda *a, **k: None
    out = Path(tempfile.mkdtemp(prefix="cf_qa_retry_"))
    m = pl.generate_from_prompt("tactical pistol", mode="model_3d", engine="tiel", output_root=out)
    print("engine:", m["engine"], "| AI calls:", len(calls))
    assert len(calls) == 2, f"expected a QA retry, got {len(calls)} AI calls"
    assert calls[1] and "QA" in calls[1] and "scale" in calls[1], f"retry feedback missing QA scale note: {calls[1]!r}"
    assert "(attempt 2)" in m["engine"], m["engine"]
    from generators.asset_qa import qa_glb
    q = qa_glb(out / m["id"] / m["files"]["glb"], "pistol")
    assert not any(i.startswith("scale") for i in q["issues"]), q
    assert not any(p.name.endswith("_qa_keep") for p in out.iterdir()), "qa_keep snapshot not cleaned up"

    # retry that crashes must keep the working first result
    calls.clear()

    def fake_ai_crash(**kw):
        calls.append(kw.get("error_feedback"))
        return GIANT if len(calls) == 1 else "raise RuntimeError('broken code')"

    pl.generate_asset_code_with_tiel = fake_ai_crash
    m2 = pl.generate_from_prompt("tactical pistol", mode="model_3d", engine="tiel", output_root=out)
    print("engine:", m2["engine"], "| AI calls:", len(calls))
    assert "kept after QA retry" in m2["engine"], m2["engine"]
    assert (out / m2["id"] / m2["files"]["glb"]).exists()
    print("QA RETRY TESTS PASSED")


if __name__ == "__main__":
    main()
