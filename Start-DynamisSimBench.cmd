@echo off
setlocal
pushd "%~dp0" || exit /b 1
echo Preparing the local DynamisSimBench desktop workspace...
uv sync --project python --frozen || goto failed
uv sync --project python/worker-mujoco --frozen || goto failed
call pnpm install --frozen-lockfile || goto failed
call pnpm --filter @dynamisbench/desktop run dev || goto failed
popd
exit /b 0

:failed
echo DynamisSimBench could not start. Check the diagnostic above and the Windows prerequisites in README.md.
popd
pause
exit /b 1
