#!/bin/sh
set -eu

: "${SEAWEEDFS_INSTANCE_HOST:?SEAWEEDFS_INSTANCE_HOST is required}"
: "${SEAWEEDFS_DATA_DIR:?SEAWEEDFS_DATA_DIR is required}"
: "${SEAWEEDFS_STORE_CLASS:?SEAWEEDFS_STORE_CLASS is required}"
: "${S3_ACCESS_KEY_FILE:?S3_ACCESS_KEY_FILE is required}"
: "${S3_SECRET_KEY_FILE:?S3_SECRET_KEY_FILE is required}"

if [ ! -r "${S3_ACCESS_KEY_FILE}" ] || [ ! -r "${S3_SECRET_KEY_FILE}" ]; then
  echo "Required SeaweedFS credential files are not readable." >&2
  exit 1
fi

access_key="$(tr -d '\r\n' < "${S3_ACCESS_KEY_FILE}")"
secret_key="$(tr -d '\r\n' < "${S3_SECRET_KEY_FILE}")"

case "${access_key}${secret_key}" in
  *[!A-Za-z0-9_-]*)
    echo "SeaweedFS development credentials contain unsupported characters." >&2
    exit 1
    ;;
esac

umask 077

case "${SEAWEEDFS_STORE_CLASS}" in
  ordinary)
    : "${S3_ADMIN_ACCESS_KEY_FILE:?S3_ADMIN_ACCESS_KEY_FILE is required for ordinary storage}"
    : "${S3_ADMIN_SECRET_KEY_FILE:?S3_ADMIN_SECRET_KEY_FILE is required for ordinary storage}"
    if [ ! -r "${S3_ADMIN_ACCESS_KEY_FILE}" ] || [ ! -r "${S3_ADMIN_SECRET_KEY_FILE}" ]; then
      echo "Required SeaweedFS bootstrap credential files are not readable." >&2
      exit 1
    fi
    admin_access_key="$(tr -d '\r\n' < "${S3_ADMIN_ACCESS_KEY_FILE}")"
    admin_secret_key="$(tr -d '\r\n' < "${S3_ADMIN_SECRET_KEY_FILE}")"
    case "${admin_access_key}${admin_secret_key}" in
      *[!A-Za-z0-9_-]*)
        echo "SeaweedFS bootstrap credentials contain unsupported characters." >&2
        exit 1
        ;;
    esac
    printf '%s\n' \
      '{' \
      '  "identities": [' \
      '    {' \
      '      "name": "last-mile-ordinary-bootstrap",' \
      "      \"credentials\": [{\"accessKey\": \"${admin_access_key}\", \"secretKey\": \"${admin_secret_key}\"}]," \
      '      "actions": ["Admin"]' \
      '    },' \
      '    {' \
      '      "name": "last-mile-ordinary-runtime",' \
      "      \"credentials\": [{\"accessKey\": \"${access_key}\", \"secretKey\": \"${secret_key}\"}]," \
      '      "actions": [' \
      '        "Read:operational-audio", "List:operational-audio", "Write:operational-audio",' \
      '        "Read:experiment-artifacts", "List:experiment-artifacts", "Write:experiment-artifacts"' \
      '      ]' \
      '    }' \
      '  ]' \
      '}' > /tmp/seaweedfs-s3.json
    unset admin_access_key admin_secret_key
    ;;
  sensitive)
    printf '%s\n' \
      '{' \
      '  "identities": [' \
      '    {' \
      '      "name": "last-mile-sensitive-runtime-unprovisioned",' \
      "      \"credentials\": [{\"accessKey\": \"${access_key}\", \"secretKey\": \"${secret_key}\"}]," \
      '      "actions": [' \
      '        "Read:research-audio", "List:research-audio", "Write:research-audio",' \
      '        "Read:research-sensitive-derived", "List:research-sensitive-derived", "Write:research-sensitive-derived",' \
      '        "Read:research-training", "List:research-training", "Write:research-training"' \
      '      ]' \
      '    }' \
      '  ]' \
      '}' > /tmp/seaweedfs-s3.json
    ;;
  *)
    echo "Unknown SeaweedFS store class." >&2
    exit 1
    ;;
esac

unset access_key secret_key

exec weed server \
  -dir="${SEAWEEDFS_DATA_DIR}" \
  -ip="${SEAWEEDFS_INSTANCE_HOST}" \
  -ip.bind=0.0.0.0 \
  -master.volumeSizeLimitMB=1024 \
  -volume.max=32 \
  -filer \
  -s3 \
  -s3.iam=false \
  -s3.port=8333 \
  -s3.config=/tmp/seaweedfs-s3.json
