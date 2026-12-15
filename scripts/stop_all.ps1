# Turn the whole project off: monitoring containers, Docker Desktop, Ollama and WSL.
# Run from any folder:  & '<project>\scripts\stop_all.ps1'
$docker = 'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
$compose = Join-Path $PSScriptRoot '..\monitoring\docker-compose.yml'

if (Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue) {
    & $docker compose -f $compose down          # removes the 3 containers; images stay
    & $docker desktop stop 2>$null
    Start-Sleep 5
    Get-Process 'Docker Desktop', 'com.docker.backend', 'com.docker.build' -ErrorAction SilentlyContinue | Stop-Process -Force
}
Get-Process 'ollama app', 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force
wsl --shutdown                                   # frees the memory Docker's Linux VM was using
"Still running: " + ((Get-Process 'Docker Desktop', 'com.docker.backend', 'ollama app', 'ollama', 'vmmem*' -ErrorAction SilentlyContinue).ProcessName -join ', ')
