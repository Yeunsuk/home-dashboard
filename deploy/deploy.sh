#!/usr/bin/env bash
# 이미지 태그 하나를 배포한다. 이전 태그를 넣으면 롤백이다.
# 사용법: ./deploy.sh sha-1a2b3c4
# SSH 강제 명령(command=)으로 실행하면 태그를 SSH_ORIGINAL_COMMAND로 받는다.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

tag=${SSH_ORIGINAL_COMMAND:-${1:-}}
[[ "$tag" =~ ^sha-[0-9a-f]{7}$ ]] || { echo "태그 형식이 잘못되었습니다 (예: sha-1a2b3c4)" >&2; exit 1; }

compose() { docker compose -f docker-compose.yml "$@" </dev/null; }
setting() { sed -n "s/^$1=//p" .env | tail -n 1; }
notify() {
    local url
    url=$(setting NTFY_URL)
    [ -z "$url" ] || curl -fsS -m 10 -H "Title: home-dashboard" -d "$1" "$url" >/dev/null || echo "알림을 보내지 못했습니다" >&2
}

exec 9<.env
flock -n 9 || { echo "다른 배포가 진행 중입니다" >&2; exit 1; }
previous=$(setting IMAGE_TAG)

finish() {
    local code=$?
    if [ "$code" -eq 0 ]; then
        notify "배포 성공: $tag"
    else
        echo "배포 실패: $tag (이전 태그: $previous)" >&2
        notify "배포 실패: $tag (이전 태그: $previous)"
    fi
}
trap finish EXIT

# 이미지를 먼저 받는다. 실패하면 실행 중인 앱과 .env는 그대로다
image=ghcr.io/yeunsuk/home-dashboard:$tag
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"

# 파일을 바꿔치기하지 않고 덮어써서 소유자와 권한을 유지한다
settings=$(sed "s/^IMAGE_TAG=.*/IMAGE_TAG=$tag/" .env)
printf '%s\n' "$settings" > .env

if ! compose up -d --wait --wait-timeout 90; then
    compose logs --tail 50 home-dashboard >&2
    exit 1
fi
docker image prune -f >/dev/null
echo "배포 완료: $tag"
