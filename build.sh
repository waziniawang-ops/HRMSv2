#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py seed_workflow_rules --missing-only

# Demo accounts share a public password, so they are only created on request.
# Accounts that already exist are never touched.
if [ "${SEED_DEMO_USERS:-false}" = "true" ]; then
  python manage.py seed_users
fi
