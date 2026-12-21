# home-dashboard

홈서버 서비스 바로가기와 공지사항을 한 화면에 모아 보는 가벼운 대시보드. 외부 라이브러리 없이 Python 표준 라이브러리와 HTML, CSS, JavaScript만 쓴다.

> **주의:** 로그인 기능이 없다. 주소에 접속할 수 있는 사람은 누구나 목록을 바꿀 수 있으므로 LAN이나 Tailscale 같은 내부망에서만 열고, 인터넷에 직접 공개하지 않는다.

## 기능

- **서비스:** 홈서버 서비스 주소를 카드로 등록한다. 아이콘은 등록할 때 한 번 내려받아 서버에 저장한다. 직접 준 주소, 사이트의 `<link rel="icon">`, `/favicon.ico`, 구글 파비콘 서비스 순서로 찾으며, 내부망과 Tailscale 주소는 구글에 보내지 않는다.
- **공지사항:** 게시판 주소를 등록하면 최근 글을 가져온다. 공지마다 가져올 개수(1~20)와 위에서 제외할 개수(고정 공지 등, 0~20)를 정한다. 화면을 열 때 한 번 불러오고, 카드의 ↻로 다시 불러온다. 지원하는 페이지 모양은 `?mode=view` 링크형 게시판, 첫 화면 공지 위젯, 프로그램 목록 세 가지이며 맞지 않는 페이지는 "지원하지 않는 게시판"으로 표시된다.
- 오른쪽 위 버튼
  - **편집:** 켜면 카드마다 수정(✎), 삭제(×) 버튼과 추가 카드가 보인다.
  - **옵션:** 글자 크기(모든 패널), 서비스와 공지 카드 크기(지금 패널), 새 패널 추가.
  - **패널:** 보고 있는 패널을 바꾸고, 이름을 바꾸거나 삭제한다.
- 서비스와 공지는 패널마다 따로 있다. 모두 `dashboard.json`에, 아이콘은 `icons/`에 저장된다. 보고 있는 패널은 브라우저마다 기억한다. 예전 `services.json`, `notices.json`이 있으면 처음 열 때 기본 패널로 옮긴다.
- 서버는 패널에 등록된 공지 주소만, 공인 IP로만 가져온다(내부망 접근 차단). 아이콘은 내부망에서도 받지만 이미지로 확인된 것만 저장한다.

## 실행

Python 3이 필요하다(3.14에서 테스트).

```bash
python server.py
```

`http://localhost:5173`에서 열린다. 포트는 `PORT`, 목록 저장 폴더는 `DATA_DIR` 환경 변수로 바꾼다.

### Docker

```bash
docker build -t home-dashboard .
docker run -d -p 127.0.0.1:5173:5173 -v ./data:/data home-dashboard
```

컨테이너는 UID 1000으로 실행되므로 `data` 폴더 소유자를 맞춘다.

### 테스트

```bash
python -m unittest -v
```

## 배포

`main`에 push하면 GitHub Actions가 테스트, GHCR 이미지 빌드, Tailscale SSH 배포를 차례로 실행한다. 서버 설정과 필요한 시크릿은 [deploy/README.md](deploy/README.md)에 있다.

## 참고

[Homarr](https://github.com/homarr-labs/homarr)처럼 쓰려고 만든 가벼운 대안이다. Homarr의 코드를 쓰지 않았으며 Homarr 프로젝트와 관련이 없다.

## 라이선스

[MIT](LICENSE)
