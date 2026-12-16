#!/bin/bash

set -euo pipefail

PROJECT="/home/mark/Documents/k3y-schedule-updater"
export TZ="America/New_York"

cd "$PROJECT"

# Prevent overlapping executions
exec 9>"$PROJECT/.git/update-schedule.lock"
flock -n 9 || exit 0

echo "----------------------------------------"
echo "Started: $(date)"

# Determine January event year
YEAR=$(date +%Y)
MONTH=$(date +%m)

if [[ "$MONTH" == "12" ]]; then
    YEAR=$((YEAR + 1))
fi

echo "K3Y event year: $YEAR"

# Synchronize with GitHub
git pull --ff-only origin main

# Download and validate schedule
"$PROJECT/venv/bin/python" scraper.py --year "$YEAR"

# Stage schedule changes
git add -- data/schedule-cache.json

if git diff --cached --quiet -- data/schedule-cache.json; then
    echo "No schedule changes detected."
else
    git commit -m "Update K3Y schedule cache for $YEAR" \
        -- data/schedule-cache.json
fi

# Push any pending commits, including previous failed pushes
git push origin main

echo "Completed: $(date)"
