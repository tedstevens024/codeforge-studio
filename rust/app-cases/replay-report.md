# App replay

Build: `'D:\codeforge engine rust version\rust/app\target\debug\run_original.exe'`

Passed: 124/125

Fallback rate: 14.4% (18/125 cases answered by the original)

## Distinct differences

| Cases | Id | Where | Kind |
| ---: | --- | --- | --- |
| 1 | `f491ea37` | `body $.blender.vram.used_mb` | value |

## Failing cases

### a03-get-api-health

Arguments: `GET /api/health`

at body $.blender.vram.used_mb (value): expected 7575, got 7683

body:

```diff
- {"ok":true,"ai":{"url":"","model":"auto","provider":"auto","launcher_exists":true,"setup_done":false,"online":false,"status":"not configured"},"slot":{"online":false,"busy":false,"copilot":{"active":false,"stage":"idle","detail":"","action_index":0,"action_total":0,"started_at":0.0},"queue":{"queue_depth":0,"active_task":"","total_served":0}},"blender":{"available":true,"path":"C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.EXE","vram":{"detected":true,"gpu_name":"NVIDIA GeForce RTX 3060 Ti","used_mb":7575,"total_mb":8192,"usage_pct":92.5,"co_op_cpu_bake":true}}}
+ {"ok":true,"ai":{"url":"","model":"auto","provider":"auto","launcher_exists":true,"setup_done":false,"online":false,"status":"not configured"},"slot":{"online":false,"busy":false,"copilot":{"active":false,"stage":"idle","detail":"","action_index":0,"action_total":0,"started_at":0.0},"queue":{"queue_depth":0,"active_task":"","total_served":0}},"blender":{"available":true,"path":"C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.EXE","vram":{"detected":true,"gpu_name":"NVIDIA GeForce RTX 3060 Ti","used_mb":7683,"total_mb":8192,"usage_pct":93.8,"co_op_cpu_bake":true}}}
```
