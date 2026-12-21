# home-dashboard

홈서버 서비스 바로가기와 공지사항을 한 화면에 모아 보는 가벼운 대시보드. 외부 라이브러리 없이 Python 표준 라이브러리와 HTML, CSS, JavaScript만 쓴다.

> **주의:** 로그인 기능이 없다. 주소에 접속할 수 있는 사람은 누구나 목록을 바꿀 수 있으므로 LAN이나 Tailscale 같은 내부망에서만 열고, 인터넷에 직접 공개하지 않는다.

## 기능

- **서비스:** 홈서버 서비스 주소를 카드로 등록한다. 아이콘은 사이트 파비콘을 쓰며, 내부망과 Tailscale 주소는 외부 파비콘 서비스에 보내지 않는다.
- **공지사항:** 게시판 주소를 등록하면 최근 글 5개를 가져온다. 지원하는 페이지 모양은 `?mode=view` 링크형 게시판, 첫 화면 공지 위젯, 프로그램 목록 세 가지이며 맞지 않는 페이지는 "지원하지 않는 게시판"으로 표시된다.
- 두 목록 모두 화면에서 추가하고 삭제하며 `services.json`, `notices.json`에 저장된다.
- 서버는 등록된 공지 주소만, 공인 IP로만 연결한다(내부망 접근 차단).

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
