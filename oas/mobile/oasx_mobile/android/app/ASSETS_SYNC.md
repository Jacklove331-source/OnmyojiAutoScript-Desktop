# 任务素材同步说明

`tasks/**` 的 PNG/JPG（2587 个 / 23.0 MB）不打进仓库镜像，构建前用脚本从主仓复制：

```powershell
python - <<'PY'
import pathlib, shutil
repo = pathlib.Path(r"D:\3D\YYS2\OnmyojiAutoScript-easy-install-1")
pydir = pathlib.Path(r"D:\3D\YYS2\oasx_mobile\android\app\src\main\python")
for src in repo.joinpath("tasks").rglob("*"):
    if src.suffix.lower() in (".png", ".jpg", ".jpeg"):
        dst = pydir / "tasks" / src.relative_to(repo / "tasks")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
PY
```

同理 `module/**`、`tasks/**` 的 .py 也用主仓同步（排除 `__pycache__`）。
手机端额外交付的文件（`module/device`、`module/server`、`pydantic*`、`PIL`、占位包）才进仓库镜像。
