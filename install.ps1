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

$StepCount = 7
$script:StepNumber = 0
function Step($message) {
    $script:StepNumber++
    Write-Host ""
    Write-Host "==> [$script:StepNumber/$StepCount] $message" -ForegroundColor Cyan
}
function Run($exe, $arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed with exit code ${LASTEXITCODE}: $exe" }
}
# curl.exe is part of Windows 10 and 11. It shows a progress bar without the
# slowdown of Invoke-WebRequest's own one, and can continue a dropped download.
function Download($url, $path) {
    if (Test-Path -LiteralPath $path) { return }
    $name = Split-Path -Leaf $path
    $partial = "$path.download"
    Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
    Write-Host "  Downloading $name"
    for ($attempt = 1; $attempt -le 4; $attempt++) {
        & "$env:SystemRoot\System32\curl.exe" --location --fail --show-error --progress-bar `
            --connect-timeout 30 --continue-at - --output $partial $url
        if ($LASTEXITCODE -eq 0) { break }
        if ($attempt -eq 4) { throw "Could not download $name. Check the internet connection and run Install.bat again." }
        Write-Host "  The download stopped; trying again..." -ForegroundColor Yellow
        Start-Sleep -Seconds 3
    }
    Move-Item -LiteralPath $partial -Destination $path -Force
}
# Unpacks beside the target first, so an interrupted setup never leaves half a
# program that the next run would take for a finished one.
function Unpack($zipPath, $destination) {
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    $name = Split-Path -Leaf $zipPath
    $staging = Join-Path $TempDir "unpack"
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $staging | Out-Null
    try { $zip = [IO.Compression.ZipFile]::OpenRead($zipPath) }
    catch {
        Remove-Item -LiteralPath $zipPath -Force
        throw "The download $name was damaged. Run Install.bat again to download it again."
    }
    try {
        $total = [Math]::Max([long]1, [long]($zip.Entries | Measure-Object -Property Length -Sum).Sum)
        $done = [long]0
        $shown = -1
        $buffer = New-Object byte[] (4MB)
        foreach ($entry in $zip.Entries) {
            $target = [IO.Path]::GetFullPath((Join-Path $staging $entry.FullName))
            if (-not $target.StartsWith("$staging\")) { throw "$name contains an unsafe path." }
            if ($entry.FullName -match '[\\/]$') {
                [void][IO.Directory]::CreateDirectory($target)
                continue
            }
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
            $source = $entry.Open()
            $output = [IO.File]::Create($target)
            try {
                while (($read = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
                    $output.Write($buffer, 0, $read)
                    $done += $read
                    $percent = [int][Math]::Floor(100 * $done / $total)
                    if ($percent -ne $shown) {
                        $shown = $percent
                        $bar = ("#" * [int][Math]::Floor($percent / 2.5)).PadRight(40, ".")
                        Write-Host -NoNewline "`r  Unpacking [$bar] $percent%   "
                    }
                }
            } finally { $output.Dispose(); $source.Dispose() }
        }
    } finally { $zip.Dispose() }
    Write-Host ""
    if (Test-Path -LiteralPath $destination) {
        & "$env:SystemRoot\System32\robocopy.exe" $staging $destination /E /MOVE /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "Could not copy $name into $destination." }
    } else {
        Move-Item -LiteralPath $staging -Destination $destination
    }
}

Write-Host "MWN Marketing AI portable setup" -ForegroundColor Magenta
Write-Host "All application files and data will be stored in: $Project"
Write-Host "This setup downloads Python, app packages, Ollama, Whisper, and the local AI model into this folder."
Write-Host "Every part is required: setup stops if one fails. Run Install.bat again to continue where it stopped."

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
    Remove-Item -LiteralPath $PythonDir -Recurse -Force -ErrorAction SilentlyContinue
    Unpack $pythonZip $PythonDir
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
    Unpack $ollamaZip $OllamaDir
    if (-not (Test-Path -LiteralPath $ollamaExe)) {
        $found = Get-ChildItem -LiteralPath $OllamaDir -Filter "ollama.exe" -Recurse | Select-Object -First 1
        if ($found) { Copy-Item -LiteralPath $found.FullName -Destination $ollamaExe -Force }
    }
    if (-not (Test-Path -LiteralPath $ollamaExe)) { throw "The project-local Ollama package did not contain ollama.exe." }
}
$hasAmdGpu = $false
try { $hasAmdGpu = [bool]((Get-CimInstance Win32_VideoController).Name -match "AMD|Radeon") } catch {}
$hasRocm = [bool](Get-ChildItem -LiteralPath $OllamaDir -Filter "ggml-hip.dll" -Recurse | Select-Object -First 1)
if ($hasAmdGpu -and -not $hasRocm) {
    $rocmZip = Join-Path $TempDir "ollama-windows-amd64-rocm.zip"
    Download "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64-rocm.zip" $rocmZip
    Unpack $rocmZip $OllamaDir
}

# Install Python packages into the folder-local runtime. Use NumPy 2 and the
# matching OpenCV generation so the bundled Python 3.13 wheels are available.
Step "Installing app components into the project folder"
Run $Python @("-m", "pip", "install", "--upgrade", "pip")
Run $Python @("-m", "pip", "install", "--upgrade", "-r", (Join-Path $Project "requirements.txt"))
Run $Python @("-m", "pip", "install", "--upgrade", "deno")

$hasNvidia = $false
try { $hasNvidia = [bool]((Get-CimInstance Win32_VideoController).Name -match "NVIDIA") } catch {}
Step "Installing project-local NVIDIA acceleration libraries"
if ($hasNvidia) {
    Run $Python @("-m", "pip", "install", "--upgrade", "nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*")
} else {
    Write-Host "No NVIDIA graphics card found, so its libraries are not needed."
}

Step "Downloading Whisper Large v3 Turbo into the project folder"
Run $Python @((Join-Path $Project "mwn_marketing_ai.py"), "--download-model")

# The app falls back to this model when ChatGPT is not available. Download it
# through a temporary server on a free port: the app's usual port (11435) may
# belong to another copy of the app, and the model would land in that folder.
$LocalModel = "qwen3.5:4b"
Step "Downloading the local AI model ($LocalModel, about 3 GB) into the project folder"
$listener = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback, 0)
$listener.Start()
$port = $listener.LocalEndpoint.Port
$listener.Stop()
$env:OLLAMA_HOST = "127.0.0.1:$port"
$server = Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $TempDir "ollama-setup.out.log") `
    -RedirectStandardError (Join-Path $TempDir "ollama-setup.log")
try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 60 -and -not $ready; $attempt++) {
        if ($server.HasExited) { break }
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port" -TimeoutSec 2 | Out-Null
            $ready = $true
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if (-not $ready) { throw "Ollama did not start. See runtime\temp\ollama-setup.log, then run Install.bat again." }
    # An interrupted pull continues where it stopped, so a dropped connection is worth a retry.
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        & $ollamaExe pull $LocalModel
        if ($LASTEXITCODE -eq 0) { break }
        if ($attempt -lt 3) { Write-Host "The download stopped; trying again..." -ForegroundColor Yellow }
    }
    $tags = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/tags" -TimeoutSec 30
    if (@($tags.models | ForEach-Object { $_.name }) -notcontains $LocalModel) {
        throw "The local AI model could not be downloaded. Check the internet connection and run Install.bat again."
    }
} finally {
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}

Step "Checking the installation"
Push-Location $Project
try {
    Run $Python @("-c", "import faster_whisper, yt_dlp, PySide6, cv2, pysubs2, PIL, imageio_ffmpeg, bidi, arabic_reshaper, deno; from mwn_app.transcription import model_ready; raise SystemExit(0 if model_ready() else 1)")
} finally { Pop-Location }
Write-Host "Python, app packages, Ollama, Whisper, and the local AI model are all installed."

Write-Host ""
Write-Host "Setup is complete. Start the app with MWN.vbs in this folder." -ForegroundColor Green
