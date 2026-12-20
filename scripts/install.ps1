# One-line installer for LinkedIn Post Studio (Windows PowerShell).
# Installs uv if missing (it brings its own Python), installs the app as an isolated tool,
# and creates a Start Menu shortcut so no terminal is needed.
#   irm https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.ps1 | iex
& {
    $ErrorActionPreference = "Stop"

    # Override to test a local wheel or Git URL before publishing, e.g. $env:LIPS_INSTALL_SPEC = ".\dist\<wheel>.whl"
    $Spec = if ($env:LIPS_INSTALL_SPEC) { $env:LIPS_INSTALL_SPEC } else { "linkedin-post-studio" }

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "Installing uv (Python package manager)..."
        irm https://astral.sh/uv/install.ps1 | iex
        # Make uv usable in this session; the uv installer updates the user PATH for future ones.
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    }

    Write-Host "Installing LinkedIn Post Studio ($Spec)..."
    uv tool install --upgrade --python 3.12 $Spec
    # Native commands do not honor $ErrorActionPreference, so check the exit code explicitly.
    if ($LASTEXITCODE -ne 0) { throw "Installation failed (uv exit code $LASTEXITCODE)." }

    $ToolBin = Join-Path $env:USERPROFILE ".local\bin\lips-gui.exe"
    $ToolDir = (uv tool dir).Trim()
    $ToolPython = Join-Path $ToolDir "linkedin-post-studio\Scripts\python.exe"
    $IconPath = ""
    if (Test-Path $ToolPython) {
        $AssetsDir = (& $ToolPython -c "import pathlib, linkedin_post_studio.ui.gui as g; print(pathlib.Path(g.__file__).parent / 'assets')" 2>$null)
        if ($AssetsDir) {
            $Candidate = Join-Path $AssetsDir.Trim() "app.ico"
            if (Test-Path $Candidate) { $IconPath = $Candidate }
        }
    }

    if (Test-Path $ToolBin) {
        $ProgramsDir = [Environment]::GetFolderPath("Programs")
        $ShortcutPath = Join-Path $ProgramsDir "LinkedIn Post Studio.lnk"
        $Shell = New-Object -ComObject WScript.Shell
        $Shortcut = $Shell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $ToolBin
        $Shortcut.Description = "Local-first AI studio for LinkedIn posts"
        $Shortcut.WindowStyle = 7  # Minimized console window while browser opens
        if ($IconPath) { $Shortcut.IconLocation = $IconPath }
        $Shortcut.Save()
    }

    Write-Host ""
    Write-Host "Done! Launch LinkedIn Post Studio from the Start Menu, or run: lips-gui"
    Write-Host "If 'lips-gui' is not found in a terminal, open a new terminal (or run: uv tool update-shell)."
}
