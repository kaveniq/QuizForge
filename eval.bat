@echo off
chcp 65001 >nul <nul
setlocal EnableExtensions DisableDelayedExpansion

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "EVAL_EXIT=0"

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "BACKEND_DIR=%ROOT_DIR%\backend"

set "OPEN_FLAG=--open"
if /I "%EVAL_NO_OPEN%"=="1" set "OPEN_FLAG="

if /I "%~1"=="-h" goto :show_help
if /I "%~1"=="--help" goto :show_help
if "%~1"=="/?" goto :show_help

set "PYTHON_EXE=%BACKEND_DIR%\.venv\Scripts\python.exe"
if exist "%PYTHON_EXE%" goto :python_ready
where python >nul 2>&1
if errorlevel 1 goto :missing_python
set "PYTHON_EXE=python"
goto :python_ready

:missing_python
echo [错误] 未找到 Python：既不存在 backend\.venv\Scripts\python.exe，系统 PATH 中也未找到 python。
echo 请先安装 Python 3.11+ 或按 README.md 创建 backend\.venv 虚拟环境。
set "EVAL_EXIT=1"
goto :finish

:python_ready
if "%~1"=="" goto :interactive_menu

if /I "%~1"=="compare" if "%~2"=="" goto :run_compare_default

set "DATASET_DIR=%~f1"
set "ACTION=%~2"

if "%ACTION%"=="" goto :run_offline
if /I "%ACTION%"=="offline" goto :run_offline
if /I "%ACTION%"=="e2e" goto :run_e2e
if /I "%ACTION%"=="init" goto :run_init
if /I "%ACTION%"=="compare" goto :run_compare_with_path

echo [错误] 不支持的快捷参数 "%ACTION%"。
echo 支持用法:
echo   eval.bat "D:\我的测评集"            - 默认 0 元 offline 测评并自动打开 HTML 看板
echo   eval.bat "D:\我的测评集" e2e        - 隔离临时库 e2e 测评并自动打开 HTML 看板
echo   eval.bat "D:\我的测评集" init       - 一键生成 manifest.json 轻标注模板
echo   eval.bat "D:\我的测评集" compare    - 自动对比最近两份测评报告并打开 Diff 看板
echo   eval.bat compare                    - 自动对比默认输出目录最近两份测评报告
set "EVAL_EXIT=1"
goto :finish

:interactive_menu
set "DATASET_DIR="
if defined EVAL_DEFAULT_DATASET_DIR call :assign_dataset "%EVAL_DEFAULT_DATASET_DIR%"
if not defined DATASET_DIR call :read_env_dataset "%BACKEND_DIR%\.env"
if not defined DATASET_DIR call :read_env_dataset "%ROOT_DIR%\.env"
if defined DATASET_DIR call :normalize_env_dataset
if not defined DATASET_DIR if exist "%ROOT_DIR%\eval_dataset\" set "DATASET_DIR=%ROOT_DIR%\eval_dataset"

echo ============================================================
echo   QuizForge 测评中台启动器 (v0.6.1)
echo ============================================================
echo   Python 解释器 : %PYTHON_EXE%
if defined DATASET_DIR goto :show_default_dataset
echo   默认测评集    : （未配置，选 1/2/3 后可直接拖入文件夹）
goto :show_menu_options

:show_default_dataset
echo   默认测评集    : %DATASET_DIR%

:show_menu_options
echo ------------------------------------------------------------
echo 请选择操作（直接回车默认选 [1]）：
echo   [1] 极速 0 元离线测评（默认，自动打开 HTML 看板）
echo   [2] 端到端全量测评（含 LLM，隔离临时库不碰真实库，自动打开 HTML 看板）
echo   [3] 一键生成 manifest.json 轻标注模板
echo   [4] 自动对比最近两次测评报告（打开回归 Diff HTML 看板）
echo ============================================================

set "MENU_CHOICE=1"
set /p "MENU_CHOICE=请输入选项编号 [1-4]（直接回车默认 1）: "

if "%MENU_CHOICE%"=="4" goto :run_compare_default
if "%MENU_CHOICE%"=="1" goto :ensure_dataset_then_offline
if "%MENU_CHOICE%"=="2" goto :ensure_dataset_then_e2e
if "%MENU_CHOICE%"=="3" goto :ensure_dataset_then_init

echo [错误] 无效选项 "%MENU_CHOICE%"，请输入 1、2、3 或 4。
set "EVAL_EXIT=1"
goto :finish

:ensure_dataset_then_offline
call :prompt_dataset_if_missing
if errorlevel 1 goto :dataset_cancelled
goto :run_offline

:ensure_dataset_then_e2e
call :prompt_dataset_if_missing
if errorlevel 1 goto :dataset_cancelled
goto :run_e2e

:ensure_dataset_then_init
call :prompt_dataset_if_missing
if errorlevel 1 goto :dataset_cancelled
goto :run_init

:dataset_cancelled
set "EVAL_EXIT=1"
goto :finish

:missing_dataset
echo [错误] 找不到测评集路径: %DATASET_DIR%
set "EVAL_EXIT=1"
goto :finish

:run_offline
if not exist "%DATASET_DIR%" goto :missing_dataset
echo.
echo [QuizForge Eval] 模式: offline（0 元离线规则测评）
echo [QuizForge Eval] 测评集: %DATASET_DIR%
pushd "%BACKEND_DIR%"
"%PYTHON_EXE%" -m eval_harness run --dataset "%DATASET_DIR%" --mode offline %OPEN_FLAG%
set "EVAL_EXIT=%ERRORLEVEL%"
popd
goto :finish

:run_e2e
if not exist "%DATASET_DIR%" goto :missing_dataset
echo.
echo [QuizForge Eval] 模式: e2e（隔离临时库端到端测评，绝不触碰真实数据库）
echo [QuizForge Eval] 测评集: %DATASET_DIR%
pushd "%BACKEND_DIR%"
"%PYTHON_EXE%" -m eval_harness run --dataset "%DATASET_DIR%" --mode e2e %OPEN_FLAG%
set "EVAL_EXIT=%ERRORLEVEL%"
popd
goto :finish

:run_init
if not exist "%DATASET_DIR%" goto :missing_dataset
echo.
echo [QuizForge Eval] 一键生成 manifest.json 轻标注模板
echo [QuizForge Eval] 测评集: %DATASET_DIR%
pushd "%BACKEND_DIR%"
"%PYTHON_EXE%" -m eval_harness init-manifest --dataset "%DATASET_DIR%"
set "EVAL_EXIT=%ERRORLEVEL%"
popd
goto :finish

:run_compare_with_path
set "COMPARE_HAS_RUNS="
if exist "%DATASET_DIR%\run-*.json" set "COMPARE_HAS_RUNS=1"
if exist "%DATASET_DIR%\run_*.json" set "COMPARE_HAS_RUNS=1"
echo.
echo [QuizForge Eval] 自动对比最近两次测评报告（回归 Diff HTML 看板）
pushd "%BACKEND_DIR%"
if defined COMPARE_HAS_RUNS goto :exec_compare_custom_dir
"%PYTHON_EXE%" -m eval_harness compare --latest %OPEN_FLAG%
set "EVAL_EXIT=%ERRORLEVEL%"
popd
goto :finish

:exec_compare_custom_dir
"%PYTHON_EXE%" -m eval_harness compare --latest --output-dir "%DATASET_DIR%" %OPEN_FLAG%
set "EVAL_EXIT=%ERRORLEVEL%"
popd
goto :finish

:run_compare_default
echo.
echo [QuizForge Eval] 自动对比最近两次测评报告（回归 Diff HTML 看板）
pushd "%BACKEND_DIR%"
"%PYTHON_EXE%" -m eval_harness compare --latest %OPEN_FLAG%
set "EVAL_EXIT=%ERRORLEVEL%"
popd
goto :finish

:show_help
echo QuizForge 测评中台一键启动器 (v0.6.1)
echo.
echo 用法:
echo   双击 eval.bat                        - 打开交互式极简菜单（回车默认 0 元离线测评）
echo   将文件夹/文件拖拽到 eval.bat 图标     - 直接运行 offline 测评并打开 HTML 看板
echo   eval.bat "D:\我的测评集"              - offline 模式 + 自动打开 HTML 看板
echo   eval.bat "D:\我的测评集" e2e          - 隔离临时库 e2e 模式 + 自动打开 HTML 看板
echo   eval.bat "D:\我的测评集" init         - 一键生成 manifest.json 模板
echo   eval.bat "D:\我的测评集" compare      - 自动对比最近两份测评报告并打开 Diff 看板
echo   eval.bat compare                      - 自动对比默认输出目录最近两份测评报告
endlocal & exit /b 0

:prompt_dataset_if_missing
if defined DATASET_DIR exit /b 0
echo.
echo 未检测到默认测评集目录（可在 backend\.env 中配置 EVAL_DEFAULT_DATASET_DIR）。
set "RAW_DATASET="
set /p "RAW_DATASET=直接把测评集文件夹拖进本窗口后按回车: "
if not defined RAW_DATASET goto :prompt_empty
set "CLEAN_DATASET=%RAW_DATASET:"=%"
call :trim_spaces_and_quotes "%CLEAN_DATASET%"
if not defined DATASET_DIR goto :prompt_empty
call :resolve_abs "%DATASET_DIR%"
exit /b 0

:prompt_empty
echo [错误] 未输入有效测评集路径，已取消操作。
exit /b 1

:read_env_dataset
set "ENV_FILE=%~1"
if not exist "%ENV_FILE%" exit /b 0
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%ENV_FILE%") do (
    if /I "%%A"=="EVAL_DEFAULT_DATASET_DIR" call :assign_dataset "%%~B"
)
exit /b 0

:assign_dataset
set "CAND_VAL=%~1"
if not defined CAND_VAL exit /b 0
call :trim_spaces_and_quotes "%CAND_VAL%"
exit /b 0

:trim_spaces_and_quotes
set "TMP_VAL=%~1"
:trim_lead
if not defined TMP_VAL goto :trim_done
if not "%TMP_VAL:~0,1%"==" " goto :trim_trail
set "TMP_VAL=%TMP_VAL:~1%"
goto :trim_lead

:trim_trail
if not defined TMP_VAL goto :trim_done
if not "%TMP_VAL:~-1%"==" " goto :trim_squote
set "TMP_VAL=%TMP_VAL:~0,-1%"
goto :trim_trail

:trim_squote
if not defined TMP_VAL goto :trim_done
if "%TMP_VAL:~0,1%"=="'" set "TMP_VAL=%TMP_VAL:~1%"
if not defined TMP_VAL goto :trim_done
if "%TMP_VAL:~-1%"=="'" set "TMP_VAL=%TMP_VAL:~0,-1%"

:trim_done
set "DATASET_DIR=%TMP_VAL%"
exit /b 0

:normalize_env_dataset
if not defined DATASET_DIR exit /b 0
if exist "%DATASET_DIR%" goto :norm_self
if exist "%ROOT_DIR%\%DATASET_DIR%" goto :norm_root
if exist "%BACKEND_DIR%\%DATASET_DIR%" goto :norm_backend
exit /b 0

:norm_self
call :resolve_abs "%DATASET_DIR%"
exit /b 0

:norm_root
call :resolve_abs "%ROOT_DIR%\%DATASET_DIR%"
exit /b 0

:norm_backend
call :resolve_abs "%BACKEND_DIR%\%DATASET_DIR%"
exit /b 0

:resolve_abs
set "DATASET_DIR=%~f1"
exit /b 0

:finish
echo.
if "%EVAL_EXIT%"=="0" (
    echo [完成] 测评流程执行成功。
) else (
    echo [失败] 测评流程退出，错误码: %EVAL_EXIT%
)
if /I not "%EVAL_NO_PAUSE%"=="1" pause
endlocal & exit /b %EVAL_EXIT%
