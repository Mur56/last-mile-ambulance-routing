#!/usr/bin/env bash
set -euo pipefail

if [[ "${DEV_IDENTITY_BOOTSTRAP_ENABLED:-false}" != "true" ]]; then
  echo "Development identity bootstrap is disabled."
  exit 0
fi
if [[ "${APP_ENV:-development}" != "development" ]]; then
  echo "Refusing to create development identities outside APP_ENV=development." >&2
  exit 1
fi

KCADM=/opt/keycloak/bin/kcadm.sh
KCADM_CONFIG=/tmp/last-mile-kcadm.config
REALM=last-mile
trap 'rm -f "$KCADM_CONFIG"' EXIT

admin_password=$(cat /run/secrets/keycloak_admin_password)
"$KCADM" config credentials \
  --config "$KCADM_CONFIG" \
  --server http://keycloak:8080 \
  --realm master \
  --user "${KEYCLOAK_ADMIN_USERNAME:-local-admin}" \
  --password "$admin_password" >/dev/null 2>&1
unset admin_password

# Keycloak 26 rejects undeclared custom attributes. Install the pinned realm
# profile before assigning the fictional hospital and ambulance scope claims.
"$KCADM" update users/profile \
  --config "$KCADM_CONFIG" \
  -r "$REALM" \
  -f /opt/last-mile/user-profile.json >/dev/null 2>&1

find_csv_id() {
  local target_name=$1
  local rows=$2
  local row_id
  local row_name
  while IFS=, read -r row_id row_name; do
    if [[ "$row_name" == "$target_name" ]]; then
      printf '%s' "$row_id"
      return 0
    fi
  done <<< "$rows"
  return 1
}

# Realm imports are ignored once the realm exists. Reconcile the role mapper
# required by both the browser and API on every development bootstrap.
client_scope_rows=$("$KCADM" get client-scopes \
  --config "$KCADM_CONFIG" \
  -r "$REALM" \
  --fields id,name \
  --format csv \
  --noquotes)
api_scope_id=$(find_csv_id last-mile-api-audience "$client_scope_rows")
mapper_rows=$("$KCADM" get "client-scopes/$api_scope_id/protocol-mappers/models" \
  --config "$KCADM_CONFIG" \
  -r "$REALM" \
  --fields id,name \
  --format csv \
  --noquotes)
mapper_id=$(find_csv_id last-mile-realm-roles "$mapper_rows" || true)
if [[ -z "$mapper_id" ]]; then
  "$KCADM" create "client-scopes/$api_scope_id/protocol-mappers/models" \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    -f /opt/last-mile/api-realm-role-mapper.json >/dev/null 2>&1
else
  "$KCADM" update "client-scopes/$api_scope_id/protocol-mappers/models/$mapper_id" \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    -f /opt/last-mile/api-realm-role-mapper.json \
    --merge >/dev/null 2>&1
fi

mapper_rows=$("$KCADM" get "client-scopes/$api_scope_id/protocol-mappers/models" \
  --config "$KCADM_CONFIG" \
  -r "$REALM" \
  --fields id,name \
  --format csv \
  --noquotes)
subject_mapper_id=$(find_csv_id sub "$mapper_rows" || true)
if [[ -z "$subject_mapper_id" ]]; then
  "$KCADM" create "client-scopes/$api_scope_id/protocol-mappers/models" \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    -f /opt/last-mile/api-subject-mapper.json >/dev/null 2>&1
else
  "$KCADM" update "client-scopes/$api_scope_id/protocol-mappers/models/$subject_mapper_id" \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    -f /opt/last-mile/api-subject-mapper.json \
    --merge >/dev/null 2>&1
fi

ensure_user() {
  local username=$1
  local first_name=$2
  local last_name=$3
  local role=$4
  local password_file=$5
  local attribute_name=${6:-}
  local attribute_value=${7:-}
  local email="${username}@last-mile.invalid"
  local user_id

  user_id=$("$KCADM" get users \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    -q exact=true \
    -q "username=$username" \
    --fields id,username \
    --format csv \
    --noquotes | head -n 1 | cut -d, -f1)

  if [[ -z "$user_id" ]]; then
    user_id=$("$KCADM" create users \
      --config "$KCADM_CONFIG" \
      -r "$REALM" \
      -s "username=$username" \
      -s enabled=true \
      -s "email=$email" \
      -s emailVerified=true \
      -s "firstName=$first_name" \
      -s "lastName=$last_name" \
      -i)
  else
    "$KCADM" update "users/$user_id" \
      --config "$KCADM_CONFIG" \
      -r "$REALM" \
      -s enabled=true \
      -s "email=$email" \
      -s emailVerified=true \
      -s "firstName=$first_name" \
      -s "lastName=$last_name" >/dev/null 2>&1
  fi

  if [[ -n "$attribute_name" ]]; then
    "$KCADM" update "users/$user_id" \
      --config "$KCADM_CONFIG" \
      -r "$REALM" \
      -s "attributes={\"$attribute_name\":[\"$attribute_value\"]}" >/dev/null 2>&1
  fi

  local password
  password=$(cat "$password_file")
  "$KCADM" set-password \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    --username "$username" \
    --new-password "$password" >/dev/null 2>&1
  unset password

  "$KCADM" add-roles \
    --config "$KCADM_CONFIG" \
    -r "$REALM" \
    --uusername "$username" \
    --rolename "$role" >/dev/null 2>&1
}

ensure_user demo-dispatcher Demo Dispatcher dispatcher \
  /run/secrets/keycloak_dispatcher_password
ensure_user demo-hospital Demo Hospital hospital \
  /run/secrets/keycloak_hospital_password hospital_code SIM-HOSP-SOUTH
ensure_user demo-crew Demo Crew crew \
  /run/secrets/keycloak_crew_password ambulance_code SIM-AMB-101
ensure_user demo-researcher Demo Researcher researcher \
  /run/secrets/keycloak_researcher_password
ensure_user demo-auditor Demo Auditor auditor \
  /run/secrets/keycloak_auditor_password

echo "Development Keycloak identities are initialized; passwords remain in .secrets."
