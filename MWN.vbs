Option Explicit
Dim shell, fso, project, runtime, env, pythonw, app
Dim venvPythonw, venvConfig, configFile, configLine, pythonHome
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
project = fso.GetParentFolderName(WScript.ScriptFullName)
runtime = fso.BuildPath(project, "runtime")
pythonw = fso.BuildPath(runtime, "python\pythonw.exe")
app = fso.BuildPath(project, "mwn_marketing_ai.py")
If Not fso.FileExists(pythonw) Then
    venvPythonw = fso.BuildPath(project, ".venv\Scripts\pythonw.exe")
    venvConfig = fso.BuildPath(project, ".venv\pyvenv.cfg")
    If fso.FileExists(venvPythonw) And fso.FileExists(venvConfig) Then
        Set configFile = fso.OpenTextFile(venvConfig, 1, False)
        Do Until configFile.AtEndOfStream
            configLine = Trim(configFile.ReadLine)
            If LCase(Left(configLine, 4)) = "home" Then
                pythonHome = Trim(Mid(configLine, InStr(configLine, "=") + 1))
                Exit Do
            End If
        Loop
        configFile.Close
        If pythonHome <> "" And fso.FileExists(fso.BuildPath(pythonHome, "pythonw.exe")) Then
            pythonw = venvPythonw
        End If
    End If
End If
If Not fso.FileExists(pythonw) Then
    MsgBox "Run Install.bat in this folder once before starting MWN Marketing AI.", vbExclamation, "MWN Marketing AI"
    WScript.Quit 1
End If
Set env = shell.Environment("PROCESS")
env("TEMP") = fso.BuildPath(runtime, "temp")
env("TMP") = fso.BuildPath(runtime, "temp")
env("HF_HOME") = fso.BuildPath(runtime, "cache\huggingface")
env("HUGGINGFACE_HUB_CACHE") = fso.BuildPath(runtime, "cache\huggingface\hub")
env("TORCH_HOME") = fso.BuildPath(runtime, "cache\torch")
env("CUDA_CACHE_PATH") = fso.BuildPath(runtime, "cache\cuda")
env("PIP_CACHE_DIR") = fso.BuildPath(runtime, "cache\pip")
env("OLLAMA_MODELS") = fso.BuildPath(runtime, "ollama-models")
env("OLLAMA_HOST") = "127.0.0.1:11435"
env("MWN_OLLAMA_BASE") = "http://127.0.0.1:11435"
shell.CurrentDirectory = project
shell.Run Chr(34) & pythonw & Chr(34) & " " & Chr(34) & app & Chr(34), 0, False