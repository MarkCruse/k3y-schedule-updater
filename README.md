# K3Y Schedule Updater

The updater downloads the [SKCC operator schedule](https://www.skccgroup.com/k3y/slot_list.php?format=txt), validates the January sessions and publishes [schedule-cache.json](https://raw.githubusercontent.com/MarkCruse/k3y-schedule-updater/main/data/schedule-cache.json) for K3Y applications.

## December readiness check

The NAS runs unattended. Leave its system timer enabled all year. No annual date edit is needed for scheduled runs.

1. Connect from the Mac with `ssh mark@ubu2-nas.local`. On the NAS, run the checks below.

```bash
cd ~/Documents/k3y-schedule-updater
git status --short --branch
git fetch origin
systemctl is-enabled k3y-schedule.timer
systemctl list-timers --all k3y-schedule.timer
```

2. Expect a clean checkout on main, a successful fetch and an enabled timer. Before December 15, check that NEXT points to December 15 at midnight Eastern. Keep the GitHub Actions workflow disabled.
3. Once SKCC posts the new schedule, run this December test. It reads the live feed without writing or pushing anything.

```bash
venv/bin/python scraper.py --year "$(( $(date +%Y) + 1 ))" --dry-run
```

4. Compare the January year, published count and sample operator with SKCC. The feed lists day numbers only. The wrapper supplies the year.
5. After the first scheduled run, verify both the timer's LAST column and the service log. Check the published JSON after the next schedule change.

```bash
systemctl list-timers --all k3y-schedule.timer
sudo journalctl -u k3y-schedule.service --since today -n 50 --no-pager
git log -1 --oneline -- data/schedule-cache.json
```

## When it runs

| Lexington time (America/New_York) | Frequency |
| --- | --- |
| December 15–31 | Every 30 minutes at :00 and :30, starting at midnight |
| January 1–31 | Every hour at :00, :15, :30 and :45 |
| February 1–December 14 | No scheduled runs |

The timer uses local dates. Session dates and times remain in UTC. December selects the following January. January selects the current year. For example, December 2027 and January 2028 both select 2028. With `Persistent=false`, a missed run waits until the next scheduled time. The NAS must be awake and online.

## Run and monitor

Run the production service manually during the season to fetch, validate, commit and push. It runs as mark without an interactive shell.

```bash
sudo systemctl start k3y-schedule.service
sudo systemctl status k3y-schedule.service --no-pager
sudo journalctl -u k3y-schedule.service -n 40 --no-pager
```

The timer normally shows **active (waiting)**. The one-shot service returns to **inactive (dead)** after it finishes. Look for **Deactivated successfully** and the wrapper's completion time. A successful check can say **Schedule unchanged**. The cache timestamp records the last rewrite. Use the journal to find the latest check.

For an offline test, supply a saved text file and its January event year. Direct scraper runs default to 2027, so pass the year explicitly for other seasons.

```bash
venv/bin/python scraper.py --input schedule-source.txt --year 2027 --dry-run
```

## How publishing works

- `systemd/k3y-schedule.timer` starts `systemd/k3y-schedule.service`. The installed copies live under `/etc/systemd/system/`.
- `update_schedule.sh` takes a nonblocking lock, pulls main with fast-forward only and calls the virtual environment's Python. It commits changed cache data and pushes main, including any pending commits. Keep the NAS checkout dedicated to this job. Review who can push code to main because the NAS executes pulled code.
- `scraper.py` checks the header, update month, entry count, UTC times and operator fields before replacing the cache. It sorts sessions by date, start and area. It corrects recognized name/state reversals and warns about conflicting membership numbers while retaining the published values.
- `data/schedule-cache.json` contains `generated_utc` and `records`. Each record has `utc_start`, `utc_end`, `k3y_area`, `session_date` (MM/DD/YY), `callsign`, `name`, `state` and `skcc_nr`.

In December 2026 the GitHub-hosted runner received HTML with a reload script and HTTP 200. The NAS received the expected plain text. GitHub remains the distribution point. Leave `.github/workflows/update-schedule.yml` disabled while the NAS publishes.

## Restore on Ubuntu

Use a fresh checkout as mark. If changing the account or directory, adjust the absolute paths in the wrapper and service first.

```bash
sudo apt update
sudo apt install git openssh-client python3-venv util-linux
mkdir -p ~/Documents
cd ~/Documents
git clone https://github.com/MarkCruse/k3y-schedule-updater.git
cd k3y-schedule-updater
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
chmod +x update_schedule.sh
```

### Restore repository access

Use the existing NAS deploy key if available. For a rebuild without the key, revoke the lost key in GitHub and generate a replacement. Never overwrite a working key.

```bash
mkdir -p ~/.ssh
chmod 700 ~/.ssh
ssh-keygen -t ed25519 -C "K3Y Schedule Updater - ubu2-nas" -f ~/.ssh/k3y_schedule_updater -N ""
cat ~/.ssh/k3y_schedule_updater.pub
```

Add only the public .pub line in repository **Settings → Deploy keys → Add deploy key** and allow write access. The unattended private key has no passphrase. Keep it outside Git and readable only by its owner. Verify the first SSH host prompt against [GitHub's published fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints).

```bash
ssh -T -i ~/.ssh/k3y_schedule_updater -o IdentitiesOnly=yes git@github.com
```

A successful greeting names the repository and says shell access is unavailable. Configure this clone only.

```bash
git remote set-url origin git@github.com:MarkCruse/k3y-schedule-updater.git
git config --local core.sshCommand "ssh -i $HOME/.ssh/k3y_schedule_updater -o IdentitiesOnly=yes -o BatchMode=yes"
git config --local user.name "K3Y Schedule Updater"
git config --local user.email "MarkCruse@users.noreply.github.com"
git fetch origin
git status
```

### Install or refresh the system units

Review the files before installing. Pulling changes into the repository alone does not update the installed units.

```bash
sudo install -m 0644 systemd/k3y-schedule.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/k3y-schedule.{service,timer}
```

Resolve any verification errors first. In season, test the service with the manual commands above. Enable the timer and confirm its next trigger.

```bash
sudo systemctl enable --now k3y-schedule.timer
sudo systemctl restart k3y-schedule.timer
systemctl list-timers --all k3y-schedule.timer
```

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing header, HTML, HTTP 403 or count mismatch | Keep the last good cache. Check the official list, content type and journal. If access problems persist, ask SKCC about an approved feed. |
| Wrong season | Compare the header update date with the intended January. The parser accepts the preceding December, January and following February. |
| Multiple SKCC numbers | Check the roster or ask the coordinator. This warning alone does not stop publication. |
| SSH permission denied | Check deploy key registration, write access, file permissions, local SSH command and remote URL. |
| Push rejected or branches diverged | Pause the timer, fetch and inspect both histories. Preserve local work and reconcile manually before restarting. Avoid force pushes. |
| Missed run | Check power, network, NAS clock, timer LAST/NEXT and journal. Start the service manually if needed. |

For maintenance, use `sudo systemctl stop k3y-schedule.timer`, wait for any running service to finish, then resume with `sudo systemctl start k3y-schedule.timer`.

## License

MIT License, as stated in the original project documentation.
