# Organization 이전 운영 절차

저장소는 `DoraBusters/LambSkewersBot`, 신규 이미지는 `ghcr.io/dorabusters/lambskewersbot`을 사용합니다.
기존 `ghcr.io/kry-p/sungsimdangbot` 패키지와 배포 digest는 롤백을 위해 유지합니다.
서버의 `~/sungsimdangbot`, 컨테이너 `sungsimdangbot`, `./data:/app/data` 볼륨은 유지합니다.

## 1. 개발 및 승격

1. 로컬 remote를 갱신합니다.

   ```bash
   git remote set-url origin https://github.com/DoraBusters/LambSkewersBot.git
   git fetch origin
   ```

2. `development`에서 작업 브랜치를 만들고 PR을 `development` 대상으로 엽니다.
3. `ci (3.11)`, `ci (3.14)`, `secrets` 검사가 통과하고 Coverage·SARIF Artifact가 생성되는지 확인합니다.
4. 외부 Fork PR에서도 Gitleaks가 별도 Secret 없이 실행되는지 확인합니다.
   첫 기여자의 실행 승인 정책은 유지합니다. 비밀 값은 실제 자격 증명 대신 임시 테스트 저장소의 합성 값으로 검증합니다.
5. 리뷰 후 병합하고 `development`에서 `master`로 승격 PR을 진행합니다.
6. `master` CI와 리뷰를 완료합니다. Release를 발행하기 전까지 운영 배포는 시작되지 않습니다.

Gitleaks CLI는 PR의 base..head, Push의 before..after 커밋 이력을 검사합니다.
base가 없거나 force push로 조회되지 않으면 head의 전체 이력을 검사합니다.
중간 커밋에 추가됐다가 삭제된 비밀 값도 검사하며, 로그·SARIF의 비밀 값은 마스킹합니다.
필수 검사 이름 `secrets`를 유지하고 `pull_request` 이벤트와 읽기 권한만 사용합니다.

## 2. GitHub 설정 확인

- 조직의 Actions 정책과 외부 Action 허용 정책을 확인합니다. 모든 Action 참조는 full commit SHA를 사용합니다.
- 패키지 생성 정책에서 신규 패키지 생성과 필요한 Visibility를 허용하는지 확인합니다.
- Repository/Environment Secrets의 이름을 README의 목록과 대조합니다. 등록 여부와 실제 인증 성공은 따로 확인합니다.
  `OPENAI_BASE_URL`은 사용자 지정 endpoint를 사용할 때 필요합니다.
- `production`의 승인자와 `v*.*.*` 태그 허용 규칙을 확인합니다.
- 두 주요 브랜치의 보호 규칙과 필수 검사 연결을 확인합니다.
  기존 Ruleset의 비활성 상태를 이전으로 인한 손실로 단정하지 않고, 활성화는 별도 검토합니다.
- 협업자의 권한과 Team 연결을 검토하고 Dependabot이 `development`를 대상으로 실행되는지 확인합니다.
- 외부 서비스의 GitHub 연동과 각 개발자의 remote를 새 저장소로 갱신합니다.

## 3. 운영 배포 없이 GHCR 최초 발행

`publish-image.yml`이 기본 브랜치인 `master`에 병합된 뒤 실행합니다.

```bash
gh workflow run publish-image.yml --repo DoraBusters/LambSkewersBot --ref master
```

1. 실행한 workflow가 `Publish migration image`인지 확인합니다.
   이 workflow는 `master`에서만 발행하며 Tailscale·SCP·SSH·운영 Environment를 사용하지 않습니다.
2. `GITHUB_TOKEN`의 `packages: write`로 신규 이미지 Push가 성공하는지 확인합니다.
3. `migration-<전체 commit SHA>` 태그와 linux/amd64·linux/arm64 manifest를 확인합니다.
   이미지 빌드 버전은 가장 가까운 정식 Git tag에서 가져옵니다. 정식 버전·`latest` 태그는 생성하지 않습니다.
4. 실행 Summary와 `migration-image` Artifact의 `migration-image.env`에 기록된 `BOT_IMAGE`를 보관합니다.
5. 패키지가 `DoraBusters/LambSkewersBot` 저장소와 연결되어 있고, 저장소의 Actions가 쓰기 권한을 갖는지 확인합니다.
   workflow는 OCI source label을 포함하며 `GITHUB_TOKEN`으로 발행합니다.
6. **최초 패키지는 기본적으로 private입니다.** 기존 공개 이미지와 같은 운영 방식을 유지하려면
   패키지 Settings에서 public으로 변경한 후 익명 Pull을 확인합니다.
   private으로 운영한다면 Pi에 해당 패키지의 읽기 권한을 가진 PAT(classic, `read:packages`)로
   `docker login ghcr.io`를 별도 설정해야 합니다. 현재 CD는 서버의 registry 로그인을 수행하지 않습니다.

Pi에서 Artifact 파일을 운영 디렉터리 밖의 임시 위치에 두고 아래 명령을 실행합니다.
`migration-image.env`는 workflow가 발행한 한 줄의 digest 참조 파일입니다.

```bash
cat migration-image.env
image_ref=$(sed -n 's/^BOT_IMAGE=//p' migration-image.env)
test -n "$image_ref"
docker pull "$image_ref"
docker image inspect "$image_ref" --format '{{.Os}}/{{.Architecture}}'
```

이 단계에서는 운영 `.deploy.env`를 덮어쓰거나 컨테이너를 시작하지 않습니다.
조직 정책, 패키지 연결, 인증, ARM64 Pull 문제가 있으면 Release 발행 전에 해결합니다.

## 4. 최초 전환 전 백업

배포 승인 전에 Pi에서 실행합니다. 백업에는 비밀 값이 있으므로 서버에만 보관하고 Git에 추가하지 않습니다.
아래 SQLite backup API는 봇이 실행 중이어도 일관된 DB snapshot을 생성합니다.
명령 전체를 별도 Bash에서 실행하며, 파일 복사·DB snapshot·무결성 검사 중 하나라도 실패하면 중단합니다.
모든 작업이 성공한 백업에만 `.complete` 표시를 남깁니다.

```bash
bash -euo pipefail -s -- "$HOME/sungsimdangbot" <<'BASH'
cd "${1:?Deployment directory is required}"
umask 077
for file in .env .deploy.env docker-compose.yml; do
  if [[ ! -s "$file" ]]; then
    printf 'Missing or empty deployment file: %s\n' "$file" >&2
    exit 1
  fi
done
mkdir -p backups
backup_dir=$(mktemp -d "$PWD/backups/pre-organization-$(date -u +%Y%m%dT%H%M%SZ).XXXXXX")
container_backup=""
cleanup() {
  if [[ -n "$container_backup" ]]; then
    docker exec sungsimdangbot rm -f -- "$container_backup" > /dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
cp .env .deploy.env docker-compose.yml "$backup_dir/"
docker inspect sungsimdangbot --format '{{.Config.Image}}' > "$backup_dir/running-image.txt"
container_backup=$(docker exec sungsimdangbot python -c '
from contextlib import closing
import os
import sqlite3
import tempfile

descriptor, path = tempfile.mkstemp(prefix="bot-migration-", suffix=".db")
os.close(descriptor)
try:
    with closing(sqlite3.connect("file:/app/data/bot.db?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(path)) as target:
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("Database backup failed integrity check")
    print(path)
except BaseException:
    os.unlink(path)
    raise
')
test -n "$container_backup"
docker cp "sungsimdangbot:$container_backup" "$backup_dir/bot.db"
test -s "$backup_dir/bot.db"
chmod 600 "$backup_dir/.env" "$backup_dir/.deploy.env" "$backup_dir"/*
touch "$backup_dir/.complete"
printf 'Backup directory: %s\n' "$backup_dir"
BASH
```

백업된 `.deploy.env`의 기존 image digest로 Pull 가능한지 확인합니다.
`.complete`가 없는 디렉터리는 실패한 백업이므로 롤백에 사용하지 않습니다.
`data` 디렉터리의 UID 1000 쓰기 권한과 기존 데이터 상태를 기록합니다.
CD는 SCP로 Compose와 `.deploy.env`를 덮어쓰므로 이 백업은 운영 승인 전에 완료해야 합니다.

## 5. Release 및 운영 검증

1. 신규 패키지·Pi Pull 검증과 백업을 마친 뒤 `master`의 다음 `vX.Y.Z` Release를 발행합니다.
2. CD가 정식 버전을 주입해 두 아키텍처를 빌드하고 신규 GHCR 경로로 Push하는지 확인합니다.
3. `production` 승인 후 Tailscale, SCP, SSH 실행 결과를 확인합니다.
4. 서버 `.deploy.env`가 `ghcr.io/dorabusters/lambskewersbot@sha256:...`를 가리키는지 확인합니다.
5. 서버에서 컨테이너 상태와 최근 로그를 확인합니다.

   ```bash
   cd ~/sungsimdangbot
   docker compose --env-file .deploy.env ps
   docker compose --env-file .deploy.env logs --tail 100 bot
   docker inspect sungsimdangbot --format '{{.Config.Image}}'
   ```

6. Telegram `/ping`, 계산기, 운영에 사용하는 외부 API·AI 기능을 확인합니다.
   기존 설정·allowlist·출퇴근 일정 등 저장된 데이터가 유지되는지 확인합니다.
7. 검증이 끝날 때까지 기존 패키지·이미지·백업을 삭제하지 않습니다.

## 6. 롤백

먼저 이전 이미지와 설정으로 복구합니다. 4단계는 별도 Bash에서 실행되므로 변수는 현재 셸에 남지 않습니다.
출력된 실제 백업 절대 경로를 현재 셸의 `backup_dir`에 지정한 뒤 실행합니다.
값이 없거나 백업이 불완전하면 즉시 중단합니다. 백업 Compose 검증, 이전 이미지 Pull,
읽기 전용 snapshot 무결성 검사가 모두 성공한 뒤에만 운영 컨테이너를 중지합니다.

```bash
bash -euo pipefail -s -- "$HOME/sungsimdangbot" "${backup_dir:-}" <<'BASH'
deployment_dir=${1:?Deployment directory is required}
backup_dir=${2:?Recorded backup directory is required}
cd "$deployment_dir"
if [[ "$backup_dir" != /* || ! -f "$backup_dir/.complete" ]]; then
  echo "A completed backup at an absolute path is required" >&2
  exit 1
fi
for file in .env .deploy.env docker-compose.yml running-image.txt bot.db; do
  if [[ ! -s "$backup_dir/$file" ]]; then
    printf 'Missing or empty backup file: %s\n' "$file" >&2
    exit 1
  fi
done
previous_image=$(sed -n 's/^BOT_IMAGE=//p' "$backup_dir/.deploy.env")
if [[ ! "$previous_image" =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}$ ]]; then
  echo "Backup must contain one digest-pinned GHCR image" >&2
  exit 1
fi
unset BOT_IMAGE
docker compose --env-file "$backup_dir/.deploy.env" --file "$backup_dir/docker-compose.yml" config --quiet
docker pull "$previous_image"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$backup_dir/bot.db,dst=/backup.db,readonly" \
  --entrypoint python "$previous_image" -c '
from contextlib import closing
import sqlite3

with closing(sqlite3.connect("file:/backup.db?mode=ro&immutable=1", uri=True)) as snapshot:
    if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("Database backup failed integrity check")
'
docker compose --env-file .deploy.env stop bot
cp "$backup_dir/.env" "$backup_dir/.deploy.env" "$backup_dir/docker-compose.yml" .
chmod 600 .env .deploy.env
docker compose --env-file .deploy.env up -d
docker compose --env-file .deploy.env ps
docker compose --env-file .deploy.env logs --tail 100 bot
BASH
```

`.deploy.env`의 이전 GHCR digest, Telegram 응답과 데이터 상태를 확인합니다.
DB는 이미지 롤백만으로 정상 동작하면 그대로 유지합니다.
DB 손상이나 스키마 호환 문제로 snapshot 복원이 필요하면 봇을 중지하고 현재 DB·WAL·SHM을 별도 보존한 뒤 복원합니다.
snapshot 복원은 백업 이후 데이터를 되돌리므로 복원 시점을 확인한 뒤 진행합니다.

## 참고

- [Gitleaks CLI와 라이선스](https://github.com/gitleaks/gitleaks)
- [Fork PR의 권한과 Secrets](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflows-in-forked-repositories)
- [수동 workflow 실행 조건](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch)
- [GHCR 발행·연결·Visibility](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
