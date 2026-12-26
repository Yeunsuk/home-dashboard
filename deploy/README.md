# 홈서버 자동 배포

`main`에 push하면 [deploy.yml](../.github/workflows/deploy.yml)이 테스트하고, GHCR에 이미지를 올리고, Tailscale로 서버에 SSH 접속해 `deploy.sh 태그`를 실행한다. PR에서는 테스트만 돈다.

이 폴더의 파일은 서버의 `homeserver-config/home-dashboard/`에 복사해서 쓴다. 저장소에서 고쳐도 서버에는 자동으로 반영되지 않는다.

## 처음 한 번 하는 설정

portfolio-ledger가 쓰는 배포 계정, 서버의 GHCR 로그인, Tailscale `tag:ci`와 ACL은 그대로 쓴다. **첫 push 전에 1~4를 끝내야 배포가 성공한다.**

1. **서버 폴더와 데이터.** 비어 있는 포트를 고르고(`ss -ltn`으로 확인) 데이터 폴더를 만든다. 소유자는 `.env`의 `APP_UID:APP_GID`와 같아야 한다.

   ```bash
   sudo install -d -o 1000 -g 1000 -m 700 <DATA_DIR>
   cd ~/homeserver-config/home-dashboard
   cp .env.example .env   # 값을 채운다
   chmod +x deploy.sh
   ```

   배포 계정이 이 폴더에 들어와 `deploy.sh`를 실행하고 `.env`를 읽고 쓸 수 있어야 한다. `deploy.sh`는 배포 계정이 고칠 수 없게 둔다. `.env`는 `homeserver-config`의 `.gitignore`에 있어야 한다.

2. **SSH 키.** 강제 명령은 키 한 개에 하나만 적용되므로 portfolio-ledger의 키를 다시 쓰지 않고 PC에서 새로 만든다.

   ```bash
   ssh-keygen -t ed25519 -N "" -C home-dashboard-deploy -f home_dashboard_deploy
   ```

   서버의 `/home/<deploy-user>/.ssh/authorized_keys`에 한 줄을 추가한다. 기존 줄은 그대로 둔다.

   ```text
   command="/home/<server-user>/homeserver-config/home-dashboard/deploy.sh",no-pty,no-port-forwarding,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... home-dashboard-deploy
   ```

3. **known_hosts 한 줄.** 첫 칸이 `DEPLOY_HOST`와 글자까지 같아야 한다. 서버에서 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`로 본 지문과 같은지 확인한다.

   ```bash
   ssh-keyscan -t ed25519 <TAILSCALE_IP>
   ```

4. **GitHub 시크릿.** 이 저장소의 Settings → Environments에서 `production`을 만들고 넣는다. 배포 브랜치는 `main`만 허용한다. 비공개 저장소에서 환경을 쓸 수 없는 요금제면 저장소 시크릿에 넣는다.

   | 시크릿 | 값 |
   | --- | --- |
   | `DEPLOY_HOST` | 서버의 Tailscale 주소 |
   | `DEPLOY_USER` | 배포 계정 이름 |
   | `DEPLOY_SSH_KEY` | `home_dashboard_deploy` 개인 키 파일 내용 전체 |
   | `DEPLOY_KNOWN_HOSTS` | 3번 결과 한 줄 |
   | `TS_OAUTH_CLIENT_ID`, `TS_OAUTH_SECRET` | `tag:ci`를 가진 Tailscale OAuth 클라이언트 |

   개인 키 파일은 시크릿에 넣은 뒤 PC에서 지운다.

5. **첫 push 뒤.** GHCR 패키지 `ghcr.io/yeunsuk/home-dashboard`의 공개 범위가 의도한 대로인지, LAN과 Tailscale 주소에서 화면이 열리는지 확인한다.

## 롤백

Actions → "Test, build and deploy" → Run workflow에서 `tag`에 이전 태그(예: `sha-1a2b3c4`)를 넣는다. 테스트와 빌드 없이 그 이미지로 배포한다.

헬스체크가 실패해도 자동으로 되돌리지 않는다. 이때 `.env`는 이미 새 태그이므로 이전 태그로 직접 롤백한다.

## 데이터

화면에서 바꾼 패널, 서비스, 공지는 서버의 `DATA_DIR`에 `dashboard.json`으로, 서비스 아이콘은 `icons/` 폴더에, 읽은 공지 표시는 `read.json`에, 메모는 `memos.json`과 `memos/` 폴더(최대 800MB)에 저장된다. PC에서 쓰던 목록을 옮기려면 이 파일과 폴더를 복사하고(예전 `services.json`, `notices.json`만 있으면 그것을 복사해도 처음 열 때 옮겨진다) 소유자를 `APP_UID:APP_GID`로 맞춘다. 이미지와 Git에는 들어가지 않으며, 다시 배포해도 남는다.

로그인이 없어서 주소에 접속할 수 있는 사람은 누구나 목록을 바꾸고 메모와 파일을 볼 수 있다. `.env`의 `LAN_IP`와 `TAILSCALE_IP`로만 열고 인터넷에 공개하지 않는다.
