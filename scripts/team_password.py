"""Give several reviewer accounts the same starting password, creating any that do not exist.

    .venv/bin/python scripts/team_password.py bassem dalia nayra

The password is typed by the person running this; it is never shown, logged or stored here.
"""
from getpass import getpass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts


def main(names):
    names = [accounts.username_key(name) for name in names]
    bad = [name for name in names if not accounts.valid_username(name)]
    if not names or bad:
        sys.exit('Give at least one username.' if not names else f'Not a valid username: {", ".join(bad)}')
    client = accounts.admin_client()
    found = {row['username']: row for row in client.table('profiles').select('id,username,role').in_('username', names).execute().data}
    managers = [name for name, row in found.items() if row['role'] != 'user']
    if managers:
        sys.exit(f'Stopped: {", ".join(managers)} is an administrator. Change that password in the site instead.')
    print('Password change:', ', '.join(name for name in names if name in found) or 'none')
    print('New accounts:   ', ', '.join(name for name in names if name not in found) or 'none')
    password = getpass('Password for these accounts: ')
    if len(password) < accounts.MIN_PASSWORD_LENGTH:
        sys.exit(f'Use at least {accounts.MIN_PASSWORD_LENGTH} characters. Nothing was changed.')
    if getpass('Type it again: ') != password:
        sys.exit('The two passwords are different. Nothing was changed.')
    for name in names:
        try:
            if name in found:
                client.auth.admin.update_user_by_id(found[name]['id'], {'password': password})
            else:
                user = client.auth.admin.create_user({'email': f'{name}@{accounts.TEAM_EMAIL_DOMAIN}', 'password': password,
                    'email_confirm': True, 'user_metadata': {'username': name}}).user
                client.table('profiles').update({'is_approved': True}).eq('id', user.id).execute()
            print('ready   ', name)
        except Exception as exc:
            print('FAILED  ', name, '-', type(exc).__name__, getattr(exc, 'message', ''))


if __name__ == '__main__':
    main(sys.argv[1:])
