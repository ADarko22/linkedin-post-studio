# One-line installer for LinkedIn Post Studio (Windows PowerShell).
# Installs uv if missing (it brings its own Python), then installs the app as an isolated tool.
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

    Write-Host ""
    Write-Host "Done! Start the app with:  lips-gui"
    Write-Host "If the command is not found, open a new terminal (or run: uv tool update-shell)."
}
