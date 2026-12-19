$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Project = [IO.Path]::GetFullPath((Split-Path -Parent $MyInvocation.MyCommand.Path))
$Runtime = Join-Path $Project "runtime"
$TempDir = Join-Path $Runtime "temp"
$PythonDir = Join-Path $Runtime "python"
$Python = Join-Path $PythonDir "python.exe"
$OllamaDir = Join-Path $Runtime "ollama"
$OllamaModels = Join-Path $Runtime "ollama-models"
$Projects = Join-Path $Project "projects"
$Outputs = Join-Path $Project "outputs"

New-Item -ItemType Directory -Force -Path $Runtime, $TempDir, $Projects, $Outputs,
    (Join-Path $Runtime "cache"), (Join-Path $Runtime "cache\pip"),
    (Join-Path $Runtime "cache\huggingface"), (Join-Path $Runtime "cache\torch"),
    (Join-Path $Runtime "cache\cuda"), $OllamaModels | Out-Null
$env:TEMP = $TempDir
$env:TMP = $TempDir
$env:PIP_CACHE_DIR = Join-Path $Runtime "cache\pip"
$env:HF_HOME = Join-Path $Runtime "cache\huggingface"
$env:HUGGINGFACE_HUB_CACHE = Join-Path $env:HF_HOME "hub"
$env:TORCH_HOME = Join-Path $Runtime "cache\torch"
$env:CUDA_CACHE_PATH = Join-Path $Runtime "cache\cuda"
$env:OLLAMA_MODELS = $OllamaModels

function Step($message) { Write-Host ""; Write-Host "==> $message" -ForegroundColor Cyan }
function Run($exe, $arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed with exit code ${LASTEXITCODE}: $exe" }
}
function Download($url, $path) {
    if (-not (Test-Path -LiteralPath $path)) {
        $partial = "$path.download"
        Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
        Invoke-WebRequest -Uri $url -OutFile $partial
        Move-Item -LiteralPath $partial -Destination $path -Force
    }
}

Write-Host "MWN Marketing AI portable setup" -ForegroundColor Magenta
Write-Host "All application files and data will be stored in: $Project"
Write-Host "This setup downloads Python, app packages, Ollama, and Whisper into this folder."

# Python comes from python.org's portable ZIP, not the .exe installer. The .exe
# allows one copy of each version per Windows user, so it refuses to install
# here when another folder already registered it. The ZIP registers nothing.
Step "Preparing the project-local Python runtime"
if (-not (Test-Path -LiteralPath $Python)) {
    $pythonZip = Join-Path $TempDir "python-3.13.17-amd64.zip"
    $pythonHash = "b26ca4b4ee51e157836049934d2b8eabd55939be296f3130254251b6df96ec2f"
    Download "https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.zip" $pythonZip
    if ((Get-FileHash -LiteralPath $pythonZip -Algorithm SHA256).Hash -ne $pythonHash) {
        Remove-Item -LiteralPath $pythonZip -Force
        throw "The Python download was damaged or incomplete. Run Install.bat again to download it again."
    }
    # Unpack beside the target first, so an interrupted setup never leaves half a Python.
    $pythonUnpack = Join-Path $TempDir "python-unpack"
    Remove-Item -LiteralPath $pythonUnpack, $PythonDir -Recurse -Force -ErrorAction SilentlyContinue
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($pythonZip, $pythonUnpack)
    Move-Item -LiteralPath $pythonUnpack -Destination $PythonDir
    if (-not (Test-Path -LiteralPath $Python)) {
        throw "Python could not be unpacked into the project folder."
    }
}
& $Python -c "import ssl, tkinter, pip"
if ($LASTEXITCODE -ne 0) { throw "The Python in $PythonDir does not start correctly. Delete that folder and run Install.bat again." }

# Use the standalone Ollama distribution so the service and models stay local.
Step "Preparing project-local Ollama"
$ollamaExe = Join-Path $OllamaDir "ollama.exe"
if (-not (Test-Path -LiteralPath $ollamaExe)) {
    $ollamaZip = Join-Path $TempDir "ollama-windows-amd64.zip"
    Download "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip" $ollamaZip
    New-Item -ItemType Directory -Force -Path $OllamaDir | Out-Null
    Expand-Archive -LiteralPath $ollamaZip -DestinationPath $OllamaDir -Force
    if (-not (Test-Path -LiteralPath $ollamaExe)) {
        $found = Get-ChildItem -LiteralPath $OllamaDir -Filter "ollama.exe" -Recurse | Select-Object -First 1
        if ($found) { Copy-Item -LiteralPath $found.FullName -Destination $ollamaExe -Force }
    }
    if (-not (Test-Path -LiteralPath $ollamaExe)) { throw "The project-local Ollama package did not contain ollama.exe." }
}
$hasAmdGpu = $false
try { $hasAmdGpu = [bool]((Get-CimInstance Win32_VideoController).Name -match "AMD|Radeon") } catch {}
if ($hasAmdGpu -and -not (Test-Path -LiteralPath (Join-Path $OllamaDir "ggml-hip.dll"))) {
    $rocmZip = Join-Path $TempDir "ollama-windows-amd64-rocm.zip"
    Download "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64-rocm.zip" $rocmZip
    Expand-Archive -LiteralPath $rocmZip -DestinationPath $OllamaDir -Force
}

# Install Python packages into the folder-local runtime. Use NumPy 2 and the
# matching OpenCV generation so the bundled Python 3.13 wheels are available.
Step "Installing app components into the project folder"
Run $Python @("-m", "pip", "install", "--upgrade", "pip")
Run $Python @("-m", "pip", "install", "--upgrade", "-r", (Join-Path $Project "requirements.txt"))
try { Run $Python @("-m", "pip", "install", "--upgrade", "deno") }
catch { Write-Host "Optional Deno component was skipped: $_" -ForegroundColor Yellow }

$hasNvidia = $false
try { $hasNvidia = [bool]((Get-CimInstance Win32_VideoController).Name -match "NVIDIA") } catch {}
if ($hasNvidia) {
    Step "Installing project-local NVIDIA acceleration libraries"
    try { Run $Python @("-m", "pip", "install", "--upgrade", "nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*") }
    catch { Write-Host "GPU libraries failed; the app will use CPU fallback. $_" -ForegroundColor Yellow }
}

Step "Downloading Whisper Large v3 Turbo into the project folder"
Run $Python @((Join-Path $Project "mwn_marketing_ai.py"), "--download-model")

Write-Host ""
Write-Host "Setup is complete. Start the app with MWN.vbs in this folder." -ForegroundColor Green
