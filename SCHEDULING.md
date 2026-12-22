# CAS Branch Sync Scheduling

This document explains how to schedule the `sync_cas_branches` management command to run automatically.

## Prerequisites

1. Set up your `.env` file with CAS Oracle credentials (copy from `.env.example`)
2. Ensure the Django server has network access to the CAS Oracle database
3. Test the command manually first: `python manage.py sync_cas_branches --dry-run`

## Command Options

```bash
# Full sync (delete all branches and reload from CAS) - for initial setup only
python manage.py sync_cas_branches --full

# Dry run (preview changes without executing)
python manage.py sync_cas_branches --dry-run

# Normal sync (upsert branches, mark missing as inactive)
python manage.py sync_cas_branches
```

## Linux/Mac (cron)

### Edit crontab
```bash
crontab -e
```

### Add daily sync at 12:00 AM
```cron
0 0 * * * cd /path/to/sp_backend && /path/to/venv/bin/python manage.py sync_cas_branches >> /var/log/cas_branch_sync.log 2>&1
```

### Example with environment variables
```cron
0 0 * * * cd /path/to/sp_backend && /path/to/venv/bin/python manage.py sync_cas_branches >> /var/log/cas_branch_sync.log 2>&1
```

### Cron schedule format
- `0 0 * * *` - Daily at 12:00 AM
- `0 2 * * *` - Daily at 2:00 AM
- `0 */6 * * *` - Every 6 hours

## Windows (Task Scheduler)

### Option 1: Using PowerShell Script

Create a script file `sync_branches.ps1`:
```powershell
$ErrorActionPreference = "Stop"

# Set paths
$projectPath = "E:\SalesPersonProject\sp_backend"
$pythonPath = "$projectPath\.venv\Scripts\python.exe"
$managePath = "$projectPath\manage.py"
$logPath = "$projectPath\cas_branch_sync.log"

# Change to project directory
Set-Location $projectPath

# Run the sync command
& $pythonPath $managePath sync_cas_branches >> $logPath 2>&1

if ($LASTEXITCODE -eq 0) {
    Write-Output "Branch sync completed successfully at $(Get-Date)" >> $logPath
} else {
    Write-Output "Branch sync failed at $(Get-Date)" >> $logPath
    exit 1
}
```

### Schedule the PowerShell Script
1. Open Task Scheduler (`taskschd.msc`)
2. Click "Create Task" in the right pane
3. **General tab:**
   - Name: "CAS Branch Sync"
   - Select "Run whether user is logged on or not"
   - Check "Run with highest privileges"
4. **Triggers tab:**
   - Click "New"
   - Select "Daily"
   - Start time: 12:00:00 AM
   - Click OK
5. **Actions tab:**
   - Click "New"
   - Program/script: `powershell.exe`
   - Add arguments: `-ExecutionPolicy Bypass -File "E:\SalesPersonProject\sp_backend\sync_branches.ps1"`
   - Click OK
6. **Conditions tab:**
   - Uncheck "Start the task only if the computer is on AC power" (if running on laptop)
7. Click OK and enter password when prompted

### Option 2: Using Batch File

Create a batch file `sync_branches.bat`:
```batch
@echo off
cd /d E:\SalesPersonProject\sp_backend
.venv\Scripts\python.exe manage.py sync_cas_branches >> cas_branch_sync.log 2>&1
if %ERRORLEVEL% EQU 0 (
    echo Branch sync completed successfully at %date% %time% >> cas_branch_sync.log
) else (
    echo Branch sync failed at %date% %time% >> cas_branch_sync.log
)
```

### Schedule the Batch File
Follow the same steps as above, but in the Actions tab:
- Program/script: `E:\SalesPersonProject\sp_backend\sync_branches.bat`

## Django Celery Beat (Alternative)

If your project uses Celery for async tasks, you can use celery-beat for scheduling.

### Install celery-beat
```bash
pip install celery django-celery-beat
```

### Add to INSTALLED_APPS in settings.py
```python
INSTALLED_APPS = [
    ...
    'django_celery_beat',
]
```

### Run migrations
```bash
python manage.py migrate
```

### Configure Celery task (in celery.py or tasks.py)
```python
from celery import shared_task
from django.core.management import call_command

@shared_task
def sync_cas_branches():
    call_command('sync_cas_branches')
```

### Add periodic task via Django Admin
1. Run `python manage.py runserver` and go to `/admin/`
2. Navigate to "Periodic tasks" -> "Crontab schedules"
3. Create a crontab schedule (e.g., daily at 12:00 AM)
4. Navigate to "Periodic tasks" -> "Periodic tasks"
5. Create a new periodic task:
   - Name: "CAS Branch Sync"
   - Task: `sp_master.tasks.sync_cas_branches`
   - Crontab: select the schedule you created
   - Enabled: Yes

### Start celery beat worker
```bash
celery -A sp_backend beat -l info
```

## Monitoring

### Check logs
```bash
# Linux/Mac
tail -f /var/log/cas_branch_sync.log

# Windows
type cas_branch_sync.log
```

### Verify sync status
Check the `last_synced_at` field in the Branch model via Django admin or API:
```bash
python manage.py shell
>>> from sp_master.models import Branch
>>> Branch.objects.values('branch_name', 'last_synced_at', 'is_active')
```

## Troubleshooting

### Command fails with connection error
- Verify network access to CAS Oracle database
- Check credentials in `.env` file
- Ensure the DSN format is correct: `host:port/service_name`

### Command fails with import error
- Ensure you're using the correct Python virtual environment
- Run: `source .venv/Scripts/activate` (Windows) or `source .venv/bin/activate` (Linux/Mac)

### Task Scheduler doesn't run
- Check Task Scheduler history for errors
- Ensure the user account has permission to run the task
- Verify the paths are absolute and correct

### Branches not updating
- Check that the SQL query in `CAS_BRANCH_SYNC_QUERY` returns the expected columns
- Verify `cas_branch_id` is being populated correctly
- Run with `--dry-run` to preview what will happen
