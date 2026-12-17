"""배포 프록시 설정 테스트. DB·nginx 없이 돌린다.

- uvicorn --proxy-headers 뒤에서 로그인 제한이 X-Forwarded-For(실제 사용자 IP) 기준으로 세는지
- deploy/ 설정끼리 값이 맞는지 (web 고정 IP = backend --forwarded-allow-ips, nginx가 XFF를 덮어쓰는지)

실행 (backend/ 에서):  python -m unittest tests.test_deploy_proxy
"""
import ipaddress
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api import auth
from app.auth.config import auth_settings
from app.auth.rate_limit import LoginLimiter
from app.db import functions
from tests.test_auth_security import TEST_KEY

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


class LoginLimitBehindProxyTests(unittest.TestCase):
    def setUp(self):
        for p in (
            patch("app.auth.rate_limit.login_limiter", new=LoginLimiter(limit=1)),
            patch.object(auth_settings, "auth_jwt_secret", SecretStr(TEST_KEY)),
            patch.object(functions, "get_auth_credentials", return_value=None),
            patch("psycopg.connect", side_effect=AssertionError("DB access forbidden")),
        ):
            p.start()
            self.addCleanup(p.stop)

    def login(self, trusted, ip):
        app = FastAPI()
        app.include_router(auth.router)
        # TestClient의 접속 주소는 "testclient" — 그걸 nginx 자리로 믿을지 말지만 바꾼다.
        client = TestClient(ProxyHeadersMiddleware(app, trusted_hosts=trusted))
        return client.post("/auth/login", json={"email": "x@example.com", "password": "wrong password!"},
                           headers={"X-Forwarded-For": ip}).status_code

    def test_trusted_proxy_limits_per_forwarded_ip(self):
        self.assertEqual(self.login("testclient", "192.0.2.1"), 401)
        self.assertEqual(self.login("testclient", "192.0.2.1"), 429)
        self.assertEqual(self.login("testclient", "192.0.2.2"), 401)  # 다른 사용자는 막히지 않는다

    def test_untrusted_sender_cannot_dodge_limit_with_header(self):
        self.assertEqual(self.login("10.231.0.10", "192.0.2.1"), 401)
        self.assertEqual(self.login("10.231.0.10", "192.0.2.2"), 429)  # 헤더 무시 → 같은 접속 IP로 센다


class DeployConfigTests(unittest.TestCase):
    def test_forwarded_allow_ip_matches_web_static_ip(self):
        compose = (DEPLOY / "docker-compose.prod.yml").read_text(encoding="utf-8")
        allowed = re.search(r'"--forwarded-allow-ips",\s*"([^"]+)"', compose).group(1)
        web_ip = re.search(r"ipv4_address:\s*(\S+)", compose).group(1)
        subnet = re.search(r"subnet:\s*(\S+)", compose).group(1)
        self.assertEqual(allowed, web_ip)
        self.assertIn("--proxy-headers", compose)
        self.assertIn(ipaddress.ip_address(web_ip), ipaddress.ip_network(subnet))

    def test_nginx_api_overwrites_xff_and_passes_bearer(self):
        conf = (DEPLOY / "nginx-app.inc").read_text(encoding="utf-8")
        api = re.search(r"^location /api/ \{(.*?)^\}", conf, re.S | re.M).group(1)
        self.assertIn("auth_basic off;", api)
        self.assertRegex(api, r"proxy_set_header X-Forwarded-For \$remote_addr;")
        self.assertNotIn("Authorization", re.sub(r"#.*", "", api))  # 지우면 Bearer 토큰이 백엔드에 안 간다

    def test_only_home_screen_files_skip_basic_auth(self):
        conf = (DEPLOY / "nginx-app.inc").read_text(encoding="utf-8")
        blocks = re.findall(r"^location ([^{]+) \{(.*?)^\}", conf, re.S | re.M)
        self.assertEqual([loc for loc, body in blocks if "auth_basic off;" in body and loc != "/api/"],
                         [loc for loc, _ in blocks if "manifest" in loc])
        pattern, body = next((loc[2:], body) for loc, body in blocks if "manifest" in loc)
        self.assertIn("try_files $uri =404;", body)  # index.html로 넘기면 화면이 인증 없이 나간다
        # frontend/public의 manifest·아이콘과 expo가 만드는 favicon.ico만 열린다
        public = DEPLOY.parent / "frontend" / "public"
        icons = [i["src"] for i in json.loads((public / "manifest.json").read_text(encoding="utf-8"))["icons"]]
        html = (DEPLOY.parent / "frontend" / "src" / "app" / "+html.tsx").read_text(encoding="utf-8")
        links = re.findall(r'<link rel="(?:manifest|apple-touch-icon)" href="([^"]+)"', html)
        self.assertEqual(len(links), 2)
        opened = {"/" + name.replace("\\", "") for name in re.search(r"\((.*)\)", pattern).group(1).split("|")}
        self.assertEqual(opened, {*icons, *links, "/favicon.ico"})
        for path in ("/", "/index.html", "/feed", "/manifest.json/x", "/x/manifest.json", "/icon-192xpng", "/_expo/x.js"):
            self.assertIsNone(re.search(pattern, path), path)

    def test_static_files_are_precompressed_and_cached(self):
        conf = (DEPLOY / "nginx-app.inc").read_text(encoding="utf-8")
        dockerfile = (DEPLOY / "web.Dockerfile").read_text(encoding="utf-8")
        self.assertRegex(conf, r"(?m)^gzip_static on;")
        self.assertRegex(dockerfile, r"find dist[\s\S]+gzip -9 -k")  # 없으면 gzip_static이 줄 .gz가 없다
        blocks = dict(re.findall(r"^location ([^{]+|~ \".*\") \{\n(.*?)^\}", conf, re.S | re.M))
        hashed, body = next((loc, b) for loc, b in blocks.items() if "immutable" in b)
        self.assertEqual(sum("immutable" in b for b in blocks.values()), 1)
        self.assertIn("max-age=31536000", body)
        self.assertNotIn("auth_basic", body)  # 기본 인증은 그대로 걸린다
        self.assertIn("try_files $uri =404;", body)  # HTML이 JS·글꼴 자리에 1년 캐시되지 않게
        pattern, h = hashed[2:].strip('"'), "0123456789abcdef" * 2
        for path in (f"/_expo/static/js/web/entry-{h}.js", f"/_expo/static/css/global-{h}.css",
                     f"/assets/assets/fonts/Pretendard-Bold.{h}.otf", f"/assets/x/clear-icon.{h}@4x.png"):
            self.assertIsNotNone(re.search(pattern, path), path)
        for path in ("/", "/index.html", "/manifest.json", "/apple-touch-icon.png", "/_expo/.routes.json", "/assets/a.png"):
            self.assertIsNone(re.search(pattern, path), path)
        # 화면 HTML·manifest는 매번 확인한다
        for loc, b in blocks.items():
            if "index.html" in b or "manifest" in loc:
                self.assertIn('add_header Cache-Control "no-cache";', b, loc)

    def test_https_settings_match(self):
        compose = (DEPLOY / "docker-compose.prod.yml").read_text(encoding="utf-8")
        https = (DEPLOY / "nginx.https.conf").read_text(encoding="utf-8")
        stream = (DEPLOY / "host-nginx" / "mindcare-stream.conf").read_text(encoding="utf-8")
        subnet = ipaddress.ip_network(re.search(r"subnet:\s*(\S+)", compose).group(1))
        # 호스트 nginx는 도커 게이트웨이(대역의 첫 주소)로 들어온다 → 그 주소만 PROXY protocol 주소를 믿는다
        self.assertIn(f"set_real_ip_from {next(subnet.hosts())};", https)
        self.assertIn("real_ip_header proxy_protocol;", https)
        self.assertIn("listen 8443 ssl proxy_protocol;", https)
        self.assertIn('"127.0.0.1:8443:8443"', compose)  # 밖에서 PROXY 머리말을 꾸며 못 들어오게 서버 안에서만
        self.assertRegex(stream, r"default\s+127\.0\.0\.1:8443;")
        self.assertIn("proxy_protocol on;", stream)
        self.assertIn("/etc/nginx/mindcare-app.inc:ro", compose)
        for name in ("nginx.conf", "nginx.https.conf"):
            conf = (DEPLOY / name).read_text(encoding="utf-8")
            self.assertIn("include /etc/nginx/mindcare-app.inc;", conf)
            acme = re.search(r"location /\.well-known/acme-challenge/ \{(.*?)\}", conf, re.S).group(1)
            self.assertIn("auth_basic off;", acme)  # 기본 인증이 걸리면 Let's Encrypt 확인이 실패한다
            self.assertIn("root /var/www/certbot;", acme)


if __name__ == "__main__":
    unittest.main()
