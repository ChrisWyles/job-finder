# Runs the job finder; used by the "Job Finder" scheduled task.
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force "$PSScriptRoot\output" | Out-Null
python jobfinder.py --no-open *>&1 | Tee-Object -FilePath "$PSScriptRoot\output\last-run.log"
