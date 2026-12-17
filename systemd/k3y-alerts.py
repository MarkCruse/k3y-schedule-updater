#!/usr/bin/python3
"""Local K3Y updater alerts. Run with sudo python3 k3y-alerts.py install."""
import datetime as dt
import fcntl
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import urllib.request
import smtplib
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from email.message import EmailMessage

BASE = Path('/etc/systemd/system')
CONFIG = Path('/etc/k3y-notify/config.json')
PROGRAM = Path('/usr/local/libexec/k3y-notify.py')
UNIT = BASE / 'k3y-notify@.service'
HOOK = BASE / 'k3y-schedule.service.d/70-k3y-notify.conf'
PERIOD = 6 * 3600
MARK = '# Managed by k3y-alerts.py'
UNIT_TEXT = MARK + """
[Unit]
Description=K3Y updater notification (%i)
After=network-online.target

[Service]
Type=oneshot
User=mark
LoadCredential=config.json:/etc/k3y-notify/config.json
StateDirectory=k3y-notify
StateDirectoryMode=0700
ExecStart=/usr/bin/python3 -I /usr/local/libexec/k3y-notify.py %i
TimeoutStartSec=75
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
"""
HOOK_TEXT = MARK + """
[Unit]
OnFailure=k3y-notify@failure.service
OnSuccess=k3y-notify@success.service
"""


def ctl(*args):
    subprocess.run(['systemctl', *args], check=True)


def write(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data.encode())
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, path)


def message(event):
    label, detail = {
        'failure': ('Update failed', 'The schedule updater failed. GitHub may be out of date.'),
        'success': ('Updater recovered', 'The updater completed successfully after a failure. An unchanged schedule is also a successful run.'),
        'test': ('Test notification', 'This is a delivery test. No schedule update was run.'),
    }[event]
    title = f'[K3Y] {label} on {socket.gethostname()}'
    body = (detail + '\n\n' + dt.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')
            + '\n\nCheck the NAS journal with\nsudo journalctl -u k3y-schedule.service -n 40 --no-pager')
    return title, body


def notify(event, state, deliver, now):
    with (state / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        incident = state / 'incident'
        previous = incident.read_text().strip() if incident.exists() else ''
        if event == 'success' and not previous:
            return
        if event == 'failure' and previous and 0 <= now - float(previous) < PERIOD:
            print('Already notified within six hours.')
            return
        deliver(*message(event))
        if event == 'failure':
            write(incident, str(now), 0o600)
        elif event == 'success':
            incident.unlink(missing_ok=True)
        print('Notification accepted:', event)


def address(prompt):
    value = input(prompt).strip()
    if not re.fullmatch(r'[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+', value):
        raise SystemExit('Invalid email address.')
    return value


def setup():
    print('Choose delivery for this NAS. Setup sends a delivery test.')
    method = input('1 = Gmail, 2 = existing local sendmail, 3 = ntfy phone push  [1] ').strip() or '1'
    if method == '1':
        sender = address('Gmail address to send from and receive alerts at: ')
        key = ''.join(getpass.getpass('Google app password (hidden, not your login password): ').split())
        if not re.fullmatch('[A-Za-z]{16}', key):
            raise SystemExit('Expected a 16-letter Google app password.')
        return dict(method='gmail', to=sender, key=key)
    if method == '2':
        if not Path('/usr/sbin/sendmail').is_file():
            raise SystemExit('No local sendmail installation detected.')
        return dict(method='local', to=address('Recipient email address: '))
    if method == '3':
        topic = 'k3y-' + secrets.token_hex(16)
        print('ntfy.sh is a third-party service. Anyone with the topic can read or post messages.')
        print('Subscribe in the ntfy app to this randomly generated topic and keep it private:')
        print(topic)
        if input('Send a test to this topic now? [y/N] ').strip().lower() in ('yes','y'):
            return dict(method='ntfy', topic=topic)
    raise SystemExit('No selection made.')


def send(cfg, subject, body):
    if cfg['method'] == 'ntfy':
        title = subject.split(' on ')[0]
        request = urllib.request.Request('https://ntfy.sh/' + cfg['topic'],
            data=body.splitlines()[0].encode(), headers={'Title': title})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200:
                raise OSError('Push failed')
        return
    mail = EmailMessage()
    mail['To'] = cfg['to']
    mail['Subject'] = subject
    mail.set_content(body)
    if cfg['method'] == 'local':
        subprocess.run(['/usr/sbin/sendmail', '-i', '-t'], input=mail.as_bytes(), check=True, timeout=25)
    else:
        mail['From'] = cfg['to']
        with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=15, context=ssl.create_default_context()) as server:
            server.login(cfg['to'], cfg['key'])
            server.send_message(mail)


def install():
    ctl('show', 'k3y-schedule.service', '-p', 'LoadState')
    if not (BASE / 'k3y-schedule.service').is_file():
        raise SystemExit('Install on ubu2-nas with the schedule service present.')
    for path in (HOOK, UNIT):
        if path.exists() and not path.read_text().startswith(MARK):
            raise SystemExit(f'Unmanaged file already exists: {path}')
    if PROGRAM.exists() and 'Local K3Y updater alerts.' not in PROGRAM.read_text():
        raise SystemExit('Unrelated program at destination.')
    cfg = setup()
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    write(CONFIG, json.dumps(cfg), 0o600)
    write(PROGRAM, Path(__file__).read_text(), 0o644)
    write(UNIT, UNIT_TEXT, 0o644)
    ctl('daemon-reload')
    ctl('start', 'k3y-notify@test.service')
    print('Check for the K3Y test message, including spam.')
    if input('Did you receive it? [y/N] ').strip().lower() not in ('y','yes'):
        raise SystemExit('No new hooks enabled. Run install again after checking delivery.')
    write(HOOK, HOOK_TEXT, 0o644)
    ctl('daemon-reload')
    ctl('show','k3y-schedule.service','-p','OnFailure','-p','OnSuccess')
    print('Alerts configured. No schedule files or timers changed.')


def main():
    event = sys.argv[1] if len(sys.argv) == 2 else ''
    if event in ('install','remove'):
        if os.geteuid() != 0:
            raise SystemExit('Run with sudo.')
        if event == 'install':
            install()
        else:
            for path in (HOOK, UNIT):
                if path.exists() and path.read_text().startswith(MARK):
                    path.unlink()
            ctl('daemon-reload')
            if PROGRAM.exists() and 'Local K3Y updater alerts.' in PROGRAM.read_text():
                PROGRAM.unlink()
                CONFIG.unlink(missing_ok=True)
            print('Removed K3Y notification hooks. Revoke any dedicated Google app password.')
    elif event in ('failure','success','test'):
        cfg = json.loads((Path(os.environ['CREDENTIALS_DIRECTORY']) / 'config.json').read_text())
        notify(event, Path(os.environ['STATE_DIRECTORY']), lambda *args: send(cfg, *args), time.time())
    else:
        raise SystemExit('Usage: sudo python3 k3y-alerts.py install|remove')


if __name__ == '__main__':
    try:
        main()
    except smtplib.SMTPAuthenticationError:
        sys.exit('Gmail rejected authentication. Check the address and Google app password.')
    except (OSError, subprocess.SubprocessError) as exc:
        sys.exit(f'K3Y notification error ({type(exc).__name__}). Check sudo journalctl -u k3y-notify@test.service -n 20')
