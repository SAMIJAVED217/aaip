#!/bin/sh
# Apply migrations, optionally seed the fictional demo scenario, then start the API.
set -e
alembic upgrade head
if [ "${AAIP_SEED_DEMO:-false}" = "true" ]; then
  case "${AAIP_ENVIRONMENT:-development}" in
    demo|development) python -m app.seed.scenario ;;   # no-op if the demo org already exists
    *) echo "Refusing to seed fictional demo data in ${AAIP_ENVIRONMENT}" ;;
  esac
fi
exec "$@"
